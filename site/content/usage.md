+++
title = "Quick start and CLI"
nav_title = "Quick start & CLI"
description = "Run xbmc4lyfe/dv-analyzer on MKV, M2TS, BDMV, and UHD Blu-ray ISO inputs across amd64 and arm64 hosts."
eyebrow = "Overview · Usage"
lede = "Pull once on either x86_64 Linux servers or Apple Silicon macOS and emit sanitized JSON plus raw BDInfo, MediaInfo, ffprobe, and dovi_tool reports."
+++

## Host CLI (`dv_analyze`)

Install the zero-dependency wrapper CLI (`dv_analyze` + `dv-analyze`) into `~/.local/bin` on macOS or Linux (`python3` and `docker` required):

```bash
curl -fsSL https://dv-analyzer.xbmc4lyfe.com/install.sh | sh
```

Pass any release folder or media file directly — `dv_analyze` handles bind mounts automatically, selects the main `.iso` / `BDMV` / `.mkv` inside release folders (ignoring small `sample` clips), and writes pure `evidence.json` to `stdout`:

```bash
# Auto-discover main feature in a folder and emit evidence.json to stdout
dv_analyze media_folder/

# Pipe directly to jq without container log noise on stdout
dv_analyze media_folder/ | jq '{input_name, fel_frames: .dovi_tool.fel_frames}'

# Decode full 10-bit enhancement-layer residuals on an MKV or ISO
dv_analyze movie.mkv --verify-residuals

# Persist evidence.json + raw tool reports to a directory
dv_analyze disc.iso --probe-mb 1024 -o ./out

# Keep temporary ISO/HEVC extracts on a dedicated scratch disk; pull latest nightly
dv_analyze disc.iso --temp-dir /fast/tmp
dv_analyze update
```

You can override defaults with `--image`, `--pull`, `--platform`, `--dry-run`, or `DV_ANALYZER_TMPDIR`, and inspect image metadata via `dv_analyze manifest`, `dv_analyze selftest`, or `dv_analyze version`.

## Pull and verify the container

DV-Analyzer publishes dual-architecture (`linux/amd64` and `linux/arm64`) OCI manifests under `xbmc4lyfe/dv-analyzer`:

```bash
docker pull xbmc4lyfe/dv-analyzer:nightly
docker run --rm xbmc4lyfe/dv-analyzer:nightly manifest
docker run --rm xbmc4lyfe/dv-analyzer:nightly selftest
```

Prefer pinning an explicit date tag (`{{latest_image_tag}}`) and optional `@sha256:...` digest for reproducible evidence logs, letting Renovate or scheduled refreshes advance it cleanly.

## Analyze a Matroska file (`.mkv`)

For single-track dual-layer Dolby Vision MKVs (or Profile 5 / 8 MKVs), enable `--verify-residuals` to demux the enhancement layer and confirm non-neutral 10-bit residual frames (`!= 512`) vs neutral MEL frames:

```bash
docker run --rm \
  -v "/path/to/media:/in:ro" \
  -v "/path/to/out:/out" \
  xbmc4lyfe/dv-analyzer:{{latest_image_tag}} \
  analyze "/in/release.mkv" \
  -o /out \
  --verify-residuals \
  --sanitize-name "Movie.Title.2024.2160p.BluRay.REMUX.HEVC.DV.TrueHD.Atmos.7.1.mkv"
```

## Analyze a UHD Blu-ray ISO or BDMV folder

On `.iso` or extracted `BDMV` inputs, `dv-analyze` runs `bdinfo-cli` first to identify the main-feature `.MPLS` playlist and primary `.M2TS` stream, dumps the `.m2ts` cleanly via built-in ISO9660/UDF reading (no `mount -o loop` or privileged container required), then runs `ffprobe`, `mediainfo`, and dual-track `dovi_tool`:

```bash
docker run --rm \
  -v "/path/to/isos:/in:ro" \
  -v "/path/to/out:/out" \
  xbmc4lyfe/dv-analyzer:{{latest_image_tag}} \
  analyze "/in/DISC_LABEL.iso" \
  -o /out \
  --verify-residuals \
  --sanitize-name "DISC_LABEL.iso"
```

> [!TIP] Partial ISO extraction for fast spot-checks
> Pass `--probe-mb 1024` on huge 80 GiB Blu-ray ISOs when you only need header discovery and opening-shot FEL checks, or omit `--probe-mb` (default `0`) to verify every single frame of the full feature.

## CLI options

| Flag | Default | Purpose |
| --- | --- | --- |
| `-o`, `--output-dir` | `./dv-analyzer-out` | Destination folder for `evidence.json` and raw tool files. |
| `--sanitize-name` | input basename | Replaces internal mount and temp paths in all text and JSON reports. |
| `--playlist` | auto main feature | Explicit Blu-ray playlist such as `00002.MPLS`. |
| `--all-playlists` | off | Scan all playlists in `bdinfo-cli` instead of main-feature only. |
| `--quick-bdinfo` | off | Skip full `.m2ts` bitrate pass in `bdinfo-cli`. |
| `--verify-residuals` | off | Decode full 10-bit `yuv420p10le` EL to count non-neutral vs neutral (`512`) frames. |
| `--skip-dovi` | off | Skip HEVC extraction and `dovi_tool` checks. |
| `--probe-mb` | `0` (full clip) | Cap extracted `.m2ts` bytes from an ISO in MiB. |
| `--image-digest` | env / unset | Embed exact `sha256:...` OCI digest in `provenance.image_digest`. |
| `--stdout` | off | Also print full `evidence.json` to stdout. |
