#!/usr/bin/env python3
"""Render Docker Hub README / AI changelog overview and sync via Docker Hub v2 API."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent

SHORT_DESCRIPTION = (
    "Multi-arch nightly Dolby Vision & UHD Blu-ray analyzer (BDInfo, MediaInfo, FFmpeg, dovi_tool)"
)
assert len(SHORT_DESCRIPTION.encode("utf-8")) <= 100

MAX_FULL_DESCRIPTION_BYTES = 24500
GITHUB_REPO_URL = "https://github.com/Appz4Fun/DV-Analyzer"
CI_WORKFLOW_URL = "https://github.com/Appz4Fun/DV-Analyzer/actions/workflows/build-nightly.yml"
DOCS_SITE_URL = "https://dv-analyzer.xbmc4lyfe.com"

_TOOL_ROWS = [
    ("bdinfo", "BDInfo (`bdinfo-cli`)"),
    ("mediainfo", "MediaInfo"),
    ("mediainfolib", "MediaInfoLib"),
    ("zenlib", "ZenLib"),
    ("ffmpeg", "FFmpeg / ffprobe"),
    ("dovi_tool", "dovi_tool"),
]


def _short_digest(digest: str) -> str:
    if not digest:
        return "pending"
    if digest.startswith("sha256:"):
        return f"sha256:{digest[7:19]}"
    return digest[:19]


def _demote_summary_markdown(summary_md: str) -> str:
    """Strip redundant nightly header lines and demote headings inside summary_md safely."""
    lines = summary_md.strip().splitlines()
    filtered: list[str] = []
    skipping_header = True
    for line in lines:
        stripped = line.strip()
        if skipping_header:
            if not stripped:
                continue
            if stripped.startswith("# DV-Analyzer Nightly:"):
                continue
            if stripped.startswith("**Image:**"):
                continue
            skipping_header = False
        filtered.append(line)

    out: list[str] = []
    in_fence = False
    for line in filtered:
        stripped = line.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            out.append(line)
            continue
        if not in_fence:
            m = re.match(r"^(#{1,6})\s+(.*)$", line)
            if m:
                hashes, text = m.groups()
                new_level = "####" if len(hashes) <= 2 else "#####"
                out.append(f"{new_level} {text}")
                continue
        out.append(line)
    return "\n".join(out).strip()


def _render_tools_section(latest: dict[str, Any]) -> str:
    tools = latest.get("tools") or {}
    tag = latest.get("image_tag") or "nightly"
    built_at = latest.get("built_at") or latest.get("build_date") or ""
    digest = latest.get("image_digest") or ""
    repo_commit = latest.get("repo_commit") or ""

    lines = [
        "## Latest Nightly Build & Bundled Tools",
        "",
        f"- **Latest build:** `{tag}` (`{built_at}`)",
    ]
    if digest:
        lines.append(f"- **Multi-arch manifest digest:** `{digest}`")
    if repo_commit:
        lines.append(
            f"- **Source revision:** [`{repo_commit[:12]}`]({GITHUB_REPO_URL}/commit/{repo_commit})"
        )
    lines.extend(
        [
            "",
            "| Tool | Version | Upstream Source | Commit |",
            "| --- | --- | --- | --- |",
        ]
    )
    for key, label in _TOOL_ROWS:
        meta = tools.get(key) or {}
        version = str(meta.get("version") or "unknown")
        repo = str(meta.get("repo") or "")
        branch = str(meta.get("branch") or "")
        commit = str(meta.get("commit") or "")
        src_ref = f"`{repo}@{branch}`" if repo and branch else (f"`{repo}`" if repo else "—")
        if repo and commit:
            commit_cell = f"[`{commit[:12]}`](https://github.com/{repo}/commit/{commit})"
        elif commit:
            commit_cell = f"`{commit[:12]}`"
        else:
            commit_cell = "—"
        lines.append(f"| {label} | `{version}` | {src_ref} | {commit_cell} |")
    return "\n".join(lines)


def _render_full_entry(entry: dict[str, Any]) -> str:
    build_date = str(entry.get("build_date") or "unknown")
    tag = str(entry.get("image_tag") or f"{build_date}-nightly")
    digest = _short_digest(str(entry.get("image_digest") or ""))
    ai_model = str(entry.get("ai_model") or "claude-opus-5-6")
    ai_effort = str(entry.get("ai_effort") or "medium")
    body = _demote_summary_markdown(str(entry.get("summary_md") or ""))

    header = [
        f"### {build_date} (`{tag}`)",
        "",
        f"*Digest: `{digest}` · Summarized by `{ai_model}` (`{ai_effort}` effort)*",
    ]
    if body:
        header.extend(["", body])
    return "\n".join(header)


def _render_archive_row(entry: dict[str, Any]) -> str:
    build_date = str(entry.get("build_date") or "unknown")
    tag = str(entry.get("image_tag") or f"{build_date}-nightly")
    digest = _short_digest(str(entry.get("image_digest") or ""))
    counts = entry.get("commit_counts") or {}
    total_commits = sum(int(v) for v in counts.values()) if isinstance(counts, dict) else 0
    return (
        f"| `{build_date}` | `{tag}` | `{digest}` | {total_commits} "
        f"| [Full notes]({DOCS_SITE_URL}/changelog#{build_date}) |"
    )


def _render_archive_section(omitted: list[dict[str, Any]]) -> str:
    if not omitted:
        return ""
    lines = [
        "",
        "### Earlier Nightly Builds",
        "",
        "| Date | Image Tag | Digest | Upstream Commits | Changelog |",
        "| --- | --- | --- | ---: | --- |",
    ]
    for entry in omitted:
        lines.append(_render_archive_row(entry))
    return "\n".join(lines)


def _truncate_utf8_lines(text: str, max_bytes: int, suffix: str) -> str:
    suffix_bytes = len(suffix.encode("utf-8"))
    if len(text.encode("utf-8")) + suffix_bytes <= max_bytes:
        return text + suffix
    budget = max(0, max_bytes - suffix_bytes)
    kept: list[str] = []
    used = 0
    for line in text.splitlines(keepends=True):
        line_bytes = len(line.encode("utf-8"))
        if used + line_bytes > budget:
            break
        kept.append(line)
        used += line_bytes
    return "".join(kept).rstrip() + suffix


def render_overview(
    changelog: dict[str, Any],
    *,
    max_bytes: int = MAX_FULL_DESCRIPTION_BYTES,
) -> str:
    """Render pure GFM overview Markdown for Docker Hub within max_bytes UTF-8."""
    entries = sorted(
        changelog.get("entries") or [],
        key=lambda e: str(e.get("build_date") or ""),
        reverse=True,
    )
    latest = entries[0] if entries else {}

    intro = "\n".join(
        [
            "# DV-Analyzer",
            "",
            (
                f"[![GitHub Repo](https://img.shields.io/badge/GitHub-Appz4Fun%2FDV--Analyzer-181717?style=flat-square&logo=github)]({GITHUB_REPO_URL}) "
                f"[![Nightly CI/CD](https://img.shields.io/github/actions/workflow/status/Appz4Fun/DV-Analyzer/build-nightly.yml?branch=main&style=flat-square&logo=githubactions&logoColor=white&label=nightly%20CI%2FCD)]({CI_WORKFLOW_URL}) "
                f"[![Docs & Samples](https://img.shields.io/badge/docs-dv--analyzer.xbmc4lyfe.com-0d9488?style=flat-square)]({DOCS_SITE_URL}/) "
                "![Platforms](https://img.shields.io/badge/platforms-linux%2Famd64%20%7C%20linux%2Farm64-0db7ed?style=flat-square&logo=linux&logoColor=white)"
            ),
            "",
            (
                "Multi-architecture (`linux/amd64` and `linux/arm64`) media inspection image compiled nightly "
                "from upstream `master`/`main`/`dev` branches of **BDInfo (`bdinfo-cli`)**, **MediaInfo / MediaInfoLib / ZenLib**, "
                "**FFmpeg / ffprobe**, and **dovi_tool** for reproducible MKV, M2TS, BDMV, and UHD Blu-ray ISO evidence bundles."
            ),
            "",
            "## Links",
            "",
            f"- **GitHub repository:** [{GITHUB_REPO_URL}]({GITHUB_REPO_URL})",
            f"- **Nightly CI/CD workflow:** [{CI_WORKFLOW_URL}]({CI_WORKFLOW_URL})",
            f"- **Documentation, CLI installer & sample MKVs/ISOs:** [{DOCS_SITE_URL}/]({DOCS_SITE_URL}/)",
            f"- **Full AI changelog archive:** [{DOCS_SITE_URL}/changelog]({DOCS_SITE_URL}/changelog)",
        ]
    )

    quick_start = "\n".join(
        [
            "## Quick Start",
            "",
            "### Option 1 — Host CLI (`dv_analyze`)",
            "",
            "Install the zero-dependency wrapper on macOS or Linux (`python3` + `docker`); pass a release folder or file and get sanitized `evidence.json` on `stdout`:",
            "",
            "```sh",
            f"curl -fsSL {DOCS_SITE_URL}/install.sh | sh",
            "dv_analyze media_folder/",
            "dv_analyze movie.mkv --verify-residuals | jq .",
            "dv_analyze update",
            "```",
            "",
            "### Option 2 — Direct `docker run`",
            "",
            "```sh",
            "docker pull xbmc4lyfe/dv-analyzer:nightly",
            "docker run --rm xbmc4lyfe/dv-analyzer:nightly manifest",
            "docker run --rm \\",
            '  -v "$PWD:/data:ro" -w /data \\',
            "  xbmc4lyfe/dv-analyzer:nightly \\",
            "  analyze ./disc.iso --output-dir /tmp/out --stdout",
            "```",
            "",
            "### Tags",
            "",
            "- `:nightly` — rolling multi-arch tag updated after each nightly `06:00 UTC` CI build.",
            "- `:YYYY-MM-DD-nightly` — immutable date-pinned multi-arch build (`--pull` safe with exact SHA-256 digest provenance).",
        ]
    )

    changelog_header = "\n".join(
        [
            "## Nightly AI Changelog (`claude-opus-5-6`)",
            "",
            (
                "Updated automatically every nightly build by [`scripts/update_changelog.py`]"
                f"({GITHUB_REPO_URL}/blob/main/scripts/update_changelog.py) using Anthropic `claude-opus-5-6` "
                "(`effort: medium`) over upstream and repository Git commits, then synced to Docker Hub by "
                f"[`build-nightly.yml`]({CI_WORKFLOW_URL})."
            ),
        ]
    )

    sections_head = [intro]
    if latest:
        sections_head.append(_render_tools_section(latest))
    sections_head.append(quick_start)
    sections_head.append(changelog_header)
    prefix = "\n\n".join(sections_head)

    footer = (
        f"\n\n---\n\nFull nightly history, commit tables, and sample analyzer bundles: "
        f"[dv-analyzer.xbmc4lyfe.com/changelog]({DOCS_SITE_URL}/changelog).\n"
    )

    if not entries:
        doc = prefix + "\n\nNo nightly changelog entries recorded yet." + footer
        return _truncate_utf8_lines(doc, max_bytes, "")

    full_blocks = [_render_full_entry(entry) for entry in entries]

    for keep in range(len(entries), 0, -1):
        included = "\n\n".join(full_blocks[:keep])
        archive = _render_archive_section(entries[keep:])
        candidate = f"{prefix}\n\n{included}{archive}{footer}"
        if len(candidate.encode("utf-8")) <= max_bytes:
            return candidate

    # Fallback when even a single full entry + archive table exceeds max_bytes.
    for row_cap in range(len(entries) - 1, -1, -1):
        omitted = entries[1 : 1 + row_cap]
        remaining_count = max(0, len(entries) - 1 - row_cap)
        archive = _render_archive_section(omitted)
        if remaining_count:
            archive += f"\n\n*...plus {remaining_count} earlier builds on [{DOCS_SITE_URL}/changelog]({DOCS_SITE_URL}/changelog).*"
        static_bytes = len((prefix + "\n\n" + archive + footer).encode("utf-8"))
        if static_bytes < max_bytes:
            trunc_note = (
                f"\n\n*(Entry truncated for Docker Hub size limit — read complete notes at "
                f"[dv-analyzer.xbmc4lyfe.com/changelog]({DOCS_SITE_URL}/changelog).)*"
            )
            trimmed_first = _truncate_utf8_lines(full_blocks[0], max_bytes - static_bytes, trunc_note)
            candidate = f"{prefix}\n\n{trimmed_first}{archive}{footer}"
            if len(candidate.encode("utf-8")) <= max_bytes:
                return candidate

    return _truncate_utf8_lines(prefix + footer, max_bytes, "")


def _json_request(
    url: str,
    *,
    method: str,
    payload: dict[str, Any],
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    req_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "dv-analyzer-dockerhub-sync",
    }
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=req_headers,
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8", errors="replace").strip()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:400]
        raise RuntimeError(f"Docker Hub API {method} {url} failed with HTTP {exc.code}: {body}") from None


def push_dockerhub_overview(
    *,
    repo: str,
    username: str,
    password: str,
    description: str,
    full_description: str,
    hub_base_url: str = "https://hub.docker.com",
) -> dict[str, Any]:
    """Authenticate to Docker Hub v2 and update repository short and full descriptions."""
    base = hub_base_url.rstrip("/")
    login = _json_request(
        f"{base}/v2/users/login/",
        method="POST",
        payload={"username": username, "password": password},
    )
    token = str(login.get("token") or "").strip()
    if not token:
        raise RuntimeError("Docker Hub login response did not include an auth token.")

    return _json_request(
        f"{base}/v2/repositories/{repo}/",
        method="PATCH",
        payload={
            "description": description,
            "full_description": full_description,
        },
        headers={"Authorization": f"JWT {token}"},
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--changelog",
        type=Path,
        default=ROOT / "site" / "data" / "changelog.json",
        help="Path to changelog.json (default: site/data/changelog.json).",
    )
    parser.add_argument(
        "--repo",
        default="xbmc4lyfe/dv-analyzer",
        help="Docker Hub namespace/repository (default: xbmc4lyfe/dv-analyzer).",
    )
    parser.add_argument("--out", type=Path, help="Optional file path to write rendered Markdown.")
    parser.add_argument("--print", dest="print_md", action="store_true", help="Print rendered Markdown to stdout.")
    parser.add_argument("--push", action="store_true", help="Push short + full description to Docker Hub.")
    args = parser.parse_args(argv)

    changelog = json.loads(args.changelog.read_text(encoding="utf-8"))
    overview = render_overview(changelog)
    overview_bytes = len(overview.encode("utf-8"))

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(overview + "\n", encoding="utf-8")

    if args.print_md:
        print(overview)

    if args.push:
        username = os.environ.get("DOCKERHUB_USERNAME", "").strip()
        password = os.environ.get("DOCKERHUB_TOKEN", "").strip()
        if not username or not password:
            raise SystemExit("DOCKERHUB_USERNAME and DOCKERHUB_TOKEN must be set when using --push.")
        resp = push_dockerhub_overview(
            repo=args.repo,
            username=username,
            password=password,
            description=SHORT_DESCRIPTION,
            full_description=overview,
        )
        print(
            f"Updated Docker Hub {args.repo}: "
            f"description={len(SHORT_DESCRIPTION)} chars, "
            f"full_description={overview_bytes} bytes, "
            f"last_updated={resp.get('last_updated', 'ok')}"
        )
    elif not args.print_md and not args.out:
        print(
            f"Rendered Docker Hub overview for {args.repo}: "
            f"description={len(SHORT_DESCRIPTION)} chars, full_description={overview_bytes} bytes"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
