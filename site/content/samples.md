+++
title = "Synthetic Dolby Vision and audio samples"
nav_title = "Sample matrix"
wide = true
description = "Download tiny 100% synthetic non-copyright MKV and UHD Blu-ray ISO samples showcasing Profile 7 FEL, Profile 7 MEL, Profile 5, TrueHD Atmos, TrueHD 7.1, DTS:X, DTS-HD MA, DD+, DD+/Atmos, PGS, and SRT."
eyebrow = "Samples · Verification Suite"
lede = "Three compact 24-frame Matroska MKVs and three matching UHD Blu-ray ISOs generated completely from synthetic signals, paired with raw BDInfo, MediaInfo, ffprobe, and dovi_tool evidence outputs."
+++

> [!NOTE] Zero copyright content & zero Git LFS
> Every frame and audio access unit in `samples/` is synthesized by [`scripts/generate_samples.py`](https://github.com/Appz4Fun/DV-Analyzer/blob/main/scripts/generate_samples.py) using FFmpeg synthetic test patterns (`testsrc2`), lossless neutral `512` 10-bit frames (for MEL), generated audio waveforms with spec-compliant extension headers (TrueHD Atmos 16-ch, TrueHD 7.1, E-AC-3 JOC, DTS-HD MA XLL, DTS:X 7.1.4 + objects), synthetic `dovi_tool` + Python Profile 7 RPU bitstreams, and synthetic multi-language PGS/SRT captions. All 6 files total under 13 MiB combined in regular Git.

## Sample matrix

{{sample_matrix_table}}

## Coverage checklist

| Feature category | Specific showcase | Sample files verifying it |
| --- | --- | --- |
| **Dolby Vision Video** | Profile 7 FEL (`BL+FEL+RPU`, 24/24 non-neutral EL) | [`dv-p7-fel-sample.mkv`](sample-dv-p7-fel.md) · [`dv-p7-fel-sample.iso`](sample-dv-p7-fel.md) |
| **Dolby Vision Video** | Profile 7 MEL (`BL+MEL+RPU`, 24/24 neutral `512` EL) | [`dv-p7-mel-sample.mkv`](sample-dv-p7-mel.md) · [`dv-p7-mel-sample.iso`](sample-dv-p7-mel.md) |
| **Dolby Vision Video** | Profile 5 (`dvhe.05.06`, single-layer full-range IPTPQc2) | [`dv-p5-sample.mkv`](sample-dv-p5.md) · [`dv-p5-sample.iso`](sample-dv-p5.md) |
| **Object & Lossless Audio** | Dolby TrueHD Atmos (`MLP FBA 16-ch`, 7.1 + 6 objects, AC-3 core in ISO) | [FEL sample](sample-dv-p7-fel.md) (`eng`) · [P5 sample](sample-dv-p5.md) (`eng`) |
| **Lossless Audio** | Dolby TrueHD 7.1 (`MLP FBA`, 8ch, AC-3 core in ISO) | [FEL sample](sample-dv-p7-fel.md) (`fra`) |
| **Object & Lossless Audio** | DTS:X Master Audio (`DTS XLL X`, 7.1.4 + 10 objects + DTS core) | [MEL sample](sample-dv-p7-mel.md) (`eng`) |
| **Lossless Audio** | DTS-HD Master Audio (`DTS XLL`, 7.1 24-bit + DTS core) | [MEL sample](sample-dv-p7-mel.md) (`deu`) · [P5 sample](sample-dv-p5.md) (`fra`) |
| **Object & Spatial Audio** | Dolby Digital Plus / Atmos (`E-AC-3 JOC`, 5.1 + 10 objects, Complexity 16) | [MEL sample](sample-dv-p7-mel.md) (`fra`) · [P5 sample](sample-dv-p5.md) (`eng`) |
| **Lossy Surround Audio** | Dolby Digital Plus (`E-AC-3`, 5.1, 384 kbps) | [FEL sample](sample-dv-p7-fel.md) (`spa`) · [P5 sample](sample-dv-p5.md) (`jpn`) |
| **Bitmap Subtitles** | HDMV PGS (`.sup`) across `eng`, `fra`, `deu`, `spa`, `jpn` | All 6 `.mkv` and `.iso` files |
| **Text Subtitles** | UTF-8 SubRip (`.srt`) across `eng`, `fra`, `deu`, `spa`, `jpn` | All 3 `.mkv` files |

## Regenerating locally

Reproduce every sample and evidence JSON directly on any Docker-enabled host with `ffmpeg`, `mkvmerge`, and `tsMuxeR`:

```bash
python3 scripts/generate_samples.py \
  --image xbmc4lyfe/dv-analyzer:{{latest_image_tag}}
```
