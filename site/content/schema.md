+++
title = "Evidence JSON schema"
nav_title = "Schema"
description = "Structure of evidence.json, manifest.json, and changelog.json produced by DV-Analyzer."
eyebrow = "Reference · Schemas"
lede = "Every DV-Analyzer scan emits a self-contained JSON bundle with sanitized tool outputs, structured parser JSON, Dolby Vision residual counts, and exact upstream git commit provenance."
+++

## Top-level `evidence.json` layout

```json
{
  "schema_version": 1,
  "input_name": "movie.mkv",
  "input_kind": "mkv",
  "analyzed_at": "2026-12-31T06:00:00Z",
  "provenance": {
    "schema_version": 1,
    "image": "xbmc4lyfe/dv-analyzer",
    "image_tag": "2026-12-31-nightly",
    "image_digest": "sha256:...",
    "built_at": "2026-12-31T06:00:00Z",
    "arch": "x86_64",
    "tools": {
      "bdinfo": { "version": "0.8.0.1", "repo": "UniqProject/BDInfo", "branch": "dev", "commit": "..." },
      "mediainfo": { "version": "26.12", "repo": "MediaArea/MediaInfo", "branch": "master", "commit": "..." },
      "mediainfolib": { "version": "26.12", "repo": "MediaArea/MediaInfoLib", "branch": "master", "commit": "..." },
      "zenlib": { "version": "0.4.42", "repo": "MediaArea/ZenLib", "branch": "master", "commit": "..." },
      "ffmpeg": { "version": "N-...", "repo": "FFmpeg/FFmpeg", "branch": "master", "commit": "..." },
      "ffprobe": { "version": "N-...", "repo": "FFmpeg/FFmpeg", "branch": "master", "commit": "..." },
      "dovi_tool": { "version": "dovi_tool ...", "repo": "quietvoid/dovi_tool", "branch": "main", "commit": "..." }
    }
  },
  "bdinfo": { "returncode": 0, "raw": "...", "summary": {} },
  "mediainfo": { "returncode": 0, "raw": "...", "json": {} },
  "ffprobe": { "returncode": 0, "raw": "...", "json": {} },
  "dovi_tool": {
    "status": "ok",
    "source_stream": "0:v:0",
    "hevc_sha256": "...",
    "rpu_sha256": "...",
    "rpu_summary_raw": "...",
    "total_rpus": 24,
    "fel_frames": 24,
    "mel_frames": 0,
    "residuals_enabled_frames": 24,
    "residual_check": {
      "decoded_frames": 24,
      "non_neutral_frames": 24,
      "neutral_frames": 0,
      "neutral_sample_value": 512,
      "pixel_format": "yuv420p10le",
      "width": 1920,
      "height": 1080
    }
  }
}
```

## Field guarantees

- **`provenance.tools`:** Always records all 7 components (`bdinfo`, `mediainfo`, `mediainfolib`, `zenlib`, `ffmpeg`, `ffprobe`, `dovi_tool`) with repository slug, branch, version, and full 40-character upstream commit SHA.
- **`bdinfo`:** Populated for `.iso` and `BDMV` inputs (`null` for `.mkv` or `.m2ts`). `bdinfo.summary` includes the resolved main-feature playlist, clips, video streams, audio tracks (including Atmos/DTS:X metadata), and subtitles.
- **`dovi_tool.residual_check`:** Present when `--verify-residuals` runs against dual-layer Profile 7 inputs. Decodes every 10-bit `yuv420p10le` EL frame (`neutral_sample_value: 512`) so true non-neutral FEL releases are distinguished cleanly from constant-neutral MEL streams.
- **Public consumption in [FEL Dolby Vision Movies](https://fel-dolby-vision-movies.xbmc4lyfe.com/):** Evidence bundles from `DV-Analyzer` attach directly to catalog releases, surfacing raw `BDInfo`, `MediaInfo`, `ffprobe`, `dovi_tool`, and upstream commit links across every view.
