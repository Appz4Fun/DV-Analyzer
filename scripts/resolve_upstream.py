#!/usr/bin/env python3
"""Resolve upstream repository commits (live HEAD or historical --cutoff-iso)."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


UPSTREAMS = [
    ("bdinfo_commit", "UniqProject/BDInfo", "dev"),
    ("zenlib_commit", "MediaArea/ZenLib", "master"),
    ("mediainfolib_commit", "MediaArea/MediaInfoLib", "master"),
    ("mediainfo_commit", "MediaArea/MediaInfo", "master"),
    ("ffmpeg_commit", "FFmpeg/FFmpeg", "master"),
    ("dovi_tool_commit", "quietvoid/dovi_tool", "main"),
]


def _parse_iso(ts: str) -> datetime:
    """Parse an ISO-8601 timestamp string into an aware datetime."""
    dt = datetime.fromisoformat(ts.strip().replace("Z", "+00:00"))
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _find_first_parent_at_or_before(repo_dir: Path, branch: str, cutoff_dt: datetime) -> str | None:
    """Return the newest first-parent commit on branch with committer date <= cutoff_dt."""
    proc = subprocess.run(
        [
            "git",
            "-C",
            str(repo_dir),
            "log",
            "--first-parent",
            "--format=%H%x09%cI",
            f"refs/heads/{branch}",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    for line in proc.stdout.splitlines():
        if not line.strip():
            continue
        sha, commit_iso = line.split("\t", 1)
        if _parse_iso(commit_iso) <= cutoff_dt:
            return sha.strip()
    return None


def _resolve_first_parent_via_git(
    repo: str,
    branch: str,
    cutoff_iso: str,
    repo_url: str | None = None,
) -> str:
    """Resolve the first-parent commit on branch at or before cutoff_iso using a blobless/treeless git clone."""
    cutoff_dt = _parse_iso(cutoff_iso)
    url = repo_url or f"https://github.com/{repo}.git"
    with tempfile.TemporaryDirectory() as tmpdir:
        repo_path = Path(tmpdir)
        subprocess.run(
            [
                "git",
                "clone",
                "--bare",
                "--quiet",
                "--filter=tree:0",
                "--single-branch",
                "--branch",
                branch,
                "--depth=500",
                url,
                str(repo_path),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        sha = _find_first_parent_at_or_before(repo_path, branch, cutoff_dt)
        if sha is None:
            shallow = subprocess.run(
                ["git", "-C", str(repo_path), "rev-parse", "--is-shallow-repository"],
                capture_output=True,
                text=True,
                check=True,
            )
            if shallow.stdout.strip().lower() == "true":
                subprocess.run(
                    ["git", "-C", str(repo_path), "fetch", "--quiet", "--unshallow"],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                sha = _find_first_parent_at_or_before(repo_path, branch, cutoff_dt)
        if sha is None:
            raise RuntimeError(f"No first-parent commit resolved for {repo}@{branch} (cutoff={cutoff_iso!r})")
        return sha


def _resolve_via_github(repo: str, branch: str, cutoff_iso: str, token: str | None) -> str:
    params = {"sha": branch, "per_page": "1"}
    if cutoff_iso:
        params["until"] = cutoff_iso
    url = f"https://api.github.com/repos/{repo}/commits?{urllib.parse.urlencode(params)}"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "dv-analyzer-ci",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if not data or not isinstance(data, list) or not data[0].get("sha"):
        raise RuntimeError(f"No commit resolved for {repo}@{branch} (cutoff={cutoff_iso!r})")
    return str(data[0]["sha"])


def _ls_remote(repo: str, branch: str) -> str:
    proc = subprocess.run(
        ["git", "ls-remote", f"https://github.com/{repo}.git", f"refs/heads/{branch}"],
        capture_output=True,
        text=True,
        check=True,
    )
    line = proc.stdout.strip().splitlines()[0]
    return line.split()[0]


def resolve_all(*, build_date: str = "", cutoff_iso: str = "", token: str | None = None) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    resolved_date = build_date.strip() or now.strftime("%Y-%m-%d")
    resolved_cutoff = cutoff_iso.strip()
    built_at = resolved_cutoff or now.strftime("%Y-%m-%dT%H:%M:%SZ")
    out: dict[str, Any] = {
        "build_date": resolved_date,
        "date_tag": f"{resolved_date}-nightly",
        "cutoff_iso": resolved_cutoff,
        "build_timestamp": built_at,
    }
    for key, repo, branch in UPSTREAMS:
        if resolved_cutoff:
            sha = _resolve_first_parent_via_git(repo, branch, resolved_cutoff)
        elif token:
            sha = _resolve_via_github(repo, branch, "", token)
        else:
            sha = _ls_remote(repo, branch)
        out[key] = sha
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-date", default="")
    parser.add_argument("--cutoff-iso", default="")
    parser.add_argument("--github-output", type=Path)
    parser.add_argument("--json-out", type=Path)
    args = parser.parse_args()

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or None
    data = resolve_all(build_date=args.build_date, cutoff_iso=args.cutoff_iso, token=token)

    if args.github_output:
        lines = [f"{k}={v}" for k, v in data.items()]
        with args.github_output.open("a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    if args.json_out:
        args.json_out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(data, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
