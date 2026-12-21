#!/usr/bin/env python3
"""
SunoPull Research — Reproducible Acoustic, Loudness, and Cryptographic
Provenance Benchmark (2026).

Zero third-party Python dependencies required:
- Python >= 3.9 standard library (hashlib, math, cmath, struct, wave, json,
  subprocess, concurrent.futures, argparse, pathlib, datetime)
- System `ffmpeg` and `ffprobe` (for audio decoding and ITU-R BS.1770-4 /
  EBU R128 `ebur128` loudness and true-peak measurement)

This script reproduces every quantitative table in:
  "Cryptographic Co-Creation Provenance and Spectral Artifact Benchmarks
   for Hybrid Human–AI Music (2026)" — SunoPull Research (https://sunopull.com)

License: MIT
"""

from __future__ import annotations

import argparse
import cmath
import concurrent.futures
import datetime as dt
import hashlib
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Constants aligned with SunoPull source implementations
# ---------------------------------------------------------------------------

ANALYSIS_SAMPLE_RATE = 48_000
FFT_SIZE = 2048  # 48,000 / 2048 = 23.4375 Hz frequency resolution
STREAM_HASH_CHUNK_BYTES = 4 * 1024 * 1024  # 4 MB chunked streaming SHA-256

# Spotify release target constants (aligned with services/ai-music-detector/app/release_check.py)
SPOTIFY_TARGET_LUFS = -14.0
SPOTIFY_OPTIMAL_TOLERANCE_LU = 2.0
SPOTIFY_STANDARD_MAX_TRUE_PEAK_DBTP = -1.0
SPOTIFY_LOUD_MAX_TRUE_PEAK_DBTP = -2.0

# RFC 3161 & OpenTimestamps constants (aligned with src/lib/co-creation-proof/)
OID_SHA256 = "2.16.840.1.101.3.4.2.1"
OID_CMS_SIGNED_DATA = "1.2.840.113549.1.7.2"
OID_CT_TST_INFO = "1.2.840.113549.1.9.16.1.4"
OTS_HEADER_MAGIC = bytes([
    0x00, 0x4F, 0x70, 0x65, 0x6E, 0x54, 0x69, 0x6D, 0x65, 0x73, 0x74, 0x61,
    0x6D, 0x70, 0x73, 0x00, 0x00, 0x50, 0x72, 0x6F, 0x6F, 0x66, 0x00, 0xBF,
    0x89, 0xE2, 0xE8, 0x84, 0xE8, 0x92, 0x94,
])
OTS_PENDING_ATTESTATION_TAG = bytes([0x83, 0xDF, 0xE3, 0x0D, 0x2E, 0xF9, 0x0C, 0x8E])
OTS_BITCOIN_ATTESTATION_TAG = bytes([0x05, 0x88, 0x96, 0x0D, 0x73, 0xD7, 0x19, 0x01])


# ---------------------------------------------------------------------------
# Pure-Python DSP helpers (Zero external packages)
# ---------------------------------------------------------------------------

def _precompute_fft_tables(n: int) -> tuple[list[int], list[complex], list[float]]:
    """Precompute bit-reversal indices, twiddle factors, and Hann window."""
    bits = int(math.log2(n))
    bit_rev = [0] * n
    for i in range(n):
        rev = 0
        x = i
        for _ in range(bits):
            rev = (rev << 1) | (x & 1)
            x >>= 1
        bit_rev[i] = rev

    twiddles: list[complex] = []
    size = 2
    while size <= n:
        half = size // 2
        angle = -2.0 * math.pi / size
        for k in range(half):
            twiddles.append(cmath.exp(1j * angle * k))
        size <<= 1

    window = [0.5 * (1.0 - math.cos(2.0 * math.pi * i / (n - 1))) for i in range(n)]
    return bit_rev, twiddles, window


_BIT_REV, _TWIDDLES, _HANN_WIN = _precompute_fft_tables(FFT_SIZE)


def radix2_fft(frame: list[float]) -> list[complex]:
    """Iterative Cooley-Tukey radix-2 FFT for length == FFT_SIZE."""
    n = FFT_SIZE
    a = [complex(frame[_BIT_REV[i]], 0.0) for i in range(n)]
    tw_offset = 0
    size = 2
    while size <= n:
        half = size // 2
        for start in range(0, n, size):
            for k in range(half):
                u = a[start + k]
                v = a[start + k + half] * _TWIDDLES[tw_offset + k]
                a[start + k] = u + v
                a[start + k + half] = u - v
        tw_offset += half
        size <<= 1
    return a


def biquad_highpass_coeffs(cutoff_hz: float, sample_rate: int, q: float = 0.7071067811865476) -> tuple[float, float, float, float, float]:
    """2nd-order Butterworth high-pass biquad coefficients (Audio EQ Cookbook)."""
    w0 = 2.0 * math.pi * cutoff_hz / sample_rate
    cos_w0 = math.cos(w0)
    alpha = math.sin(w0) / (2.0 * q)
    b0 = (1.0 + cos_w0) / 2.0
    b1 = -(1.0 + cos_w0)
    b2 = (1.0 + cos_w0) / 2.0
    a0 = 1.0 + alpha
    a1 = -2.0 * cos_w0
    a2 = 1.0 - alpha
    return b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0


def apply_biquad(samples: list[float], coeffs: tuple[float, float, float, float, float]) -> list[float]:
    """Direct Form II Transposed biquad filter."""
    b0, b1, b2, a1, a2 = coeffs
    z1 = 0.0
    z2 = 0.0
    out = [0.0] * len(samples)
    for i, x in enumerate(samples):
        y = b0 * x + z1
        z1 = b1 * x - a1 * y + z2
        z2 = b2 * x - a2 * y
        out[i] = y
    return out


# ---------------------------------------------------------------------------
# Audio metadata, EBU R128 loudness, and acoustic measurements
# ---------------------------------------------------------------------------

def run_ffprobe(audio_path: Path) -> dict[str, Any]:
    """Read container and audio stream metadata via ffprobe."""
    cmd = [
        "ffprobe",
        "-v", "error",
        "-select_streams", "a:0",
        "-show_entries", "format=duration,size,bit_rate:stream=codec_name,sample_rate,channels",
        "-of", "json",
        str(audio_path),
    ]
    out = subprocess.check_output(cmd, text=True, stderr=subprocess.PIPE)
    parsed = json.loads(out)
    fmt = parsed.get("format", {})
    streams = parsed.get("streams", [{}])
    st = streams[0] if streams else {}
    return {
        "file_size_bytes": int(fmt.get("size", audio_path.stat().st_size)),
        "duration_sec": round(float(fmt.get("duration", 0.0)), 3),
        "source_bitrate_kbps": round(float(fmt["bit_rate"]) / 1000.0, 1) if fmt.get("bit_rate") else None,
        "codec": st.get("codec_name"),
        "source_sample_rate_hz": int(st["sample_rate"]) if st.get("sample_rate") else None,
        "source_channels": int(st["channels"]) if st.get("channels") else None,
    }


def run_ebur128(audio_path: Path) -> dict[str, float | None]:
    """Measure Integrated LUFS, Loudness Range (LRA), and True Peak (dBTP) via ffmpeg ebur128."""
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-i", str(audio_path),
        "-af", "ebur128=peak=true:framelog=quiet",
        "-f", "null",
        "-",
    ]
    proc = subprocess.run(cmd, text=True, capture_output=True, check=True)
    stderr = proc.stderr

    summary_idx = stderr.rfind("Summary:")
    summary = stderr[summary_idx:] if summary_idx != -1 else stderr

    def _extract(pattern: str) -> float | None:
        m = re.search(pattern, summary)
        if not m:
            return None
        val = float(m.group(1))
        return round(val, 2) if math.isfinite(val) else None

    return {
        "integrated_lufs": _extract(r"I:\s+(-?\d+(?:\.\d+)?)\s+LUFS"),
        "loudness_range_lu": _extract(r"LRA:\s+(-?\d+(?:\.\d+)?)\s+LU"),
        "true_peak_dbtp": _extract(r"Peak:\s+(-?\d+(?:\.\d+)?)\s+dBFS"),
    }


def evaluate_spotify_target(integrated_lufs: float | None, true_peak_dbtp: float | None) -> dict[str, Any]:
    """Evaluate Spotify streaming compliance (mirrors services/ai-music-detector/app/release_check.py)."""
    if integrated_lufs is None:
        return {
            "target_lufs": SPOTIFY_TARGET_LUFS,
            "recommended_max_true_peak_dbtp": SPOTIFY_STANDARD_MAX_TRUE_PEAK_DBTP,
            "loudness_status": "unmeasurable",
            "true_peak_status": "unmeasurable" if true_peak_dbtp is None else (
                "clipping_risk" if true_peak_dbtp > SPOTIFY_STANDARD_MAX_TRUE_PEAK_DBTP else "optimal"
            ),
            "overall_status": "unmeasurable",
            "recommended_gain_db": None,
        }

    recommended_max_peak = (
        SPOTIFY_LOUD_MAX_TRUE_PEAK_DBTP
        if integrated_lufs > SPOTIFY_TARGET_LUFS
        else SPOTIFY_STANDARD_MAX_TRUE_PEAK_DBTP
    )
    recommended_gain_db = round(SPOTIFY_TARGET_LUFS - integrated_lufs, 2)

    if integrated_lufs < SPOTIFY_TARGET_LUFS - SPOTIFY_OPTIMAL_TOLERANCE_LU:
        loudness_status = "too_quiet"
    elif integrated_lufs > SPOTIFY_TARGET_LUFS + SPOTIFY_OPTIMAL_TOLERANCE_LU:
        loudness_status = "too_loud"
    else:
        loudness_status = "optimal"

    if true_peak_dbtp is None:
        true_peak_status = "unmeasurable"
    elif true_peak_dbtp > recommended_max_peak:
        true_peak_status = "clipping_risk"
    else:
        true_peak_status = "optimal"

    if true_peak_status == "clipping_risk":
        overall_status = "clipping_risk"
    elif loudness_status != "optimal":
        overall_status = loudness_status
    else:
        overall_status = "optimal"

    return {
        "target_lufs": SPOTIFY_TARGET_LUFS,
        "recommended_max_true_peak_dbtp": recommended_max_peak,
        "loudness_status": loudness_status,
        "true_peak_status": true_peak_status,
        "overall_status": overall_status,
        "recommended_gain_db": recommended_gain_db,
    }


def compute_streaming_sha256(file_path: Path, chunk_size: int = STREAM_HASH_CHUNK_BYTES) -> tuple[str, float]:
    """Compute SHA-256 via 4 MB streaming chunks (mirrors SunoPull client-side hashing)."""
    t0 = time.perf_counter()
    h = hashlib.sha256()
    with file_path.open("rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return h.hexdigest(), round(elapsed_ms, 3)


def _decode_to_pcm_wav(audio_path: Path, wav_path: Path) -> None:
    """Decode arbitrary input audio to stereo 48 kHz 16-bit PCM WAV via ffmpeg."""
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-v", "error",
        "-y",
        "-i", str(audio_path),
        "-ac", "2",
        "-ar", str(ANALYSIS_SAMPLE_RATE),
        "-sample_fmt", "s16",
        str(wav_path),
    ]
    subprocess.run(cmd, check=True, capture_output=True)


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (pct / 100.0) * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def analyze_pcm_time_and_spectrum(wav_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """Compute time-domain dynamics, stereo correlation/width, and Welch FFT band energy metrics."""
    with wave.open(str(wav_path), "rb") as wf:
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        sample_rate = wf.getframerate()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)

    if n_channels != 2 or sampwidth != 2 or n_frames == 0:
        raise ValueError(f"Unexpected WAV format: ch={n_channels}, sw={sampwidth}, frames={n_frames}")

    total_samples = n_frames * 2
    ints = struct.unpack(f"<{total_samples}h", raw)
    scale = 1.0 / 32768.0

    left = [ints[i] * scale for i in range(0, total_samples, 2)]
    right = [ints[i] * scale for i in range(1, total_samples, 2)]
    mono = [(l + r) * 0.5 for l, r in zip(left, right)]

    # 1. RMS, Sample Peak, Crest Factor
    mono_sq_sum = 0.0
    peak_abs = 0.0
    for s in mono:
        a = abs(s)
        if a > peak_abs:
            peak_abs = a
        mono_sq_sum += s * s
    rms_val = math.sqrt(mono_sq_sum / n_frames)

    if rms_val <= 1e-9 or peak_abs <= 1e-9:
        time_metrics = {
            "rms_dbfs": None,
            "sample_peak_dbfs": None,
            "crest_factor_db": None,
            "dynamic_range_p95_p10_db": None,
            "stereo_correlation": None,
            "stereo_width_side_mid_full": None,
            "stereo_width_side_mid_hp250": None,
        }
        spec_metrics = {
            "fft_size": FFT_SIZE,
            "fft_frames": 0,
            "band_20_250hz_pct": None,
            "band_250_3500hz_pct": None,
            "band_3500_9000hz_pct": None,
            "band_6000_12000hz_pct": None,
            "band_12000_20000hz_pct": None,
            "spectral_centroid_hz": None,
            "spectral_rolloff_85_hz": None,
            "spectral_flatness_6_12khz": None,
        }
        return time_metrics, spec_metrics

    rms_dbfs = 20.0 * math.log10(rms_val)
    sample_peak_dbfs = 20.0 * math.log10(peak_abs)
    crest_factor_db = 20.0 * math.log10(peak_abs / rms_val)

    # 2. Short-term dynamic range (400 ms non-overlapping RMS P95 - P10, gated at -70 dBFS)
    win_400ms = int(sample_rate * 0.4)
    block_dbs: list[float] = []
    for start in range(0, n_frames - win_400ms + 1, win_400ms):
        ss = 0.0
        for s in mono[start : start + win_400ms]:
            ss += s * s
        b_rms = math.sqrt(ss / win_400ms)
        if b_rms > 1e-4:  # > -80 dBFS active audio gate
            b_db = 20.0 * math.log10(b_rms)
            if b_db >= -70.0:
                block_dbs.append(b_db)
    block_dbs.sort()
    dyn_p95_p10 = round(_percentile(block_dbs, 95) - _percentile(block_dbs, 10), 2) if len(block_dbs) >= 2 else None

    # 3. Stereo correlation and full-band Mid/Side width
    dot_lr = 0.0
    l_sq = 0.0
    r_sq = 0.0
    mid_sq = 0.0
    side_sq = 0.0
    for l, r in zip(left, right):
        dot_lr += l * r
        l_sq += l * l
        r_sq += r * r
        m = (l + r) * 0.5
        sd = (l - r) * 0.5
        mid_sq += m * m
        side_sq += sd * sd
    denom = math.sqrt(l_sq * r_sq)
    stereo_corr = max(-1.0, min(1.0, dot_lr / denom)) if denom > 1e-12 else 0.0
    mid_rms = math.sqrt(mid_sq / n_frames)
    side_rms = math.sqrt(side_sq / n_frames)
    stereo_width_full = side_rms / mid_rms if mid_rms > 1e-9 else 0.0

    # 4. 250 Hz High-Pass Stereo Width (mirrors services/audio-humanizer/app/processing.py measure_acoustics)
    hp_coeffs = biquad_highpass_coeffs(250.0, sample_rate)
    hp_l = apply_biquad(left, hp_coeffs)
    hp_r = apply_biquad(right, hp_coeffs)
    hp_mid_sq = 0.0
    hp_side_sq = 0.0
    for l, r in zip(hp_l, hp_r):
        m = (l + r) * 0.5
        sd = (l - r) * 0.5
        hp_mid_sq += m * m
        hp_side_sq += sd * sd
    hp_mid_rms = math.sqrt(hp_mid_sq / n_frames)
    hp_side_rms = math.sqrt(hp_side_sq / n_frames)
    stereo_width_hp250 = hp_side_rms / hp_mid_rms if hp_mid_rms > 1e-9 else 0.0

    # 5. Welch average power spectral density via pure-Python radix-2 FFT
    half_bins = FFT_SIZE // 2 + 1
    psd_accum = [0.0] * half_bins
    # Step size = FFT_SIZE (non-overlapping Hann frames over full track; fast & deterministic)
    # For tracks < 10s, use 50% overlap for higher spectral stability
    hop = FFT_SIZE // 2 if n_frames < sample_rate * 12 else FFT_SIZE
    n_fft_frames = 0
    for start in range(0, n_frames - FFT_SIZE + 1, hop):
        frame = [mono[start + i] * _HANN_WIN[i] for i in range(FFT_SIZE)]
        spec = radix2_fft(frame)
        for b in range(half_bins):
            c = spec[b]
            psd_accum[b] += c.real * c.real + c.imag * c.imag
        n_fft_frames += 1

    if n_fft_frames == 0:
        padded = [mono[i] * _HANN_WIN[i] if i < n_frames else 0.0 for i in range(FFT_SIZE)]
        spec = radix2_fft(padded)
        for b in range(half_bins):
            c = spec[b]
            psd_accum[b] += c.real * c.real + c.imag * c.imag
        n_fft_frames = 1

    psd = [v / n_fft_frames for v in psd_accum]
    bin_hz = sample_rate / FFT_SIZE

    def _band_sum(f_lo: float, f_hi: float) -> float:
        s = 0.0
        for b in range(half_bins):
            freq = b * bin_hz
            if f_lo <= freq < f_hi:
                s += psd[b]
        return s

    total_energy = sum(psd[1:])  # exclude DC bin
    if total_energy <= 1e-20:
        total_energy = 1e-20

    e_sub = _band_sum(20.0, 250.0)
    e_mid = _band_sum(250.0, 3500.0)
    e_harsh = _band_sum(3500.0, 9000.0)
    e_shimmer = _band_sum(6000.0, 12000.0)
    e_air = _band_sum(12000.0, 20000.0)

    # Spectral centroid (power-weighted mean frequency)
    weighted_freq = sum((b * bin_hz) * psd[b] for b in range(1, half_bins))
    centroid_hz = weighted_freq / total_energy

    # 85% spectral rolloff
    cum = 0.0
    target_85 = 0.85 * total_energy
    rolloff_hz = 0.0
    for b in range(1, half_bins):
        cum += psd[b]
        if cum >= target_85:
            rolloff_hz = b * bin_hz
            break

    # Spectral flatness in 6–12 kHz shimmer/metallic band (geometric / arithmetic mean)
    shimmer_bins = [max(psd[b], 1e-24) for b in range(1, half_bins) if 6000.0 <= b * bin_hz < 12000.0]
    if shimmer_bins:
        log_mean = sum(math.log(v) for v in shimmer_bins) / len(shimmer_bins)
        arith_mean = sum(shimmer_bins) / len(shimmer_bins)
        flatness_6_12k = math.exp(log_mean) / max(arith_mean, 1e-24)
    else:
        flatness_6_12k = 0.0

    time_metrics = {
        "rms_dbfs": round(rms_dbfs, 2),
        "sample_peak_dbfs": round(sample_peak_dbfs, 2),
        "crest_factor_db": round(crest_factor_db, 2),
        "dynamic_range_p95_p10_db": dyn_p95_p10,
        "stereo_correlation": round(stereo_corr, 4),
        "stereo_width_side_mid_full": round(stereo_width_full, 4),
        "stereo_width_side_mid_hp250": round(stereo_width_hp250, 4),
    }
    spec_metrics = {
        "fft_size": FFT_SIZE,
        "fft_frames": n_fft_frames,
        "band_20_250hz_pct": round((e_sub / total_energy) * 100.0, 2),
        "band_250_3500hz_pct": round((e_mid / total_energy) * 100.0, 2),
        "band_3500_9000hz_pct": round((e_harsh / total_energy) * 100.0, 2),
        "band_6000_12000hz_pct": round((e_shimmer / total_energy) * 100.0, 2),
        "band_12000_20000hz_pct": round((e_air / total_energy) * 100.0, 2),
        "spectral_centroid_hz": round(centroid_hz, 1),
        "spectral_rolloff_85_hz": round(rolloff_hz, 1),
        "spectral_flatness_6_12khz": round(flatness_6_12k, 4),
    }
    return time_metrics, spec_metrics


def analyze_single_audio(args: tuple[str, str, str, str]) -> dict[str, Any]:
    """Worker function to run full acoustic + loudness + cryptographic measurement on one file."""
    rel_path, abs_path_str, suite_id, role = args
    audio_path = Path(abs_path_str)
    sha256_hex, hash_ms = compute_streaming_sha256(audio_path)
    meta = run_ffprobe(audio_path)
    ebur = run_ebur128(audio_path)
    spotify = evaluate_spotify_target(ebur["integrated_lufs"], ebur["true_peak_dbtp"])

    with tempfile.TemporaryDirectory(prefix="sunopull_bench_") as tmpdir:
        wav_path = Path(tmpdir) / "decoded.wav"
        _decode_to_pcm_wav(audio_path, wav_path)
        time_metrics, spec_metrics = analyze_pcm_time_and_spectrum(wav_path)

    return {
        "file": rel_path,
        "suite": suite_id,
        "role": role,
        "sha256": sha256_hex,
        "hash_time_ms": hash_ms,
        **meta,
        "ebur128": ebur,
        "spotify_target_check": spotify,
        "time_domain": time_metrics,
        "spectral_fft": spec_metrics,
    }


# ---------------------------------------------------------------------------
# Pure-Python RFC 3161 ASN.1 DER & OpenTimestamps v1 offline verifiers
# ---------------------------------------------------------------------------

def _parse_der_node(data: bytes, offset: int = 0) -> dict[str, Any]:
    if offset < 0 or offset + 2 > len(data):
        raise ValueError("der_truncated_header")
    tag = data[offset]
    first_len = data[offset + 1]
    if (first_len & 0x80) == 0:
        val_len = first_len
        hdr_len = 2
    else:
        n_octets = first_len & 0x7F
        if n_octets == 0 or n_octets > 4 or offset + 2 + n_octets > len(data):
            raise ValueError("der_invalid_length")
        val_len = int.from_bytes(data[offset + 2 : offset + 2 + n_octets], "big")
        hdr_len = 2 + n_octets
    val_start = offset + hdr_len
    end = val_start + val_len
    if end > len(data):
        raise ValueError("der_truncated_value")
    return {
        "tag": tag,
        "start": offset,
        "end": end,
        "value": data[val_start:end],
        "raw": data[offset:end],
    }


def _parse_der_children(node: dict[str, Any]) -> list[dict[str, Any]]:
    children = []
    cur = 0
    val = node["value"]
    while cur < len(val):
        child = _parse_der_node(val, cur)
        children.append(child)
        cur = child["end"]
    return children


def _decode_oid(raw: bytes) -> str:
    arcs = [raw[0] // 40, raw[0] % 40]
    cur = 0
    for b in raw[1:]:
        cur = (cur << 7) | (b & 0x7F)
        if (b & 0x80) == 0:
            arcs.append(cur)
            cur = 0
    return ".".join(str(a) for a in arcs)


def verify_rfc3161_tsr(tsr_path: Path, expected_sha256: str | None = None) -> dict[str, Any]:
    """Parse an RFC 3161 ASN.1 DER TimeStampResp file offline (mirrors asn1-rfc3161.ts)."""
    data = tsr_path.read_bytes()
    root = _parse_der_node(data, 0)
    if root["tag"] != 0x30:
        raise ValueError("Invalid root SEQUENCE in TSR")
    root_children = _parse_der_children(root)
    status_info = _parse_der_children(root_children[0])
    pki_status = int.from_bytes(status_info[0]["value"], "big")

    content_info_children = _parse_der_children(root_children[1])
    content_type_oid = _decode_oid(content_info_children[0]["value"])
    signed_data = _parse_der_node(content_info_children[1]["value"], 0)
    signed_data_children = _parse_der_children(signed_data)
    has_signer_infos = len(signed_data_children) >= 4

    encap_children = _parse_der_children(signed_data_children[2])
    econtent_type_oid = _decode_oid(encap_children[0]["value"])
    tst_octet = _parse_der_node(encap_children[1]["value"], 0)
    tst_info = _parse_der_node(tst_octet["value"], 0)
    tst_children = _parse_der_children(tst_info)

    policy_oid = _decode_oid(tst_children[1]["value"])
    msg_imprint_children = _parse_der_children(tst_children[2])
    hash_alg_oid = _decode_oid(_parse_der_children(msg_imprint_children[0])[0]["value"])
    msg_hash_hex = msg_imprint_children[1]["value"].hex()
    serial_hex = tst_children[3]["value"].lstrip(b"\x00").hex().upper() or "00"
    gen_time_raw = tst_children[4]["value"].decode("ascii")

    hash_matches = (msg_hash_hex == expected_sha256.lower()) if expected_sha256 else None
    return {
        "file": tsr_path.name,
        "byte_length": len(data),
        "der_structure_valid": True,
        "pki_status": pki_status,
        "content_type_oid": content_type_oid,
        "econtent_type_oid": econtent_type_oid,
        "policy_oid": policy_oid,
        "hash_algorithm_oid": hash_alg_oid,
        "message_hash_sha256": msg_hash_hex,
        "serial_hex": serial_hex,
        "gen_time_raw": gen_time_raw,
        "has_cms_signer_infos": has_signer_infos,
        "note": (
            "Full CMS SignedData with signerInfos (ready for OpenSSL CA signature check)"
            if has_signer_infos
            else "Structural ASN.1 DER sample fixture without CA signerInfos (production proofs include DigiCert/freeTSA X.509 signerInfos)"
        ),
        "expected_sha256_matches": hash_matches,
    }


def _read_varuint(data: bytes, offset: int) -> tuple[int, int]:
    val = 0
    shift = 0
    while offset < len(data):
        b = data[offset]
        offset += 1
        val |= (b & 0x7F) << shift
        if (b & 0x80) == 0:
            return val, offset
        shift += 7
    raise ValueError("ots_varuint_truncated")


def verify_ots_file(ots_path: Path, expected_sha256: str | None = None) -> dict[str, Any]:
    """Parse an OpenTimestamps v1 binary `.ots` proof offline (mirrors opentimestamps.ts)."""
    data = ots_path.read_bytes()
    magic_len = len(OTS_HEADER_MAGIC)
    if len(data) <= magic_len + 34 or data[:magic_len] != OTS_HEADER_MAGIC:
        raise ValueError("Invalid OTS v1 magic header")
    version = data[magic_len]
    hash_op = data[magic_len + 1]
    digest = data[magic_len + 2 : magic_len + 34]
    digest_hex = digest.hex()

    cur = magic_len + 34
    current_msg = digest
    ops_count = 0
    pending_uri: str | None = None
    btc_height: int | None = None

    while cur < len(data):
        tag = data[cur]
        cur += 1
        if tag in (0xF0, 0xF1):  # APPEND / PREPEND
            arg_len, cur = _read_varuint(data, cur)
            arg = data[cur : cur + arg_len]
            cur += arg_len
            current_msg = (current_msg + arg) if tag == 0xF0 else (arg + current_msg)
            ops_count += 1
        elif tag == 0x08:  # SHA256
            current_msg = hashlib.sha256(current_msg).digest()
            ops_count += 1
        elif tag == 0x00:  # ATTESTATION
            att_tag = data[cur : cur + 8]
            cur += 8
            payload_len, cur = _read_varuint(data, cur)
            payload = data[cur : cur + payload_len]
            cur += payload_len
            if att_tag == OTS_PENDING_ATTESTATION_TAG:
                uri_len, u_start = _read_varuint(payload, 0)
                pending_uri = payload[u_start : u_start + uri_len].decode("utf-8", errors="replace")
            elif att_tag == OTS_BITCOIN_ATTESTATION_TAG:
                btc_height, _ = _read_varuint(payload, 0)
            break
        else:
            break

    hash_matches = (digest_hex == expected_sha256.lower()) if expected_sha256 else None
    return {
        "file": ots_path.name,
        "byte_length": len(data),
        "ots_v1_header_valid": version == 1 and hash_op == 0x08,
        "version": version,
        "hash_op_hex": f"0x{hash_op:02x}",
        "digest_sha256": digest_hex,
        "merkle_ops_executed": ops_count,
        "commitment_hex": current_msg.hex(),
        "status": "confirmed" if btc_height is not None else "pending",
        "pending_calendar_uri": pending_uri,
        "bitcoin_block_height": btc_height,
        "expected_sha256_matches": hash_matches,
    }


def build_canonical_evidence_chain_root(
    proof_id: str,
    issued_at_iso: str,
    primary_audio_sha256: str,
    source_audio_sha256: str | None,
    contribution_ids: list[str],
    linked_hashes: list[dict[str, str]],
    usco_draft: dict[str, str],
) -> tuple[str, str]:
    """
    Deterministic `evidence-chain-canonical.json` serializer matching
    `buildCanonicalEvidenceChain()` in src/lib/co-creation-proof/usco-draft.ts.
    """
    sorted_linked = sorted(
        [{"role": item["role"], "sha256": item["sha256"].lower()} for item in linked_hashes],
        key=lambda x: (x["role"], x["sha256"]),
    )
    canonical_obj = {
        "schemaVersion": "2.0",
        "proofId": proof_id,
        "issuedAt": issued_at_iso,
        "primaryAudioSha256": primary_audio_sha256.lower(),
        "sourceAudioSha256": source_audio_sha256.lower() if source_audio_sha256 else None,
        "contributionIds": sorted(contribution_ids),
        "linkedEvidenceHashes": sorted_linked,
        "uscoDraft": {
            "recommendedFormCode": usco_draft["recommendedFormCode"],
            "materialExcluded": usco_draft["materialExcluded"],
            "newMaterialIncluded": usco_draft["newMaterialIncluded"],
            "noteToCo": usco_draft["noteToCo"],
        },
    }
    canonical_json = json.dumps(canonical_obj, indent=2, ensure_ascii=False) + "\n"
    root_sha256 = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
    return canonical_json, root_sha256


# ---------------------------------------------------------------------------
# Benchmark suite definition & pairwise delta aggregation
# ---------------------------------------------------------------------------

def build_benchmark_manifest(audio_root: Path) -> list[tuple[str, str, str, str]]:
    """
    Build the curated benchmark list covering all real public audio demos in
    SunoPull's `public/audio/` directory, organized into 6 analytical suites.
    """
    specs: list[tuple[str, str, str]] = [
        # Suite A: Browser DAW Human Vocal Overdub (3-node real demo)
        ("record-vocals-cases/acoustic-ai-original.mp3", "suite_a_vocal_overdub", "ai_original"),
        ("record-vocals-cases/acoustic-backing.mp3", "suite_a_vocal_overdub", "isolated_backing"),
        ("record-vocals-cases/acoustic-human-mix.mp3", "suite_a_vocal_overdub", "human_vocal_mix"),

        # Suite B: RVC v2 Vocal Replacement (3 genres x 3 nodes)
        ("vocal-replacer-cases/case1-voice.mp3", "suite_b_vocal_replacer_citypop", "reference_voice"),
        ("vocal-replacer-cases/case1-target.mp3", "suite_b_vocal_replacer_citypop", "target_song"),
        ("vocal-replacer-cases/case1-covered.mp3", "suite_b_vocal_replacer_citypop", "covered_output"),
        ("vocal-replacer-cases/case2-voice.mp3", "suite_b_vocal_replacer_acoustic", "reference_voice"),
        ("vocal-replacer-cases/case2-target.mp3", "suite_b_vocal_replacer_acoustic", "target_song"),
        ("vocal-replacer-cases/case2-covered.mp3", "suite_b_vocal_replacer_acoustic", "covered_output"),
        ("vocal-replacer-cases/case3-voice.mp3", "suite_b_vocal_replacer_rock", "reference_voice"),
        ("vocal-replacer-cases/case3-target.mp3", "suite_b_vocal_replacer_rock", "target_song"),
        ("vocal-replacer-cases/case3-covered.mp3", "suite_b_vocal_replacer_rock", "covered_output"),

        # Suite C: 12-Stem Separation & MIDI Re-Synthesis (Acoustic Remix Case)
        ("cases/acoustic-remix/original.mp3", "suite_c_12stem_decomposition", "full_original"),
        ("cases/acoustic-remix/instrumental.mp3", "suite_c_12stem_decomposition", "2stem_instrumental"),
        ("cases/acoustic-remix/midi/midi_preview.mp3", "suite_c_12stem_decomposition", "midi_resynthesis"),
        ("cases/acoustic-remix/stems/vocals.mp3", "suite_c_12stem_decomposition", "stem_vocals"),
        ("cases/acoustic-remix/stems/backing_vocals.mp3", "suite_c_12stem_decomposition", "stem_backing_vocals"),
        ("cases/acoustic-remix/stems/drums.mp3", "suite_c_12stem_decomposition", "stem_drums"),
        ("cases/acoustic-remix/stems/bass.mp3", "suite_c_12stem_decomposition", "stem_bass"),
        ("cases/acoustic-remix/stems/guitar.mp3", "suite_c_12stem_decomposition", "stem_guitar"),
        ("cases/acoustic-remix/stems/keyboard.mp3", "suite_c_12stem_decomposition", "stem_keyboard"),
        ("cases/acoustic-remix/stems/percussion.mp3", "suite_c_12stem_decomposition", "stem_percussion"),
        ("cases/acoustic-remix/stems/strings.mp3", "suite_c_12stem_decomposition", "stem_strings"),
        ("cases/acoustic-remix/stems/synth.mp3", "suite_c_12stem_decomposition", "stem_synth"),
        ("cases/acoustic-remix/stems/fx.mp3", "suite_c_12stem_decomposition", "stem_fx"),
        ("cases/acoustic-remix/stems/brass.mp3", "suite_c_12stem_decomposition", "stem_brass"),
        ("cases/acoustic-remix/stems/woodwinds.mp3", "suite_c_12stem_decomposition", "stem_woodwinds"),

        # Suite D: 6-Stem Separation Case (Answer For Me)
        ("cases/answer-for-me/original.mp3", "suite_d_6stem_decomposition", "full_original"),
        ("cases/answer-for-me/stems/vocals.mp3", "suite_d_6stem_decomposition", "stem_vocals"),
        ("cases/answer-for-me/stems/drums.mp3", "suite_d_6stem_decomposition", "stem_drums"),
        ("cases/answer-for-me/stems/bass.mp3", "suite_d_6stem_decomposition", "stem_bass"),
        ("cases/answer-for-me/stems/guitar.mp3", "suite_d_6stem_decomposition", "stem_guitar"),
        ("cases/answer-for-me/stems/piano.mp3", "suite_d_6stem_decomposition", "stem_piano"),
        ("cases/answer-for-me/stems/other.mp3", "suite_d_6stem_decomposition", "stem_other"),

        # Suite E: Arrangement, Remix, Key/BPM DSP, Extension & MIDI Transformation Pairs
        ("add-vocals-citypop-before.mp3", "suite_e_transformations", "add_vocals_before"),
        ("add-vocals-citypop-after.mp3", "suite_e_transformations", "add_vocals_after"),
        ("remix-vocal-rock-before.mp3", "suite_e_transformations", "remix_rock_before"),
        ("remix-vocal-acoustic-after.mp3", "suite_e_transformations", "remix_acoustic_after"),
        ("remix-piano-melody-before.mp3", "suite_e_transformations", "remix_piano_before"),
        ("remix-cinematic-after.mp3", "suite_e_transformations", "remix_cinematic_after"),
        ("key-bpm-demo.mp3", "suite_e_transformations", "key_bpm_before"),
        ("key-bpm-demo-changed.mp3", "suite_e_transformations", "key_bpm_after"),
        ("extend-before.mp3", "suite_e_transformations", "extend_before"),
        ("extend-after.mp3", "suite_e_transformations", "extend_after"),
        ("midi/original.mp3", "suite_e_transformations", "midi_groove_original"),
        ("midi/midi_preview.mp3", "suite_e_transformations", "midi_groove_resynthesis"),

        # Suite F: Unmastered AI Generation Showcase Baseline (6 Genres)
        ("showcase-uplifting.mp3", "suite_f_ai_baseline_genres", "genre_uplifting"),
        ("showcase-lofi.mp3", "suite_f_ai_baseline_genres", "genre_lofi"),
        ("showcase-synthwave.mp3", "suite_f_ai_baseline_genres", "genre_synthwave"),
        ("showcase-romantic.mp3", "suite_f_ai_baseline_genres", "genre_romantic"),
        ("showcase-adventure.mp3", "suite_f_ai_baseline_genres", "genre_adventure"),
        ("showcase-festive.mp3", "suite_f_ai_baseline_genres", "genre_festive"),
    ]

    tasks: list[tuple[str, str, str, str]] = []
    for rel, suite, role in specs:
        full = audio_root / rel
        if full.is_file():
            tasks.append((rel, str(full), suite, role))
    return tasks


def compute_pairwise_deltas(by_file: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Compute exact Before -> After deltas across all paired transformation demos."""
    pairs = [
        ("P1_Vocal_Overdub_Acoustic", "record-vocals-cases/acoustic-ai-original.mp3", "record-vocals-cases/acoustic-human-mix.mp3"),
        ("P2_RVC_Vocal_Replace_CityPop", "vocal-replacer-cases/case1-target.mp3", "vocal-replacer-cases/case1-covered.mp3"),
        ("P3_RVC_Vocal_Replace_Acoustic", "vocal-replacer-cases/case2-target.mp3", "vocal-replacer-cases/case2-covered.mp3"),
        ("P4_RVC_Vocal_Replace_Rock", "vocal-replacer-cases/case3-target.mp3", "vocal-replacer-cases/case3-covered.mp3"),
        ("P5_MIDI_ReSynthesis_AcousticRemix", "cases/acoustic-remix/original.mp3", "cases/acoustic-remix/midi/midi_preview.mp3"),
        ("P6_MIDI_ReSynthesis_Groove", "midi/original.mp3", "midi/midi_preview.mp3"),
        ("P7_Add_Vocals_CityPop", "add-vocals-citypop-before.mp3", "add-vocals-citypop-after.mp3"),
        ("P8_Remix_Rock_to_Acoustic", "remix-vocal-rock-before.mp3", "remix-vocal-acoustic-after.mp3"),
        ("P9_Remix_Piano_to_Cinematic", "remix-piano-melody-before.mp3", "remix-cinematic-after.mp3"),
        ("P10_DSP_Key_BPM_Shift", "key-bpm-demo.mp3", "key-bpm-demo-changed.mp3"),
        ("P11_Track_Extension", "extend-before.mp3", "extend-after.mp3"),
    ]

    def _diff(a: float | None, b: float | None, ndigits: int = 2) -> float | None:
        if a is None or b is None:
            return None
        return round(b - a, ndigits)

    results = []
    for pair_id, before_key, after_key in pairs:
        if before_key not in by_file or after_key not in by_file:
            continue
        b = by_file[before_key]
        a = by_file[after_key]
        results.append({
            "pair_id": pair_id,
            "before_file": before_key,
            "after_file": after_key,
            "before_sha256_prefix": b["sha256"][:16],
            "after_sha256_prefix": a["sha256"][:16],
            "before": {
                "integrated_lufs": b["ebur128"]["integrated_lufs"],
                "true_peak_dbtp": b["ebur128"]["true_peak_dbtp"],
                "lra_lu": b["ebur128"]["loudness_range_lu"],
                "crest_factor_db": b["time_domain"]["crest_factor_db"],
                "stereo_correlation": b["time_domain"]["stereo_correlation"],
                "stereo_width_hp250": b["time_domain"]["stereo_width_side_mid_hp250"],
                "harsh_3_5_9khz_pct": b["spectral_fft"]["band_3500_9000hz_pct"],
                "shimmer_6_12khz_pct": b["spectral_fft"]["band_6000_12000hz_pct"],
                "air_12_20khz_pct": b["spectral_fft"]["band_12000_20000hz_pct"],
                "spectral_centroid_hz": b["spectral_fft"]["spectral_centroid_hz"],
            },
            "after": {
                "integrated_lufs": a["ebur128"]["integrated_lufs"],
                "true_peak_dbtp": a["ebur128"]["true_peak_dbtp"],
                "lra_lu": a["ebur128"]["loudness_range_lu"],
                "crest_factor_db": a["time_domain"]["crest_factor_db"],
                "stereo_correlation": a["time_domain"]["stereo_correlation"],
                "stereo_width_hp250": a["time_domain"]["stereo_width_side_mid_hp250"],
                "harsh_3_5_9khz_pct": a["spectral_fft"]["band_3500_9000hz_pct"],
                "shimmer_6_12khz_pct": a["spectral_fft"]["band_6000_12000hz_pct"],
                "air_12_20khz_pct": a["spectral_fft"]["band_12000_20000hz_pct"],
                "spectral_centroid_hz": a["spectral_fft"]["spectral_centroid_hz"],
            },
            "delta": {
                "integrated_lufs": _diff(b["ebur128"]["integrated_lufs"], a["ebur128"]["integrated_lufs"]),
                "true_peak_dbtp": _diff(b["ebur128"]["true_peak_dbtp"], a["ebur128"]["true_peak_dbtp"]),
                "lra_lu": _diff(b["ebur128"]["loudness_range_lu"], a["ebur128"]["loudness_range_lu"]),
                "crest_factor_db": _diff(b["time_domain"]["crest_factor_db"], a["time_domain"]["crest_factor_db"]),
                "stereo_correlation": _diff(b["time_domain"]["stereo_correlation"], a["time_domain"]["stereo_correlation"], 4),
                "stereo_width_hp250": _diff(b["time_domain"]["stereo_width_side_mid_hp250"], a["time_domain"]["stereo_width_side_mid_hp250"], 4),
                "harsh_3_5_9khz_pct": _diff(b["spectral_fft"]["band_3500_9000hz_pct"], a["spectral_fft"]["band_3500_9000hz_pct"]),
                "shimmer_6_12khz_pct": _diff(b["spectral_fft"]["band_6000_12000hz_pct"], a["spectral_fft"]["band_6000_12000hz_pct"]),
                "air_12_20khz_pct": _diff(b["spectral_fft"]["band_12000_20000hz_pct"], a["spectral_fft"]["band_12000_20000hz_pct"]),
                "spectral_centroid_hz": _diff(b["spectral_fft"]["spectral_centroid_hz"], a["spectral_fft"]["spectral_centroid_hz"], 1),
            },
        })
    return results


def summarize_full_mixes(tracks: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute aggregate streaming compliance & spectral distributions across full-mix tracks."""
    full_mix_roles = {
        "ai_original",
        "human_vocal_mix",
        "target_song",
        "covered_output",
        "full_original",
        "add_vocals_before",
        "add_vocals_after",
        "remix_rock_before",
        "remix_acoustic_after",
        "remix_piano_before",
        "remix_cinematic_after",
        "key_bpm_before",
        "key_bpm_after",
        "extend_before",
        "extend_after",
        "midi_groove_original",
        "genre_uplifting",
        "genre_lofi",
        "genre_synthwave",
        "genre_romantic",
        "genre_adventure",
        "genre_festive",
    }
    mixes = [t for t in tracks if t["role"] in full_mix_roles]
    if not mixes:
        return {}

    lufs_vals = [t["ebur128"]["integrated_lufs"] for t in mixes if t["ebur128"]["integrated_lufs"] is not None]
    tp_vals = [t["ebur128"]["true_peak_dbtp"] for t in mixes if t["ebur128"]["true_peak_dbtp"] is not None]
    crest_vals = [t["time_domain"]["crest_factor_db"] for t in mixes if t["time_domain"]["crest_factor_db"] is not None]
    harsh_vals = [t["spectral_fft"]["band_3500_9000hz_pct"] for t in mixes if t["spectral_fft"]["band_3500_9000hz_pct"] is not None]
    shim_vals = [t["spectral_fft"]["band_6000_12000hz_pct"] for t in mixes if t["spectral_fft"]["band_6000_12000hz_pct"] is not None]
    air_vals = [t["spectral_fft"]["band_12000_20000hz_pct"] for t in mixes if t["spectral_fft"]["band_12000_20000hz_pct"] is not None]
    width_vals = [t["time_domain"]["stereo_width_side_mid_hp250"] for t in mixes if t["time_domain"]["stereo_width_side_mid_hp250"] is not None]
    corr_vals = [t["time_domain"]["stereo_correlation"] for t in mixes if t["time_domain"]["stereo_correlation"] is not None]

    clipping_gt_m1 = sum(1 for v in tp_vals if v > -1.0)
    clipping_gt_0 = sum(1 for v in tp_vals if v > 0.0)
    too_loud = sum(1 for t in mixes if t["spotify_target_check"]["loudness_status"] == "too_loud")
    too_quiet = sum(1 for t in mixes if t["spotify_target_check"]["loudness_status"] == "too_quiet")
    optimal_overall = sum(1 for t in mixes if t["spotify_target_check"]["overall_status"] == "optimal")

    def _stats(vals: list[float], nd: int = 2) -> dict[str, float]:
        s = sorted(vals)
        return {
            "mean": round(sum(s) / len(s), nd),
            "median": round(_percentile(s, 50), nd),
            "min": round(s[0], nd),
            "max": round(s[-1], nd),
        }

    return {
        "full_mix_count": len(mixes),
        "true_peak_exceeds_minus_1_dbtp_count": clipping_gt_m1,
        "true_peak_exceeds_minus_1_dbtp_pct": round((clipping_gt_m1 / len(tp_vals)) * 100.0, 1),
        "true_peak_exceeds_0_dbtp_count": clipping_gt_0,
        "true_peak_exceeds_0_dbtp_pct": round((clipping_gt_0 / len(tp_vals)) * 100.0, 1),
        "spotify_loudness_too_loud_count": too_loud,
        "spotify_loudness_too_quiet_count": too_quiet,
        "spotify_overall_optimal_count": optimal_overall,
        "spotify_overall_optimal_pct": round((optimal_overall / len(mixes)) * 100.0, 1),
        "integrated_lufs": _stats(lufs_vals, 2),
        "true_peak_dbtp": _stats(tp_vals, 2),
        "crest_factor_db": _stats(crest_vals, 2),
        "harsh_3_5_9khz_pct": _stats(harsh_vals, 2),
        "shimmer_6_12khz_pct": _stats(shim_vals, 2),
        "air_12_20khz_pct": _stats(air_vals, 2),
        "stereo_width_hp250": _stats(width_vals, 4),
        "stereo_correlation": _stats(corr_vals, 4),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="SunoPull Research — Reproducible Acoustic, Loudness, and Cryptographic Provenance Benchmark"
    )
    parser.add_argument("--audio-root", type=Path, help="Path to public/audio directory containing real demo MP3s")
    parser.add_argument("--proof-dir", type=Path, help="Path to public/samples/proof directory for offline proof verification")
    parser.add_argument("--output", type=Path, default=Path("benchmark_results.json"), help="Output JSON report path")
    parser.add_argument("--workers", type=int, default=max(1, min(8, os.cpu_count() or 4)), help="Parallel worker processes")
    parser.add_argument("--verify-tsr", type=Path, help="Standalone mode: inspect & verify an RFC 3161 .tsr file")
    parser.add_argument("--verify-ots", type=Path, help="Standalone mode: inspect & verify an OpenTimestamps .ots file")
    parser.add_argument("--expected-sha256", type=str, help="Optional expected 64-char SHA-256 hex for standalone verification")
    parser.add_argument("--hash-file", type=Path, help="Standalone mode: compute 4 MB streaming SHA-256 of any local file")
    args = parser.parse_args()

    # Standalone cryptographic utilities
    if args.hash_file:
        digest, ms = compute_streaming_sha256(args.hash_file)
        print(json.dumps({
            "file": str(args.hash_file),
            "file_size_bytes": args.hash_file.stat().st_size,
            "sha256": digest,
            "chunk_size_bytes": STREAM_HASH_CHUNK_BYTES,
            "elapsed_ms": ms,
        }, indent=2))
        return 0

    if args.verify_tsr:
        print(json.dumps(verify_rfc3161_tsr(args.verify_tsr, args.expected_sha256), indent=2))
        return 0

    if args.verify_ots:
        print(json.dumps(verify_ots_file(args.verify_ots, args.expected_sha256), indent=2))
        return 0

    if not args.audio_root or not args.audio_root.is_dir():
        print("Error: --audio-root must point to an existing audio directory.", file=sys.stderr)
        return 2

    t_start = time.perf_counter()
    ffmpeg_ver = subprocess.check_output(["ffmpeg", "-version"], text=True).splitlines()[0]
    tasks = build_benchmark_manifest(args.audio_root)
    if not tasks:
        print(f"Error: no matching audio samples found under {args.audio_root}", file=sys.stderr)
        return 2

    print(f"[SunoPull Benchmark] Analyzing {len(tasks)} real public audio files using {args.workers} workers...")
    with concurrent.futures.ProcessPoolExecutor(max_workers=args.workers) as pool:
        track_results = list(pool.map(analyze_single_audio, tasks))

    by_file = {item["file"]: item for item in track_results}
    pairwise_deltas = compute_pairwise_deltas(by_file)
    full_mix_summary = summarize_full_mixes(track_results)

    # Cryptographic provenance verification benchmark
    total_bytes = sum(t["file_size_bytes"] for t in track_results)
    total_hash_ms = sum(t["hash_time_ms"] for t in track_results)
    throughput_mbs = round((total_bytes / (1024 * 1024)) / max(total_hash_ms / 1000.0, 1e-6), 1)

    provenance_section: dict[str, Any] = {
        "streaming_sha256_benchmark": {
            "files_hashed": len(track_results),
            "total_bytes": total_bytes,
            "chunk_size_bytes": STREAM_HASH_CHUNK_BYTES,
            "aggregate_hash_time_ms": round(total_hash_ms, 2),
            "effective_throughput_mb_per_sec": throughput_mbs,
        }
    }

    # Build a deterministic multi-file evidence chain root from Suite A real audio files
    if (
        "record-vocals-cases/acoustic-ai-original.mp3" in by_file
        and "record-vocals-cases/acoustic-backing.mp3" in by_file
        and "record-vocals-cases/acoustic-human-mix.mp3" in by_file
    ):
        ai_orig = by_file["record-vocals-cases/acoustic-ai-original.mp3"]
        backing = by_file["record-vocals-cases/acoustic-backing.mp3"]
        human_mix = by_file["record-vocals-cases/acoustic-human-mix.mp3"]
        usco_draft_sample = {
            "recommendedFormCode": "Form SR",
            "materialExcluded": "Pre-existing AI-generated audio elements, machine-generated musical accompaniment, and unedited synthetic instrumental or vocal stems.",
            "newMaterialIncluded": "Live human vocal performance and microphone recordings and creative human arrangement, 12-stem selection/editing, and manual mixing created and selected by the human author (SunoPull Research Benchmark).",
            "noteToCo": "Reproducible benchmark evidence chain linking real public Suite A audio files.",
        }
        canonical_json, chain_root = build_canonical_evidence_chain_root(
            proof_id="prf_benchmark_suite_a_2026",
            issued_at_iso="2026-12-21T00:00:00.000Z",
            primary_audio_sha256=human_mix["sha256"],
            source_audio_sha256=ai_orig["sha256"],
            contribution_ids=["recorded_vocals", "arrangement_mixing"],
            linked_hashes=[
                {"role": "ai_draft", "sha256": ai_orig["sha256"]},
                {"role": "stems_or_humanized", "sha256": backing["sha256"]},
            ],
            usco_draft=usco_draft_sample,
        )
        provenance_section["suite_a_canonical_evidence_chain"] = {
            "schema_version": "2.0",
            "primary_file": human_mix["file"],
            "primary_sha256": human_mix["sha256"],
            "linked_sources": [
                {"role": "ai_draft", "file": ai_orig["file"], "sha256": ai_orig["sha256"]},
                {"role": "stems_or_humanized", "file": backing["file"], "sha256": backing["sha256"]},
            ],
            "canonical_json_bytes": len(canonical_json.encode("utf-8")),
            "evidence_chain_root_sha256": chain_root,
        }

    # Verify public/samples/proof fixtures if provided
    if args.proof_dir and args.proof_dir.is_dir():
        manifest_path = args.proof_dir / "sample-proof-manifest.json"
        tsr_path = args.proof_dir / "sample-timestamp.tsr"
        ots_path = args.proof_dir / "sample-timestamp.ots"
        expected_hash = None
        if manifest_path.is_file():
            manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
            expected_hash = manifest_data.get("hashes", {}).get("primaryAudioSha256")
        fixture_checks: dict[str, Any] = {"expected_manifest_primary_sha256": expected_hash}
        if tsr_path.is_file():
            fixture_checks["rfc3161_sample_fixture"] = verify_rfc3161_tsr(tsr_path, expected_hash)
        if ots_path.is_file():
            fixture_checks["opentimestamps_sample_fixture"] = verify_ots_file(ots_path, expected_hash)
        provenance_section["public_proof_fixture_verification"] = fixture_checks

    elapsed_sec = round(time.perf_counter() - t_start, 2)
    report = {
        "benchmark_metadata": {
            "title": "SunoPull Research Acoustic, Loudness, and Cryptographic Provenance Benchmark (2026)",
            "author": "SunoPull Research",
            "website": "https://sunopull.com",
            "contact": "support@sunopull.com",
            "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "python_version": sys.version.split()[0],
            "ffmpeg_version": ffmpeg_ver,
            "analysis_sample_rate_hz": ANALYSIS_SAMPLE_RATE,
            "fft_size": FFT_SIZE,
            "fft_bin_resolution_hz": round(ANALYSIS_SAMPLE_RATE / FFT_SIZE, 4),
            "total_samples_measured": len(track_results),
            "total_duration_sec": round(sum(t["duration_sec"] for t in track_results), 2),
            "runtime_seconds": elapsed_sec,
        },
        "full_mix_summary": full_mix_summary,
        "pairwise_comparisons": pairwise_deltas,
        "provenance_verification": provenance_section,
        "tracks": track_results,
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"[SunoPull Benchmark] Done in {elapsed_sec}s. Wrote {len(track_results)} tracks to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
