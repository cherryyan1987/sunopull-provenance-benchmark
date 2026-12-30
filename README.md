# SunoPull Research — Cryptographic Provenance & Spectral Artifact Benchmark (2026)

> **License & Commercial Use (v1.1)**
> - **Whitepaper, Figures & Benchmark Data (`whitepaper.md`, PDF, `benchmark_results.json`):** Licensed under **[CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/)** (free for academic research, personal study, and non-commercial evaluation; attribution required).
> - **Code, Scripts & Tooling (`benchmark.py`):** Licensed under **[PolyForm Noncommercial 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0/)** (see `LICENSE` and `NOTICE`).
> - **Commercial Licensing & Collaboration:** Commercial entities, SaaS products, or media organizations wishing to integrate this benchmark, code, or data into commercial workflows must obtain prior written permission by emailing **`support@sunopull.com`**. Lightweight partnership terms—such as official attribution/backlinks to `https://sunopull.com`, co-authorship/acknowledgment credits, or technical collaboration—are welcome in exchange for a written commercial license.
> - **Need a no-setup browser workbench or commercial post-production tools?** Visit [`https://sunopull.com`](https://sunopull.com) or email `support@sunopull.com`.
>
> **v1.1 (2026-12-27):** Adds `CITATION.cff` (GitHub *Cite this repository* button), `NOTICE`, explicit `LICENSE` (PolyForm Noncommercial 1.0.0), read-only `meta` source/license headers in `benchmark_results.json`, and full cross-platform DOI links across Zenodo, Figshare, Mendeley Data, Kaggle, Hugging Face, and ORCID. The `v1.0.0` archived snapshot remains available under its original distribution terms (`CC BY 4.0` / `MIT`).

Reproducible code, empirical measurements, and technical whitepaper for:

> **Cryptographic Co-Creation Provenance and Spectral Artifact Benchmarks for Hybrid Human–AI Music (2026)**  
> **Author / Affiliation:** SunoPull Research (`Cherry Yan`, ORCID [`0009-0009-9104-2751`](https://orcid.org/0009-0009-9104-2751)) · [`https://sunopull.com/about`](https://sunopull.com/about) · `support@sunopull.com`  
> **Zenodo DOI (Technical Whitepaper):** [`10.5281/zenodo.25472052`](https://doi.org/10.5281/zenodo.25472052) ([Record](https://zenodo.org/records/25472052)) · **Concept DOI (All Versions):** [`10.5281/zenodo.25472051`](https://doi.org/10.5281/zenodo.25472051)  
> **Zenodo DOI (USCO Copyright Working Paper):** [`10.5281/zenodo.25550308`](https://doi.org/10.5281/zenodo.25550308)  
> **Figshare DOI:** [`10.6084/m9.figshare.35471533`](https://doi.org/10.6084/m9.figshare.35471533) · **Mendeley Data (Elsevier) DOI:** [`10.17632/2nrky3884k.1`](https://doi.org/10.17632/2nrky3884k.1)  
> **Dataset Mirrors:** [Hugging Face (`cherryyan/sunopull-provenance-benchmark`)](https://huggingface.co/datasets/cherryyan/sunopull-provenance-benchmark) · [Kaggle (`sunopullresearch/sunopull-ai-music-provenance-benchmark-2026`)](https://www.kaggle.com/datasets/sunopullresearch/sunopull-ai-music-provenance-benchmark-2026)

---

## How to Cite (One-Click BibTeX & GitHub *Cite this repository*)

> SunoPull Research (2026). *Cryptographic Co-Creation Provenance and Spectral Artifact Benchmarks for Hybrid Human–AI Music (2026)*. Zenodo DOI: `10.5281/zenodo.25472052`. Available at: `https://sunopull.com/about`.

```bibtex
@techreport{sunopull2026provenance,
  title       = {Cryptographic Co-Creation Provenance and Spectral Artifact Benchmarks for Hybrid Human--AI Music (2026)},
  author      = {Yan, Cherry and {SunoPull Research}},
  year        = {2026},
  month       = dec,
  institution = {SunoPull Research},
  doi         = {10.5281/zenodo.25472052},
  url         = {https://doi.org/10.5281/zenodo.25472052},
  note        = {Reproducible technical whitepaper and acoustic benchmark dataset (https://sunopull.com/about; ORCID: 0009-0009-9104-2751)}
}
```

---

## Repository Contents

| File | Description |
| :--- | :--- |
| `CITATION.cff` | CFF 1.2.0 machine-readable citation metadata (powers GitHub's *Cite this repository* button). |
| `LICENSE` | PolyForm Noncommercial 1.0.0 full text (governs code and scripts from `v1.1` onward). |
| `NOTICE` | Standard attribution string, dual-license notice, and `v1.0.0` historical snapshot boundary. |
| `whitepaper.md` | Full submission-ready English technical whitepaper (Markdown source). |
| `SunoPull-2026-Provenance-Spectral-Whitepaper.pdf` | Publication-formatted PDF archived on Zenodo, Figshare, Mendeley Data, Kaggle, and Hugging Face. |
| `benchmark.py` | Zero-dependency Python script for ITU-R BS.1770-4 / EBU R128 loudness, true peak, time-domain dynamics, 250 Hz high-pass stereo width, Welch radix-2 FFT spectral artifact ratios, 4 MB streaming SHA-256, and offline RFC 3161 / OpenTimestamps inspection. |
| `benchmark_results.json` | Raw empirical measurements executed across 52 real, copyright-cleared public demo audio files (`1,374.41 s` total) and public proof structural fixtures, with read-only `meta` source/license header (`v1.1`). |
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

## Related Tools

Browser-based post-production and diagnostic tools maintained by SunoPull Research alongside this benchmark:

- **AI Music Humanizer** ([`https://sunopull.com/ai-music-humanizer`](https://sunopull.com/ai-music-humanizer)) — 12-stem acoustic human–AI co-creation and aligned MIDI workflow for re-instrumenting AI-generated tracks with studio-sampled acoustic parts.
- **Song Analyzer** ([`https://sunopull.com/song-analyzer`](https://sunopull.com/song-analyzer)) — 4D audio quality and release-readiness diagnostics covering integrated loudness (LUFS), true peak, spectral artifacts, and tempo drift.
- **Audio Visualizer** ([`https://sunopull.com/audio-visualizer`](https://sunopull.com/audio-visualizer)) — Watermark-free 2D/Pro/3D audio visualizer and Spotify Canvas generator rendered directly from source audio.
- **AI Music Enhancer** ([`https://sunopull.com/ai-music-enhancer`](https://sunopull.com/ai-music-enhancer)) — Spectral clarity, vocal enhancement, and loudness-matched acoustic restoration workflow targeting streaming release dynamics (integrated LUFS and true-peak headroom).

## Legal & Compliance Notice

SunoPull provides cryptographic timestamping, co-creation workflow documentation, and USCO filing draft templates for informational purposes only. Nothing in this repository constitutes legal advice or an official copyright registration, nor guarantees copyright office or streaming-platform approval.

## License

- **Whitepaper, Figures & Benchmark Data (`whitepaper.md`, PDF, `benchmark_results.json`) — v1.1+:** **[CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/)** (attribution required; commercial use requires prior written permission via `support@sunopull.com`).
- **Benchmark Code & Scripts (`benchmark.py`) — v1.1+:** **[PolyForm Noncommercial 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0/)** (see `LICENSE` and `NOTICE`).
- **Historical Snapshot Boundary:** The archived `v1.0.0` release remains available under the original terms it was distributed with (`CC BY 4.0` / `MIT`).
