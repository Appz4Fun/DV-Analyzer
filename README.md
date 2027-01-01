<div align="center">

# DV-Analyzer

Multi-arch (`linux/amd64` and `linux/arm64`) media analyzer container built nightly from bleeding-edge upstream sources for reproducible Blu-ray, MKV, M2TS, and Dolby Vision analysis.

[![Docker Hub](https://img.shields.io/badge/Docker_Hub-xbmc4lyfe%2Fdv--analyzer-2496ED?style=flat-square&logo=docker&logoColor=white)](https://hub.docker.com/r/xbmc4lyfe/dv-analyzer)
[![Docker Pulls](https://img.shields.io/docker/pulls/xbmc4lyfe/dv-analyzer?style=flat-square&logo=docker&logoColor=white&color=2496ED)](https://hub.docker.com/r/xbmc4lyfe/dv-analyzer)
[![Docker Image Size](https://img.shields.io/docker/image-size/xbmc4lyfe/dv-analyzer/nightly?style=flat-square&logo=docker&logoColor=white&label=image%20size&color=2496ED)](https://hub.docker.com/r/xbmc4lyfe/dv-analyzer/tags)
[![Nightly Build](https://img.shields.io/github/actions/workflow/status/Appz4Fun/DV-Analyzer/build-nightly.yml?branch=main&style=flat-square&logo=githubactions&logoColor=white&label=nightly%20build)](https://github.com/Appz4Fun/DV-Analyzer/actions/workflows/build-nightly.yml)
[![Platforms](https://img.shields.io/badge/platforms-linux%2Famd64%20%7C%20linux%2Farm64-0db7ed?style=flat-square&logo=linux&logoColor=white)](https://hub.docker.com/r/xbmc4lyfe/dv-analyzer/tags)

[Documentation & Samples](https://dv-analyzer.xbmc4lyfe.com/) · [Features](#features) · [Bundled Tools](#bundled-tools) · [Quick Start](#quick-start) · [Samples & Docs](#samples--documentation) · [Nightly Changelog](#nightly-changelog) · [CLI Reference](#cli-reference) · [Output Bundle](#output-bundle) · [Docker Tags](#docker-tags) · [Building Locally](#building-locally)

</div>

---

## Features

- **Multi-format media support** — Analyzes `.mkv`, `.m2ts`/`.ts`/`.mts`, `BDMV` folders, and Blu-ray `.iso` images automatically, resolving main playlists and extracting primary `.m2ts` stream clips from ISOs via `bdinfo-cli`.
- **Dolby Vision RPU & EL verification** — Extracts RPUs from single-track interleaved MKVs (`0:v:0`) or dual-track Blu-ray M2TS streams (`0:v:1`), summarizes FEL/MEL frame counts and `disable_residual_flag` breakdown, and optionally decodes the full 10-bit `yuv420p10le` enhancement layer (`--verify-residuals`) to count non-neutral vs. neutral (`512`) frames.
- **Sanitized evidence bundles** — Replaces container and host paths with `--sanitize-name` across both text and JSON reports, generating a shareable `summary.md` and `evidence.json`.
- **Reproducible build provenance** — Records exact tool versions and upstream Git commit SHAs in `/etc/dv-analyzer/manifest.json` and attaches that manifest to every analysis bundle.

## Bundled Tools

Built atop `debian:trixie-slim` for both `linux/amd64` and `linux/arm64`:

| Tool | Upstream Repository | Branch | Build Notes |
| --- | --- | --- | --- |
| **BDInfo (`bdinfo-cli`)** | [`UniqProject/BDInfo`](https://github.com/UniqProject/BDInfo) | `dev` | Self-contained `.NET 10` `BDInfoLib` + headless `bdinfo-cli` |
| **MediaInfo** | [`MediaArea/MediaInfo`](https://github.com/MediaArea/MediaInfo), [`MediaInfoLib`](https://github.com/MediaArea/MediaInfoLib), [`ZenLib`](https://github.com/MediaArea/ZenLib) | `master` | Statically linked CLI with `libcurl`, `libbrotli`, and `libmms` |
| **FFmpeg / ffprobe** | [`FFmpeg/FFmpeg`](https://github.com/FFmpeg/FFmpeg) | `master` | GPLv3 build with `libbluray` and `gnutls` |
| **dovi_tool** | [`quietvoid/dovi_tool`](https://github.com/quietvoid/dovi_tool) | `main` | Rust release binary (`--no-default-features --features internal-font`) |

## Quick Start

### Install the Host CLI (`dv_analyze`)

Install the zero-dependency wrapper CLI (`dv_analyze` + `dv-analyze` symlink) into `~/.local/bin` on macOS or Linux:

```sh
curl -fsSL https://dv-analyzer.xbmc4lyfe.com/install.sh | sh
```

Pass a release folder or media file directly — `dv_analyze` auto-discovers the main `.iso` / `BDMV` / `.mkv` (skipping sample files), manages Docker read-only mounts, and emits `evidence.json` to `stdout`:

```sh
# Emit evidence JSON to stdout from a folder or file
dv_analyze media_folder/
dv_analyze media_folder/ | jq '{input_name, fel_frames: .dovi_tool.fel_frames}'

# Decode full enhancement-layer residuals and/or persist all raw outputs to ./out
dv_analyze movie.mkv --verify-residuals
dv_analyze disc.iso --probe-mb 1024 -o ./out
dv_analyze disc.iso --temp-dir /fast/tmp

# Pull the newest nightly image or check embedded tool commits
dv_analyze update
dv_analyze manifest
```

### Direct `docker run`

Pull the rolling nightly multi-arch image from Docker Hub:

```sh
docker pull xbmc4lyfe/dv-analyzer:nightly
```

Inspect bundled versions or run the built-in self-test:

```sh
# Print bundled tool versions and upstream Git commits
docker run --rm xbmc4lyfe/dv-analyzer:nightly manifest

# Verify all bundled tools execute cleanly
docker run --rm xbmc4lyfe/dv-analyzer:nightly selftest
```

Analyze an MKV file with sanitized output paths and enhancement-layer residual verification:

```sh
docker run --rm \
  -v /path/to/media:/data:ro \
  -v "$PWD/out:/out" \
  xbmc4lyfe/dv-analyzer:nightly analyze /data/movie.mkv \
  --output-dir /out \
  --sanitize-name "Movie.2022.2160p.BluRay.REMUX.mkv" \
  --verify-residuals
```

Analyze a Blu-ray ISO or `BDMV` folder:

```sh
# Blu-ray ISO (resolves main playlist and extracts primary .m2ts via bdinfo-cli)
docker run --rm \
  -v /path/to/media:/data:ro \
  -v "$PWD/out:/out" \
  xbmc4lyfe/dv-analyzer:nightly analyze /data/disc.iso \
  --output-dir /out \
  --sanitize-name "Movie.2022.2160p.UHD.BluRay.iso" \
  --verify-residuals

# BDMV directory
docker run --rm \
  -v /path/to/BDMV_ROOT:/data:ro \
  -v "$PWD/out:/out" \
  xbmc4lyfe/dv-analyzer:nightly analyze /data \
  --output-dir /out \
  --sanitize-name "Movie.2022.2160p.UHD.BluRay.BDMV"
```

<details>
<summary>Run bundled tools directly by overriding <code>--entrypoint</code></summary>

```sh
docker run --rm --entrypoint bdinfo-cli -v /path/to/media:/data:ro xbmc4lyfe/dv-analyzer:nightly --version
docker run --rm --entrypoint mediainfo -v /path/to/media:/data:ro xbmc4lyfe/dv-analyzer:nightly /data/movie.mkv
docker run --rm --entrypoint ffprobe -v /path/to/media:/data:ro xbmc4lyfe/dv-analyzer:nightly /data/movie.mkv
docker run --rm --entrypoint dovi_tool xbmc4lyfe/dv-analyzer:nightly --version
```

</details>

## CLI Reference

The container entrypoint is `/usr/local/bin/dv-analyze`:

| Subcommand | Description |
| --- | --- |
| `manifest` | Print the embedded `/etc/dv-analyzer/manifest.json` tool versions and upstream Git commits. |
| `selftest` | Run version checks on `bdinfo-cli`, `mediainfo`, `ffprobe`, `ffmpeg`, and `dovi_tool` and print JSON status. |
| `analyze <input_path>` | Analyze an `.mkv`, `.m2ts`/`.ts`/`.mts`, `BDMV` folder, or `.iso` image and write an evidence bundle. |

### `analyze` Options

| Flag | Default | Description |
| --- | --- | --- |
| `-o`, `--output-dir` | `./dv-analyzer-out` | Directory to write raw tool outputs, `summary.md`, and `evidence.json`. |
| `--sanitize-name` | Input filename | Public display filename/label replacing container and host paths. |
| `--playlist` | Main feature | Specific BDInfo playlist(s) to scan, comma-separated (e.g. `00002.MPLS`). |
| `--all-playlists` | `false` | Scan all valid playlists in BDInfo instead of only the main feature. |
| `--quick-bdinfo` | `false` | Skip packet-level `.m2ts` bitrate scanning in BDInfo (metadata only). |
| `--verify-residuals` | `false` | Decode full 10-bit `yuv420p10le` enhancement layer to count non-neutral vs. neutral frames. |
| `--skip-dovi` | `false` | Skip HEVC extraction and `dovi_tool` analysis. |
| `--probe-mb` | `0` | When extracting the main `.m2ts` from an ISO for `ffprobe`/`mediainfo`, cap size in MiB (`0` = full clip). |
| `--temp-dir` | System temp | Scratch directory for temporary extracted bitstreams. |
| `--image-digest` | — | Optional `sha256:...` image manifest digest to embed into provenance. |
| `--stdout` | `false` | Also print the full `evidence.json` payload to stdout. |

Optional runtime environment variables `DV_ANALYZER_IMAGE`, `DV_ANALYZER_TAG`, and `DV_ANALYZER_DIGEST` override the corresponding provenance fields in `manifest.json` and `evidence.json`.

## Output Bundle

Running `dv-analyze analyze` writes a self-contained evidence directory:

```text
out/
├── summary.md        # Human-readable Markdown report with tool commits & DV summary
├── evidence.json     # Unified JSON bundle combining provenance and all tool outputs
├── manifest.json     # Image & upstream Git commit provenance (/etc/dv-analyzer/manifest.json)
├── bdinfo.txt        # Full BDInfo report (ISO / BDMV inputs only)
├── mediainfo.txt     # Sanitized MediaInfo text output
├── mediainfo.json    # Sanitized MediaInfo JSON output
├── ffprobe.txt       # Sanitized ffprobe stream/format/chapter report
├── ffprobe.json      # Sanitized ffprobe JSON output
└── dovi_tool.json    # RPU classification counts, SHA-256 hashes, & optional residual check
```

<details>
<summary>Example <code>manifest.json</code> provenance schema</summary>

```json
{
  "schema_version": 1,
  "image": "xbmc4lyfe/dv-analyzer",
  "image_tag": "2026-12-31-nightly",
  "built_at": "2026-12-31T06:00:00Z",
  "arch": "x86_64",
  "tools": {
    "bdinfo": {
      "version": "0.8.0.1",
      "repo": "UniqProject/BDInfo",
      "branch": "dev",
      "commit": "<sha>"
    },
    "mediainfo": { "version": "26.12", "repo": "MediaArea/MediaInfo", "branch": "master", "commit": "<sha>" },
    "mediainfolib": { "version": "26.12", "repo": "MediaArea/MediaInfoLib", "branch": "master", "commit": "<sha>" },
    "zenlib": { "version": "0.4.42", "repo": "MediaArea/ZenLib", "branch": "master", "commit": "<sha>" },
    "ffmpeg": { "version": "<version>", "repo": "FFmpeg/FFmpeg", "branch": "master", "commit": "<sha>" },
    "ffprobe": { "version": "<version>", "repo": "FFmpeg/FFmpeg", "branch": "master", "commit": "<sha>" },
    "dovi_tool": { "version": "<version>", "repo": "quietvoid/dovi_tool", "branch": "main", "commit": "<sha>" }
  }
}
```

</details>

## Docker Tags

Multi-arch images are published to [`xbmc4lyfe/dv-analyzer`](https://hub.docker.com/r/xbmc4lyfe/dv-analyzer) by [`.github/workflows/build-nightly.yml`](.github/workflows/build-nightly.yml) daily at `06:00 UTC`, on pushes to `main`, and on manual dispatch. Every pushed manifest runs `dv-analyze selftest` on both `linux/amd64` and `linux/arm64`.

| Tag | Description |
| --- | --- |
| `nightly` | Rolling latest multi-arch build tracking upstream `dev` / `master` / `main`. |
| `YYYY-MM-DD-nightly` | Dated nightly snapshot (e.g. `2026-12-31-nightly`) for pinned builds. |

> [!TIP]
> For reproducible evidence reports, reference a dated `YYYY-MM-DD-nightly` tag or immutable `@sha256:...` digest (optionally paired with `--image-digest`).

## Samples & Documentation

Browse live docs, raw verification outputs, and downloadable sample files at [**dv-analyzer.xbmc4lyfe.com**](https://dv-analyzer.xbmc4lyfe.com/):

- **Tiny Synthetic Non-Copyright Samples (`samples/`):** 3 `.mkv` + 3 `.iso` files (`< 13 MiB` total, no Git LFS) generated by `scripts/generate_samples.py`, demonstrating **Dolby Vision Profile 7 FEL**, **Profile 7 MEL**, **Profile 5**, **TrueHD Atmos**, **TrueHD 7.1**, **DTS:X**, **DTS-HD MA**, **DD+ / Atmos**, **DD+**, multi-language **PGS (`.sup`)**, and multi-language **SRT (`.srt`)**.
- **Raw Tool Reports (`site/data/samples/`):** Pre-generated sanitized `BDInfo`, `MediaInfo`, `ffprobe`, and `dovi_tool` outputs rendered alongside downloadable samples.

## Nightly Changelog

Each nightly build resolves upstream commits across all six upstream repositories and `Appz4Fun/DV-Analyzer`, summarizes the diff using Anthropic `claude-opus-5-6` (`effort: medium`), updates `site/data/changelog.json`, and publishes the updated history at [dv-analyzer.xbmc4lyfe.com/changelog.html](https://dv-analyzer.xbmc4lyfe.com/changelog.html).

## Building Locally

Build for your host architecture:

```sh
docker build -t dv-analyzer:local .
```

Pin specific upstream branches or commit SHAs via `--build-arg` (defaults track `BDINFO_REF=dev`, `ZENLIB_REF=master`, `MEDIAINFOLIB_REF=master`, `MEDIAINFO_REF=master`, `FFMPEG_REF=master`, `DOVI_TOOL_REF=main`):

```sh
docker build -t dv-analyzer:pinned \
  --build-arg BDINFO_COMMIT=<sha> \
  --build-arg DOVI_TOOL_COMMIT=<sha> \
  --build-arg FFMPEG_COMMIT=<sha> \
  --build-arg MEDIAINFO_COMMIT=<sha> \
  --build-arg MEDIAINFOLIB_COMMIT=<sha> \
  --build-arg ZENLIB_COMMIT=<sha> \
  .
```

### Reading the Profile 7 classification

Use `--verify-residuals` on a complete stream. See `dovi_tool.classification` in
`evidence.json` or the Markdown summary. Think of a clear sheet over a picture.

* **FEL – Active** adds marks on at least 1% of frames.
* **FEL – Sparse** adds marks on some frames, fewer than 1%.
* **FEL – Flat** signals FEL but the sheet is blank throughout.
* **MEL** carries instructions without FEL picture corrections.
* **Mixed** has both FEL and MEL signals within the stream.
* **Unverified** means the scan cannot establish a class.

The 1% boundary is a catalog convention. A mark means any decoded 10-bit
enhancement sample differs from 512. This does not measure visible improvement.
Base packet and RPU counts must agree. FEL activity also requires a matching
full enhancement decode. Capped ISO and multi-clip probes remain Unverified.
A result covers only the analyzed stream, never other editions or episodes.
