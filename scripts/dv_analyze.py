#!/usr/bin/env python3
"""Headless analyzer wrapper running BDInfo, MediaInfo, FFprobe, and dovi_tool."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MANIFEST_PATH = Path("/etc/dv-analyzer/manifest.json")


def load_manifest() -> dict[str, Any]:
    if MANIFEST_PATH.exists():
        data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    else:
        data = {
            "schema_version": 1,
            "image": os.environ.get("DV_ANALYZER_IMAGE", "xbmc4lyfe/dv-analyzer"),
            "image_tag": os.environ.get("DV_ANALYZER_TAG", "unknown"),
            "built_at": "",
            "arch": platform.machine(),
            "tools": {},
        }
    if os.environ.get("DV_ANALYZER_IMAGE"):
        data["image"] = os.environ["DV_ANALYZER_IMAGE"]
    if os.environ.get("DV_ANALYZER_TAG"):
        data["image_tag"] = os.environ["DV_ANALYZER_TAG"]
    if os.environ.get("DV_ANALYZER_DIGEST"):
        data["image_digest"] = os.environ["DV_ANALYZER_DIGEST"]
    return data


def _run(
    cmd: list[str], *, check: bool = True, stdin_data: bytes | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        input=stdin_data,
        capture_output=True,
        text=True,
        check=check,
    )


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(4 * 1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _sanitize_text(text: str, replacements: list[tuple[str, str]]) -> str:
    out = text
    for old, new in sorted(replacements, key=lambda pair: len(pair[0]), reverse=True):
        if old and old != "/" and len(old) > 1:
            out = out.replace(old, new)
    # Collapse accidental double slashes in sanitized paths.
    out = re.sub(r"(?<!:)//+", "/", out)
    return out


def _sanitize_json(obj: Any, replacements: list[tuple[str, str]]) -> Any:
    if isinstance(obj, str):
        return _sanitize_text(obj, replacements)
    if isinstance(obj, list):
        return [_sanitize_json(v, replacements) for v in obj]
    if isinstance(obj, dict):
        return {k: _sanitize_json(v, replacements) for k, v in obj.items()}
    return obj


def _detect_input_kind(path: Path) -> str:
    if path.is_dir():
        if (path / "BDMV").is_dir() or (path / "PLAYLIST").is_dir():
            return "bdmv"
        raise ValueError(f"Directory does not look like a BDMV folder: {path.name}")
    suffix = path.suffix.lower()
    if suffix == ".iso":
        return "iso"
    if suffix == ".mkv":
        return "mkv"
    if suffix in {".m2ts", ".ts", ".mts"}:
        return "m2ts"
    raise ValueError(f"Unsupported input type: {path.name}")


def _resolve_bdmv_clip(bdmv_root: Path, clip_name: str) -> Path | None:
    stream_dir = (
        bdmv_root / "BDMV" / "STREAM"
        if (bdmv_root / "BDMV" / "STREAM").is_dir()
        else bdmv_root / "STREAM"
    )
    if not stream_dir.is_dir():
        return None
    direct = stream_dir / clip_name
    if direct.is_file():
        return direct
    target_lower = clip_name.lower()
    for entry in stream_dir.iterdir():
        if entry.is_file() and entry.name.lower() == target_lower:
            return entry
    return None


def _run_ffprobe(
    target: Path, replacements: list[tuple[str, str]]
) -> dict[str, Any]:
    txt_proc = _run(
        [
            "ffprobe",
            "-hide_banner",
            "-show_format",
            "-show_streams",
            "-show_chapters",
            str(target),
        ],
        check=False,
    )
    json_proc = _run(
        [
            "ffprobe",
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            "-show_chapters",
            str(target),
        ],
        check=False,
    )
    raw_txt = _sanitize_text(txt_proc.stdout or txt_proc.stderr, replacements)
    parsed: dict[str, Any] | None = None
    if json_proc.returncode == 0 and json_proc.stdout.strip():
        try:
            parsed = _sanitize_json(json.loads(json_proc.stdout), replacements)
        except json.JSONDecodeError:
            parsed = None
    return {
        "returncode": txt_proc.returncode,
        "raw": raw_txt,
        "json": parsed,
    }


def _run_mediainfo(
    target: Path, replacements: list[tuple[str, str]]
) -> dict[str, Any]:
    txt_proc = _run(["mediainfo", str(target)], check=False)
    json_proc = _run(["mediainfo", "--Output=JSON", str(target)], check=False)
    raw_txt = _sanitize_text(txt_proc.stdout or txt_proc.stderr, replacements)
    parsed: dict[str, Any] | None = None
    if json_proc.returncode == 0 and json_proc.stdout.strip():
        try:
            parsed = _sanitize_json(json.loads(json_proc.stdout), replacements)
        except json.JSONDecodeError:
            parsed = None
    return {
        "returncode": txt_proc.returncode,
        "raw": raw_txt,
        "json": parsed,
    }


def classify(dovi: dict[str, Any]) -> str:
    """Classify one complete Profile 7 stream. Activity is not a quality score."""
    unknown = "Unverified"
    total = dovi.get("total_rpus")
    if (dovi.get("status") != "ok" or not dovi.get("complete_stream")
            or type(total) is not int or total <= 0 or total != dovi.get("base_frames")):
        return unknown
    counts = {"FEL": 0, "MEL": 0}
    for key, n in dovi.get("rpu_classification_counts", {}).items():
        match = re.fullmatch(r"profile=7\|el_type=(FEL|MEL)\|disable_residual_flag=(True|False)", key)
        if not match or type(n) is not int or n < 0:
            return unknown
        counts[match[1]] += n
    if (sum(counts.values()) != total or counts["FEL"] != dovi.get("fel_frames")
            or counts["MEL"] != dovi.get("mel_frames")):
        return unknown
    rc = dovi.get("residual_check") or {}
    active = rc.get("non_neutral_frames")
    if rc and (rc.get("ffmpeg_errors") != "" or rc.get("decoded_frames") != total
               or rc.get("neutral_sample_value") != 512 or rc.get("pixel_format") != "yuv420p10le"
               or type(active) is not int or not 0 <= active <= total
               or rc.get("neutral_frames") != total - active):
        return unknown
    if counts["MEL"]:
        return "Mixed" if counts["FEL"] else "MEL"
    if not rc:
        return unknown
    if active == 0:
        return "FEL – Flat"
    return "FEL – Sparse" if active * 100 < total else "FEL – Active"


def _count_el_residuals(el_hevc: Path, width: int, height: int) -> dict[str, Any]:
    frame_bytes = width * height * 3  # yuv420p10le: Y(2) + U(0.5) + V(0.5) = 3 bytes/px
    neutral_frame = b"\x00\x02" * (frame_bytes // 2)
    proc = subprocess.Popen(
        [
            "ffmpeg",
            "-v",
            "error",
            "-xerror",
            "-i",
            str(el_hevc),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "yuv420p10le",
            "-",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdout is not None
    total_frames = 0
    non_neutral = 0
    neutral = 0
    while True:
        chunk = proc.stdout.read(frame_bytes)
        if not chunk:
            break
        if len(chunk) < frame_bytes:
            raise RuntimeError(
                f"Truncated EL frame while decoding residuals: {len(chunk)} < {frame_bytes}"
            )
        total_frames += 1
        if chunk == neutral_frame:
            neutral += 1
        else:
            non_neutral += 1
    stderr_text = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"FFmpeg EL decode failed (exit {rc}): {stderr_text.strip()}")
    return {
        "decoded_frames": total_frames,
        "non_neutral_frames": non_neutral,
        "neutral_frames": neutral,
        "neutral_sample_value": 512,
        "pixel_format": "yuv420p10le",
        "width": width,
        "height": height,
        "ffmpeg_errors": stderr_text.strip(),
    }


def _run_dovi_tool(
    target: Path,
    work_dir: Path,
    *,
    verify_residuals: bool,
    ffprobe_json: dict[str, Any] | None,
    replacements: list[tuple[str, str]],
) -> dict[str, Any]:
    video_streams = [
        s for s in (ffprobe_json or {}).get("streams", []) if s.get("codec_type") == "video"
    ]
    if not video_streams:
        return {"status": "skipped", "reason": "No video stream reported by ffprobe."}

    # Single-track MKVs interleave BL+EL on 0:v:0; dual-track M2TS splits BL (0:v:0) and EL (0:v:1).
    hevc_path = work_dir / "video.hevc"
    rpu_path = work_dir / "RPU.bin"
    all_json_path = work_dir / "rpu_all.json"

    def _extract_stream(map_spec: str, dest: Path) -> subprocess.CompletedProcess[str]:
        return _run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-xerror",
                "-y",
                "-i",
                str(target),
                "-map",
                map_spec,
                "-c:v",
                "copy",
                "-bsf:v",
                "hevc_mp4toannexb",
                "-f",
                "hevc",
                str(dest),
            ],
            check=False,
        )

    ff_proc = _extract_stream("0:v:0", hevc_path)
    if ff_proc.returncode != 0:
        return {
            "status": "error",
            "reason": f"ffmpeg HEVC extraction failed: {_sanitize_text(ff_proc.stderr, replacements)}",
        }

    # Count access units independently so a short RPU export cannot pass.
    base = _run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets",
                 "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", str(hevc_path)],
                check=False)
    base_frames = (int(base.stdout) if not base.returncode and not base.stderr
                   and base.stdout.strip().isdigit() else None)
    hevc_sha256 = _sha256_file(hevc_path)
    rpu_proc = _run(
        ["dovi_tool", "extract-rpu", str(hevc_path), "-o", str(rpu_path)],
        check=False,
    )

    el_stream_path: Path | None = None
    if (rpu_proc.returncode != 0 or not rpu_path.exists() or rpu_path.stat().st_size == 0) and len(video_streams) >= 2:
        # Try secondary enhancement-layer video stream (e.g. Blu-ray M2TS PID 0x1015).
        el_candidate = work_dir / "el_stream.hevc"
        el_ff = _extract_stream("0:v:1", el_candidate)
        if el_ff.returncode == 0 and el_candidate.exists() and el_candidate.stat().st_size > 0:
            rpu_proc = _run(
                ["dovi_tool", "extract-rpu", str(el_candidate), "-o", str(rpu_path)],
                check=False,
            )
            if rpu_proc.returncode == 0 and rpu_path.exists() and rpu_path.stat().st_size > 0:
                el_stream_path = el_candidate
            else:
                el_candidate.unlink(missing_ok=True)

    if rpu_proc.returncode != 0 or not rpu_path.exists() or rpu_path.stat().st_size == 0:
        hevc_path.unlink(missing_ok=True)
        return {
            "status": "no_rpu",
            "hevc_sha256": hevc_sha256,
            "raw": _sanitize_text(rpu_proc.stderr or rpu_proc.stdout, replacements),
        }

    rpu_sha256 = _sha256_file(rpu_path)
    info_proc = _run(["dovi_tool", "info", "-i", str(rpu_path), "-s"], check=False)
    export_proc = _run(
        ["dovi_tool", "export", "-i", str(rpu_path), "--data", f"all={all_json_path}"],
        check=False,
    )

    counts: dict[str, int] = {}
    total_rpus = 0
    fel_count = 0
    mel_count = 0
    residuals_enabled = 0
    if export_proc.returncode == 0 and all_json_path.exists():
        records = json.loads(all_json_path.read_text(encoding="utf-8"))
        total_rpus = len(records)
        for rec in records:
            prof = rec.get("dovi_profile")
            el_type = rec.get("el_type")
            disable_res = (rec.get("header") or {}).get("disable_residual_flag")
            key = f"profile={prof}|el_type={el_type}|disable_residual_flag={disable_res}"
            counts[key] = counts.get(key, 0) + 1
            if el_type == "FEL":
                fel_count += 1
            elif el_type == "MEL":
                mel_count += 1
            if disable_res is False:
                residuals_enabled += 1

    result: dict[str, Any] = {
        "status": "ok",
        "source_stream": "0:v:1" if el_stream_path else "0:v:0",
        "hevc_sha256": hevc_sha256,
        "rpu_sha256": rpu_sha256,
        "rpu_summary_raw": _sanitize_text(info_proc.stdout or info_proc.stderr, replacements),
        "total_rpus": total_rpus,
        "base_frames": base_frames,
        "fel_frames": fel_count,
        "mel_frames": mel_count,
        "residuals_enabled_frames": residuals_enabled,
        "rpu_classification_counts": counts,
    }

    if verify_residuals:
        if el_stream_path is not None:
            el_path = el_stream_path
            demux_ok = True
            demux_err = ""
        else:
            el_path = work_dir / "el.hevc"
            demux_proc = _run(
                ["dovi_tool", "demux", "--el-only", "-e", str(el_path), str(hevc_path)],
                check=False,
            )
            demux_ok = demux_proc.returncode == 0 and el_path.exists() and el_path.stat().st_size > 0
            demux_err = _sanitize_text(demux_proc.stderr or demux_proc.stdout, replacements)

        if demux_ok:
            result["el_bytes"] = el_path.stat().st_size
            result["el_sha256"] = _sha256_file(el_path)
            el_probe = _run(
                [
                    "ffprobe",
                    "-v",
                    "quiet",
                    "-print_format",
                    "json",
                    "-show_streams",
                    str(el_path),
                ],
                check=False,
            )
            el_w, el_h = 1920, 1080
            if el_probe.returncode == 0 and el_probe.stdout.strip():
                el_streams = json.loads(el_probe.stdout).get("streams", [])
                if el_streams:
                    el_w = int(el_streams[0].get("width") or 1920)
                    el_h = int(el_streams[0].get("height") or 1080)
            try:
                result["residual_check"] = _count_el_residuals(el_path, el_w, el_h)
            except RuntimeError as exc:
                result["residual_check"] = {"status": "error", "reason": _sanitize_text(str(exc), replacements)}
        else:
            result["residual_check"] = {
                "status": "unavailable",
                "reason": demux_err,
            }
        el_path.unlink(missing_ok=True)
    elif el_stream_path is not None:
        el_stream_path.unlink(missing_ok=True)

    hevc_path.unlink(missing_ok=True)
    rpu_path.unlink(missing_ok=True)
    all_json_path.unlink(missing_ok=True)
    return result


def cmd_manifest(_: argparse.Namespace) -> int:
    print(json.dumps(load_manifest(), indent=2))
    return 0


def cmd_selftest(_: argparse.Namespace) -> int:
    checks = {
        "bdinfo-cli": ["bdinfo-cli", "--version"],
        "mediainfo": ["mediainfo", "--Version"],
        "ffprobe": ["ffprobe", "-version"],
        "ffmpeg": ["ffmpeg", "-version"],
        "dovi_tool": ["dovi_tool", "--version"],
    }
    results: dict[str, Any] = {
        "arch": platform.machine(),
        "manifest": load_manifest(),
        "checks": {},
    }
    failed = False
    for name, cmd in checks.items():
        proc = _run(cmd, check=False)
        out = (proc.stdout or proc.stderr).strip()
        ok = proc.returncode == 0 and bool(out)
        results["checks"][name] = {
            "ok": ok,
            "returncode": proc.returncode,
            "output": " ".join(line.strip() for line in out.splitlines()[:2] if line.strip()) if out else "",
        }
        if not ok:
            failed = True
    print(json.dumps(results, indent=2))
    return 1 if failed else 0


def _build_summary_markdown(bundle: dict[str, Any]) -> str:
    prov = bundle["provenance"]
    tools = prov.get("tools", {})
    lines = [
        f"# DV-Analyzer Report: `{bundle['input_name']}`",
        "",
        f"- **Input type:** `{bundle['input_kind']}`",
        f"- **Analyzed at:** `{bundle['analyzed_at']}`",
        f"- **Image:** `{prov.get('image')}:{prov.get('image_tag')}`"
        + (f" (`{prov.get('image_digest')}`)" if prov.get("image_digest") else ""),
        f"- **Arch:** `{prov.get('arch')}`",
        "",
        "## Tool Versions & Upstream Commits",
        "",
        "| Tool | Version | Branch | Commit |",
        "| --- | --- | --- | --- |",
    ]
    for tool_name in (
        "bdinfo",
        "mediainfo",
        "mediainfolib",
        "zenlib",
        "ffmpeg",
        "ffprobe",
        "dovi_tool",
    ):
        meta = tools.get(tool_name) or {}
        lines.append(
            f"| `{tool_name}` | `{meta.get('version', '')}` | `{meta.get('branch', '')}` | `{meta.get('commit', '')}` |"
        )
    if bundle.get("dovi_tool"):
        dovi = bundle["dovi_tool"]
        lines.extend(["", "## Dolby Vision Summary", ""])
        lines.append(f"- Status: `{dovi.get('status')}`")
        lines.append(f"- Classification: {dovi.get('classification', 'Unverified')}")
        if "total_rpus" in dovi:
            lines.append(
                f"- RPUs: {dovi['total_rpus']} total, {dovi['fel_frames']} FEL, "
                f"{dovi['mel_frames']} MEL, {dovi['residuals_enabled_frames']} residuals enabled"
            )
        if dovi.get("residual_check"):
            rc = dovi["residual_check"]
            if "decoded_frames" in rc:
                lines.append(
                    f"- Residuals: {rc['decoded_frames']} decoded, "
                    f"{rc['non_neutral_frames']} non-neutral, {rc['neutral_frames']} neutral"
                )
    return "\n".join(lines) + "\n"


def cmd_analyze(args: argparse.Namespace) -> int:
    input_path = Path(args.input_path).resolve()
    if not input_path.exists():
        print(f"Error: input not found: {input_path}", file=sys.stderr)
        return 1

    input_kind = _detect_input_kind(input_path)
    sanitize_name = args.sanitize_name or input_path.name
    out_dir = Path(args.output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    manifest = load_manifest()
    if args.image_digest:
        manifest["image_digest"] = args.image_digest

    with tempfile.TemporaryDirectory(dir=args.temp_dir) as tmp:
        tmp_path = Path(tmp)
        replacements = [
            (str(input_path), sanitize_name),
            (str(Path(args.input_path)), sanitize_name),
            (str(input_path.parent) + "/", ""),
            (str(input_path.parent), ""),
            (str(tmp_path) + "/", ""),
            (str(tmp_path), sanitize_name),
        ]

        bdinfo_result: dict[str, Any] | None = None
        probe_target: Path | None = input_path
        clip_label = sanitize_name

        if input_kind in {"iso", "bdmv"}:
            bdinfo_txt_path = out_dir / "bdinfo.txt"
            bdinfo_json_path = tmp_path / "bdinfo.json"
            bd_cmd = [
                "bdinfo-cli",
                str(input_path),
                "--out",
                str(bdinfo_txt_path),
                "--json",
                str(bdinfo_json_path),
                "--sanitize-name",
                sanitize_name,
            ]
            if args.playlist:
                bd_cmd.extend(["--playlist", args.playlist])
            if args.all_playlists:
                bd_cmd.append("--all-playlists")
            if args.quick_bdinfo:
                bd_cmd.append("--quick")
            bd_proc = _run(bd_cmd, check=False)
            bdinfo_raw = (
                bdinfo_txt_path.read_text(encoding="utf-8", errors="replace")
                if bdinfo_txt_path.exists()
                else ""
            )
            bdinfo_raw = _sanitize_text(bdinfo_raw, replacements)
            if bdinfo_txt_path.exists():
                bdinfo_txt_path.write_text(bdinfo_raw, encoding="utf-8")
            bdinfo_summary = (
                _sanitize_json(json.loads(bdinfo_json_path.read_text(encoding="utf-8")), replacements)
                if bdinfo_json_path.exists()
                else None
            )
            bdinfo_result = {
                "returncode": bd_proc.returncode,
                "raw": bdinfo_raw,
                "summary": bdinfo_summary,
                "stderr": _sanitize_text(bd_proc.stderr, replacements),
            }

            clips = (bdinfo_summary or {}).get("clips") or []
            primary_clip = clips[0].get("stream_file") if clips else None
            if primary_clip:
                clip_label = f"{sanitize_name} ({primary_clip})"
                if input_kind == "bdmv":
                    probe_target = _resolve_bdmv_clip(input_path, primary_clip)
                else:
                    dumped = tmp_path / primary_clip
                    dump_cmd = [
                        "bdinfo-cli",
                        str(input_path),
                        "--dump-stream",
                        primary_clip,
                        "--dump-out",
                        str(dumped),
                    ]
                    if args.probe_mb and args.probe_mb > 0:
                        dump_cmd.extend(
                            ["--dump-max-bytes", str(args.probe_mb * 1024 * 1024)]
                        )
                    dump_proc = _run(dump_cmd, check=False)
                    if dump_proc.returncode == 0 and dumped.exists():
                        probe_target = dumped
                        replacements.append((str(dumped), f"{sanitize_name}/BDMV/STREAM/{primary_clip}"))
                    else:
                        probe_target = None
            elif input_kind == "iso":
                probe_target = None

        if probe_target is not None and probe_target.exists():
            if probe_target != input_path:
                replacements.append((str(probe_target), clip_label))
            ffprobe_result = _run_ffprobe(probe_target, replacements)
            mediainfo_result = _run_mediainfo(probe_target, replacements)
        else:
            ffprobe_result = {
                "returncode": 1,
                "raw": "Unable to resolve main Blu-ray stream clip for ffprobe.",
                "json": None,
            }
            mediainfo_result = {
                "returncode": 1,
                "raw": "Unable to resolve main Blu-ray stream clip for MediaInfo.",
                "json": None,
            }

        dovi_result: dict[str, Any] | None = None
        if not args.skip_dovi and probe_target is not None and probe_target.exists():
            dovi_result = _run_dovi_tool(
                probe_target,
                tmp_path,
                verify_residuals=args.verify_residuals,
                ffprobe_json=ffprobe_result.get("json"),
                replacements=replacements,
            )
        elif args.skip_dovi:
            dovi_result = {"status": "skipped", "reason": "Skipped by --skip-dovi."}

    # Disc probes currently inspect only the first clip. Never describe a
    # capped ISO probe or one part of a branched playlist as the whole title.
    if dovi_result is None:
        dovi_result = {"status": "unavailable"}
    dovi_result["complete_stream"] = bdinfo_result is None or (
        bdinfo_result["returncode"] == 0 and len(clips) == 1
        and not (input_kind == "iso" and args.probe_mb)
    )
    dovi_result["classification"] = classify(dovi_result)
    bundle = {
        "schema_version": 1,
        "input_name": sanitize_name,
        "input_kind": input_kind,
        "analyzed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "provenance": manifest,
        "bdinfo": bdinfo_result,
        "mediainfo": mediainfo_result,
        "ffprobe": ffprobe_result,
        "dovi_tool": dovi_result,
    }

    (out_dir / "ffprobe.txt").write_text(ffprobe_result["raw"], encoding="utf-8")
    if ffprobe_result.get("json") is not None:
        (out_dir / "ffprobe.json").write_text(
            json.dumps(ffprobe_result["json"], indent=2) + "\n", encoding="utf-8"
        )
    (out_dir / "mediainfo.txt").write_text(mediainfo_result["raw"], encoding="utf-8")
    if mediainfo_result.get("json") is not None:
        (out_dir / "mediainfo.json").write_text(
            json.dumps(mediainfo_result["json"], indent=2) + "\n", encoding="utf-8"
        )
    if dovi_result is not None:
        (out_dir / "dovi_tool.json").write_text(
            json.dumps(dovi_result, indent=2) + "\n", encoding="utf-8"
        )
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "evidence.json").write_text(
        json.dumps(bundle, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "summary.md").write_text(
        _build_summary_markdown(bundle), encoding="utf-8"
    )
    if args.stdout:
        print(json.dumps(bundle, indent=2))
    else:
        print(f"Wrote evidence bundle to {out_dir}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dv-analyze",
        description="Analyze MKV, M2TS, BDMV, or Blu-ray ISO using bleeding-edge BDInfo, MediaInfo, FFprobe, and dovi_tool.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("manifest", help="Print embedded image & tool version/commit manifest.")
    sub.add_parser("selftest", help="Verify all bundled tools execute properly.")

    an = sub.add_parser("analyze", help="Analyze a media file, BDMV directory, or ISO.")
    an.add_argument("input_path", help="Path to MKV, M2TS, ISO, or BDMV root folder.")
    an.add_argument(
        "-o",
        "--output-dir",
        default="./dv-analyzer-out",
        help="Directory to write raw tool outputs and evidence.json.",
    )
    an.add_argument(
        "--sanitize-name",
        help="Public display filename/label replacing container/host paths.",
    )
    an.add_argument("--playlist", help="Specific BDInfo playlist (e.g. 00002.MPLS).")
    an.add_argument(
        "--all-playlists",
        action="store_true",
        help="Scan all valid playlists in BDInfo instead of only the main feature.",
    )
    an.add_argument(
        "--quick-bdinfo",
        action="store_true",
        help="Skip full .m2ts bitrate scanning in BDInfo (metadata only).",
    )
    an.add_argument(
        "--verify-residuals",
        action="store_true",
        help="Decode full 10-bit enhancement layer to count non-neutral vs neutral frames.",
    )
    an.add_argument(
        "--skip-dovi",
        action="store_true",
        help="Skip HEVC extraction and dovi_tool analysis.",
    )
    an.add_argument(
        "--probe-mb",
        type=int,
        default=0,
        help="When extracting main .m2ts from an ISO for ffprobe/mediainfo, cap extracted clip size in MiB (0 = full clip).",
    )
    an.add_argument("--temp-dir", help="Scratch directory for temporary bitstreams.")
    an.add_argument(
        "--image-digest",
        help="Optional sha256:... image manifest digest to embed into provenance.",
    )
    an.add_argument(
        "--stdout",
        action="store_true",
        help="Also print the full evidence.json payload to stdout.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "manifest":
        return cmd_manifest(args)
    if args.command == "selftest":
        return cmd_selftest(args)
    if args.command == "analyze":
        return cmd_analyze(args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
