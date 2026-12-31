+++
title = "Architecture and provenance"
nav_title = "About"
description = "Design goals, multi-arch CI pipeline, and Appz4Fun ecosystem integration for DV-Analyzer."
eyebrow = "Reference · Project"
lede = "How DV-Analyzer builds native amd64 and arm64 containers on GitHub Actions, tracks upstream commits nightly, and feeds reproducible bitstream proof into the FEL Dolby Vision catalog."
+++

## Ecosystem integration

`DV-Analyzer` belongs to the [Appz4Fun](https://github.com/Appz4Fun) suite and powers hardware/bitstream verification for [**FEL Dolby Vision Movies**](https://fel-dolby-vision-movies.xbmc4lyfe.com/). Every analyzed release captures:

1. **Multi-tool agreement:** Raw outputs from `BDInfo`, `MediaInfo`, `ffprobe`, and `dovi_tool` side-by-side container/stream formats so edge cases (Profile 7 FEL residuals vs neutral MEL, Dolby Digital Plus with JOC vs bare E-AC-3, TrueHD Atmos vs TrueHD 7.1, DTS:X vs DTS-HD MA) cannot be misclassified.
2. **Exact reproducibility:** Every image embeds `/etc/dv-analyzer/manifest.json` during container build and runs `dv-analyze selftest` before push.
3. **Nightly automation:** `.github/workflows/build-nightly.yml` builds and pushes dual-arch images (`linux/amd64`, `linux/arm64`) at `06:00 UTC` every day, compares every upstream repository (`UniqProject/BDInfo@dev`, `MediaArea/ZenLib@master`, `MediaArea/MediaInfoLib@master`, `MediaArea/MediaInfo@master`, `FFmpeg/FFmpeg@master`, `quietvoid/dovi_tool@main`) and `Appz4Fun/DV-Analyzer` since the previous nightly build, summarizes commits via Anthropic `claude-opus-5-6` (`effort: medium`), updates `site/data/changelog.json`, and publishes this documentation site.

## Upstream licenses

`DV-Analyzer`'s build and wrapper scripts carry standard open-source licensing while preserving the respective licenses of every compiled upstream project inside the runtime container (`UniqProject/BDInfo` LGPL-2.1, `MediaInfo` / `MediaInfoLib` BSD-2-Clause, `FFmpeg` GPLv3, `dovi_tool` MIT).
