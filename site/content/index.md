+++
title = "DV-Analyzer"
nav_title = "Overview"
template = "home"
toc = false
description = "DV-Analyzer is a multi-arch container bundling bleeding-edge BDInfo, MediaInfo, FFmpeg/ffprobe, and dovi_tool to verify Dolby Vision and Blu-ray media."
eyebrow = "Multi-arch media verifier · linux/amd64 + linux/arm64"
headline = "Every bitstream verified,"
headline_accent = "raw tool outputs attached."
lede = "DV-Analyzer builds UniqProject/BDInfo, MediaArea/MediaInfo, FFmpeg/ffprobe, and quietvoid/dovi_tool directly from upstream source every night, producing reproducible evidence bundles for MKV, BDMV, and UHD Blu-ray ISO releases."
facts = ["Multi-arch linux/amd64 + linux/arm64", "Rebuilt nightly from upstream source", "Exact upstream git commits embedded", "Zero-neutral FEL residual counting"]
+++

> [!IMPORTANT] Nightly builds and sample verification
> Pre-built multi-arch images are published nightly to [`xbmc4lyfe/dv-analyzer`](https://hub.docker.com/r/xbmc4lyfe/dv-analyzer) with date tags (`YYYY-MM-DD-nightly`) and a rolling `:nightly` tag. Every run records an immutable tool manifest and summarizes upstream code changes on the [Changelog](changelog.md) page.

## Explore

<div class="cards">
<a class="card" href="usage.html"><p class="eyebrow">Overview</p><h3>Quick start &amp; CLI</h3><p>Analyze MKVs, BDMV folders, and UHD Blu-ray ISOs on Linux x86_64 and Apple Silicon arm64.</p></a>
<a class="card" href="samples.html"><p class="eyebrow">Samples</p><h3>Interactive sample matrix</h3><p>Download 3 synthetic non-copyright MKVs and 3 UHD Blu-ray ISOs with full BDInfo, MediaInfo, ffprobe, and dovi_tool outputs.</p></a>
<a class="card" href="tools.html"><p class="eyebrow">Overview</p><h3>Bundled tools &amp; commits</h3><p>Exact versions, upstream branches, and commit SHAs compiled into the latest nightly build.</p></a>
<a class="card" href="schema.html"><p class="eyebrow">Reference</p><h3>Evidence JSON schema</h3><p>How raw outputs, RPU digests, residual statistics, and tool provenance fit into evidence.json.</p></a>
<a class="card" href="changelog.html"><p class="eyebrow">Reference</p><h3>Nightly changelog</h3><p>Nightly image tags, multi-arch digests, and commit-by-commit changelogs summarized by Claude Opus 5.6.</p></a>
</div>

## What DV-Analyzer captures

For each input container (`.mkv`, `.m2ts`, `.iso`, or extracted `BDMV` directory), `dv-analyze analyze` executes a single deterministic pass and emits `evidence.json` alongside human-readable text reports:

- **Disc & playlist layout (`bdinfo-cli`):** Headless .NET 10 CLI built against `UniqProject/BDInfo@dev` scanning main-feature or all playlists, codec descriptors, audio object metadata (Dolby Atmos, DTS:X), and extracting the primary `.m2ts` clip from `.iso` images without mounting loop devices.
- **Container & stream tags (`mediainfo`):** Compiled from `MediaArea/ZenLib`, `MediaArea/MediaInfoLib`, and `MediaArea/MediaInfo` `master` branches, capturing both text report (`mediainfo.txt`) and structured JSON (`mediainfo.json`).
- **Low-level demux & codec headers (`ffprobe` / `ffmpeg`):** Compiled from `FFmpeg/FFmpeg@master` with `libbluray`, reporting format/stream headers, side data, channel layouts, and sample precision.
- **Dolby Vision RPU & enhancement layer verification (`dovi_tool`):** Compiled from `quietvoid/dovi_tool@main`, hashing the raw extracted HEVC elementary stream and `RPU.bin`, counting Profile 7 FEL vs MEL frames, and optionally decoding the 10-bit `yuv420p10le` enhancement layer (`--verify-residuals`) to count frames with non-neutral (`!= 512`) residual pixels.
- **Path sanitization & provenance (`manifest.json`):** Strips host filesystem paths when `--sanitize-name` is supplied and embeds exact image tags, OCI digests, and all 7 upstream git commit SHAs directly inside every evidence bundle.

## One-command scan

```bash
docker run --rm \
  -v "$PWD:/media:ro" \
  -v "$PWD/out:/out" \
  xbmc4lyfe/dv-analyzer:{{latest_image_tag}} \
  analyze /media/movie.mkv \
  -o /out \
  --verify-residuals \
  --sanitize-name movie.mkv
```
