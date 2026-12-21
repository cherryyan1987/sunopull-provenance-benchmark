# SunoPull Research — Cryptographic Provenance & Spectral Artifact Benchmark (2026)

Reproducible code, empirical measurements, and technical whitepaper for:

> **Cryptographic Co-Creation Provenance and Spectral Artifact Benchmarks for Hybrid Human–AI Music (2026)**  
> **Author:** SunoPull Research (`https://sunopull.com` · `support@sunopull.com`)  
> **Zenodo DOI (v1.0.0):** [`10.5281/zenodo.25472052`](https://doi.org/10.5281/zenodo.25472052) ([Zenodo Record](https://zenodo.org/records/25472052)) · **Concept DOI (All Versions):** [`10.5281/zenodo.25472051`](https://doi.org/10.5281/zenodo.25472051)  
> **Hugging Face Dataset:** [`cherryyan/sunopull-provenance-benchmark`](https://huggingface.co/datasets/cherryyan/sunopull-provenance-benchmark)

---

## Repository Contents

| File | Description |
| :--- | :--- |
| `whitepaper.md` | Full submission-ready English technical whitepaper (Markdown source). |
| `SunoPull-2026-Provenance-Spectral-Whitepaper.pdf` | Publication-formatted PDF ready for Zenodo (DataCite DOI), OSF Preprints, and Hugging Face. |
| `benchmark.py` | Zero-dependency Python script for ITU-R BS.1770-4 / EBU R128 loudness, true peak, time-domain dynamics, 250 Hz high-pass stereo width, Welch radix-2 FFT spectral artifact ratios, 4 MB streaming SHA-256, and offline RFC 3161 / OpenTimestamps inspection. |
| `benchmark_results.json` | Raw empirical measurements executed across 52 real, copyright-cleared public demo audio files (`1,374.41 s` total) and public proof structural fixtures. |
| `requirements.txt` | Dependency specification (Python >= 3.9 standard library + system `ffmpeg`/`ffprobe`; zero third-party Python packages required). |

---

## Key Empirical Highlights (`benchmark_results.json`)

- **52 Real Public Audio Files Measured** (`22,010,072 bytes`, `1,374.41 s` total, analyzed in `39.19 s` using 8 workers on `48 kHz` decoded PCM + `ffmpeg 8.1.1` `ebur128`).
- **Streaming Loudness & True-Peak Gap:** Across 27 full mixes, only **40.7% (11/27)** satisfy Spotify's `-14 ± 2 LUFS` and true-peak ceiling simultaneously; **29.6% (8/27)** exceed `-1.0 dBTP`. Among the 6 unmastered AI genre baselines (`Suite F`), **0/6 (0%)** pass overall compliance and **5/6 (83.3%)** trigger clipping risk (peaking at `+0.10 dBTP`).
- **6–12 kHz Shimmer Localization & Vocal Replacement:** Replacing an AI vocal with a human-style vocal mix (`Suite A`) lowers `6–12 kHz` energy share by **32.8%** (`2.01% → 1.35%`) and drops `6–12 kHz` spectral flatness by **43.8%** (`0.9264 → 0.5205`) at matched loudness (`-13.8 → -13.5 LUFS`). In 12-stem and 6-stem decomposition, `6–12 kHz` metallic noise is concentrated in AI `vocals` (`2.17%–4.84%`) and `fx`/`drums` residuals rather than harmonic instruments (`<= 0.05%`).
- **Zero-Upload Cryptographic Throughput:** Local 4 MB streaming `SHA-256` hashes all 52 audio files in **`92.79 ms`** (**`226.2 MB/s`**), with deterministic canonical evidence chain root computation (`schemaVersion: "2.0"`) and offline `.tsr` / `.ots` binary inspection.

---

## Quick Reproduction

### Prerequisites
- Python `>= 3.9` (standard library only; no `pip install` needed)
- `ffmpeg` and `ffprobe` available in `PATH`

### Run Full Benchmark
```bash
python3 benchmark.py \
  --audio-root /path/to/sunopull/public/audio \
  --proof-dir /path/to/sunopull/public/samples/proof \
  --output benchmark_results.json
```

### Standalone Offline Verification Commands
```bash
# Compute 4 MB streaming SHA-256 of any local audio master (zero upload)
python3 benchmark.py --hash-file /path/to/master.wav

# Inspect an RFC 3161 ASN.1 DER timestamp token (.tsr) offline
python3 benchmark.py --verify-tsr timestamp.tsr --expected-sha256 <64-char-hex>

# Inspect an OpenTimestamps v1 Bitcoin receipt (.ots) offline
python3 benchmark.py --verify-ots timestamp.ots --expected-sha256 <64-char-hex>
```

For full cryptographic signature verification of production SunoPull proof archives against a CA bundle or the Bitcoin blockchain:
```bash
openssl ts -verify -in timestamp.tsr -digest <64-char-hex> -CAfile <tsa-ca-bundle.pem>
ots upgrade timestamp.ots && ots verify timestamp.ots -f "master.wav"
```

---

## Citation (BibTeX)

```bibtex
@techreport{sunopull2026provenance,
  title       = {Cryptographic Co-Creation Provenance and Spectral Artifact Benchmarks for Hybrid Human--AI Music (2026)},
  author      = {{SunoPull Research}},
  year        = {2026},
  month       = dec,
  institution = {SunoPull Research},
  doi         = {10.5281/zenodo.25472052},
  url         = {https://doi.org/10.5281/zenodo.25472052},
  note        = {Reproducible technical whitepaper and acoustic benchmark dataset (https://sunopull.com)}
}
```

## Legal & Compliance Notice

SunoPull provides cryptographic timestamping, co-creation workflow documentation, and USCO filing draft templates for informational purposes only. Nothing in this repository constitutes legal advice or an official copyright registration, nor guarantees copyright office or streaming-platform approval.

## License

- Whitepaper (`whitepaper.md`, PDF): **CC BY 4.0**
- Benchmark script (`benchmark.py`): **MIT License**
