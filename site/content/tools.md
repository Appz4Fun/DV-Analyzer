+++
title = "Bundled upstream tools"
nav_title = "Bundled tools"
description = "Exact upstream versions, source branches, and git commits compiled from scratch inside xbmc4lyfe/dv-analyzer."
eyebrow = "Overview · Toolchain"
lede = "Every binary inside xbmc4lyfe/dv-analyzer is built from upstream git source on Debian Trixie for both linux/amd64 and linux/arm64, with full provenance recorded in /etc/dv-analyzer/manifest.json."
+++

## Latest nightly manifest (`{{latest_image_tag}}`)

{{latest_tools_table}}

## Multi-stage Docker build architecture

1. **Stage 1 (`build-bdinfo` — `.NET 10` SDK):** Clones `UniqProject/BDInfo@dev` and compiles the self-contained headless wrapper (`bdinfo-cli/Program.cs`), adding JSON summary output, `--sanitize-name` path redaction, and raw `.m2ts` stream dumping from unmounted `.iso` images.
2. **Stage 2 (`build-dovi` — `rust:1-trixie`):** Clones `quietvoid/dovi_tool@main` and builds statically linked `dovi_tool` (`--no-default-features --features internal-font`) for `x86_64-unknown-linux-gnu` and `aarch64-unknown-linux-gnu`.
3. **Stage 3 (`build-mediainfo` — `debian:trixie-slim`):** Clones `MediaArea/ZenLib@master`, `MediaArea/MediaInfoLib@master`, and `MediaArea/MediaInfo@master`, configures static Unicode builds, and installs the `mediainfo` CLI.
4. **Stage 4 (`build-ffmpeg` — `debian:trixie-slim`):** Clones `FFmpeg/FFmpeg@master` with `--enable-gpl --enable-version3 --enable-gnutls --enable-libbluray` and installs `ffmpeg` and `ffprobe`.
5. **Final image:** Minimal Debian Trixie runtime executing `dv-analyze selftest` during image creation so broken toolchains never ship.
