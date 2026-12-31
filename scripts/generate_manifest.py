#!/usr/bin/env python3
"""Generate /etc/dv-analyzer/manifest.json inside the image during build."""

from __future__ import annotations

import json
import os
import platform
import subprocess
from datetime import datetime, timezone
from pathlib import Path


def _capture(cmd: list[str]) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return (proc.stdout or proc.stderr).strip()


def _parse_version_line(output: str) -> str:
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return lines[0] if lines else ""


def _parse_ffmpeg_version(first_line: str) -> str:
    parts = first_line.split()
    if len(parts) >= 3 and parts[0].lower() in {"ffmpeg", "ffprobe"} and parts[1].lower() == "version":
        return parts[2]
    return first_line


def main() -> None:
    mediainfo_out = _capture(["mediainfo", "--Version"])
    mediainfo_lines = [line.strip() for line in mediainfo_out.splitlines() if line.strip()]
    mediainfo_ver = mediainfo_lines[0] if mediainfo_lines else ""
    mediainfolib_ver = ""
    for line in mediainfo_lines:
        if "MediaInfoLib" in line:
            mediainfolib_ver = line.split("v")[-1].strip() if "v" in line else line

    ffprobe_line = _parse_version_line(_capture(["ffprobe", "-version"]))
    ffmpeg_line = _parse_version_line(_capture(["ffmpeg", "-version"]))
    dovi_line = _parse_version_line(_capture(["dovi_tool", "--version"]))
    bdinfo_out = _capture(["bdinfo-cli", "--version"])

    manifest = {
        "schema_version": 1,
        "image": os.environ.get("IMAGE_NAME", "xbmc4lyfe/dv-analyzer"),
        "image_tag": os.environ.get("IMAGE_TAG", "nightly"),
        "built_at": os.environ.get(
            "BUILD_DATE",
            datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        ),
        "arch": platform.machine(),
        "tools": {
            "bdinfo": {
                "version": bdinfo_out.replace("BDInfo ", "").strip(),
                "version_raw": bdinfo_out,
                "repo": "UniqProject/BDInfo",
                "branch": os.environ.get("BDINFO_REF", "dev"),
                "commit": os.environ.get("BDINFO_COMMIT", "unknown"),
            },
            "mediainfo": {
                "version": mediainfolib_ver or mediainfo_ver,
                "version_raw": mediainfo_out,
                "repo": "MediaArea/MediaInfo",
                "branch": os.environ.get("MEDIAINFO_REF", "master"),
                "commit": os.environ.get("MEDIAINFO_COMMIT", "unknown"),
            },
            "mediainfolib": {
                "version": mediainfolib_ver or mediainfo_ver,
                "repo": "MediaArea/MediaInfoLib",
                "branch": os.environ.get("MEDIAINFOLIB_REF", "master"),
                "commit": os.environ.get("MEDIAINFOLIB_COMMIT", "unknown"),
            },
            "zenlib": {
                "version": os.environ.get("ZENLIB_VERSION", ""),
                "repo": "MediaArea/ZenLib",
                "branch": os.environ.get("ZENLIB_REF", "master"),
                "commit": os.environ.get("ZENLIB_COMMIT", "unknown"),
            },
            "ffmpeg": {
                "version": _parse_ffmpeg_version(ffmpeg_line),
                "version_raw": ffmpeg_line,
                "repo": "FFmpeg/FFmpeg",
                "branch": os.environ.get("FFMPEG_REF", "master"),
                "commit": os.environ.get("FFMPEG_COMMIT", "unknown"),
            },
            "ffprobe": {
                "version": _parse_ffmpeg_version(ffprobe_line),
                "version_raw": ffprobe_line,
                "repo": "FFmpeg/FFmpeg",
                "branch": os.environ.get("FFMPEG_REF", "master"),
                "commit": os.environ.get("FFMPEG_COMMIT", "unknown"),
            },
            "dovi_tool": {
                "version": dovi_line,
                "version_raw": dovi_line,
                "repo": "quietvoid/dovi_tool",
                "branch": os.environ.get("DOVI_TOOL_REF", "main"),
                "commit": os.environ.get("DOVI_TOOL_COMMIT", "unknown"),
            },
        },
    }

    out = Path("/etc/dv-analyzer/manifest.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
