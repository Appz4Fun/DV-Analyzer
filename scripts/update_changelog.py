#!/usr/bin/env python3
"""Collect upstream + DV-Analyzer commits since the prior nightly build and summarize via Claude Opus 5.6."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent.parent
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_MODEL = "claude-opus-5-6"
ANTHROPIC_EFFORT = "medium"

UPSTREAM_ORDER = [
    ("bdinfo", "UniqProject/BDInfo", "dev"),
    ("mediainfo", "MediaArea/MediaInfo", "master"),
    ("mediainfolib", "MediaArea/MediaInfoLib", "master"),
    ("zenlib", "MediaArea/ZenLib", "master"),
    ("ffmpeg", "FFmpeg/FFmpeg", "master"),
    ("dovi_tool", "quietvoid/dovi_tool", "main"),
]


def _github_get(url: str, token: str | None) -> Any:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "dv-analyzer-changelog",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _normalize_gh_commit(item: dict[str, Any]) -> dict[str, str]:
    c = item.get("commit") or {}
    msg = (c.get("message") or "").strip()
    subject = msg.splitlines()[0] if msg else ""
    date = ((c.get("committer") or {}).get("date") or (c.get("author") or {}).get("date") or "")
    author = ((c.get("author") or {}).get("name") or "")
    return {
        "sha": str(item.get("sha") or ""),
        "date": str(date),
        "author": str(author),
        "subject": subject,
    }


def _fetch_upstream_commits(
    repo: str,
    curr_sha: str,
    prev_sha: str | None,
    cutoff_iso: str,
    prev_cutoff_iso: str | None,
    token: str | None,
) -> list[dict[str, str]]:
    if prev_sha:
        if prev_sha == curr_sha:
            return []
        url = f"https://api.github.com/repos/{repo}/compare/{prev_sha}...{curr_sha}"
        try:
            comp = _github_get(url, token)
            commits = [_normalize_gh_commit(c) for c in (comp.get("commits") or [])]
            if commits and comp.get("total_commits", len(commits)) == len(commits):
                return list(reversed(commits))
            # If compare truncated (>250 commits) or returned a huge history, fall back to bounded commits query.
        except urllib.error.HTTPError:
            pass

    params: dict[str, str] = {"sha": curr_sha, "per_page": "100"}
    if prev_cutoff_iso:
        params["since"] = prev_cutoff_iso
    elif cutoff_iso:
        dt = datetime.fromisoformat(cutoff_iso.replace("Z", "+00:00"))
        params["since"] = (dt - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
    if cutoff_iso:
        params["until"] = cutoff_iso
    url = f"https://api.github.com/repos/{repo}/commits?{urllib.parse.urlencode(params)}"
    raw = _github_get(url, token)
    return [_normalize_gh_commit(item) for item in raw]


def _local_git_commits(
    repo_root: Path,
    curr_commit: str,
    prev_commit: str | None,
    cutoff_iso: str,
) -> list[dict[str, str]]:
    if not (repo_root / ".git").exists():
        return []
    rev_spec = f"{prev_commit}..{curr_commit}" if prev_commit and prev_commit != curr_commit else curr_commit
    if prev_commit == curr_commit:
        return []
    cmd = [
        "git",
        "-C",
        str(repo_root),
        "log",
        rev_spec,
        "--grep=\\[skip ci\\]",
        "--invert-grep",
        "--max-count=50",
        "--format=%H%x1f%aI%x1f%an%x1f%s",
    ]
    if not prev_commit and cutoff_iso:
        cmd.append(f"--until={cutoff_iso}")
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        return []
    commits: list[dict[str, str]] = []
    for line in proc.stdout.splitlines():
        parts = line.split("\x1f")
        if len(parts) >= 4:
            commits.append({"sha": parts[0], "date": parts[1], "author": parts[2], "subject": parts[3]})
    return commits


def _build_prompt(
    *,
    build_date: str,
    image_tag: str,
    prev_date: str | None,
    tools: dict[str, Any],
    commits_by_repo: dict[str, list[dict[str, str]]],
) -> str:
    sections = [
        f"Build Date: {build_date}",
        f"Image Tag: xbmc4lyfe/dv-analyzer:{image_tag}",
        f"Previous Nightly Date: {prev_date or 'none (initial baseline build)'}",
        "",
        "Tool Versions Built:",
    ]
    for key in ("bdinfo", "mediainfo", "mediainfolib", "zenlib", "ffmpeg", "ffprobe", "dovi_tool"):
        t = tools.get(key) or {}
        if t:
            sections.append(
                f"- {key}: {t.get('version', '')} ({t.get('repo', '')}@{t.get('branch', '')} commit {str(t.get('commit', ''))[:12]})"
            )
    sections.extend(["", "Commits Included Since Previous Build:"])
    budget = 28000
    used = sum(len(s) + 1 for s in sections)
    for repo_name, commits in commits_by_repo.items():
        header = f"\n### {repo_name} ({len(commits)} commits)"
        sections.append(header)
        used += len(header) + 1
        if not commits:
            sections.append("- (no new commits)")
            continue
        for c in commits[:60]:
            line = f"- {c['sha'][:10]} {c['subject']}"
            if used + len(line) + 1 > budget:
                sections.append(f"- ... ({len(commits)} commits total; truncated for prompt budget)")
                break
            sections.append(line)
            used += len(line) + 1
    return "\n".join(sections)


def call_anthropic_summary(
    prompt: str,
    *,
    api_key: str,
    api_url: str = ANTHROPIC_URL,
    model: str = ANTHROPIC_MODEL,
    effort: str = ANTHROPIC_EFFORT,
) -> str:
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY is required to generate the nightly changelog summary.")
    payload = {
        "model": model,
        "max_tokens": 4096,
        "output_config": {"effort": effort},
        "system": (
            "You write concise, technically accurate nightly changelog summaries for DV-Analyzer, "
            "a multi-arch Docker image bundling BDInfo, MediaInfo, MediaInfoLib, ZenLib, FFmpeg/ffprobe, and dovi_tool. "
            "Given exact git commits and versions since the previous nightly build, summarize the changes in Markdown. "
            "Group changes clearly by component or theme using bullet points. Only state facts directly supported by "
            "the provided commit list—never invent commits, version bumps, or infrastructure details."
        ),
        "messages": [{"role": "user", "content": prompt}],
    }
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        api_url,
        data=body,
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
            "user-agent": "dv-analyzer-changelog/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        raw = json.loads(resp.read().decode("utf-8"))
    if raw.get("type") != "message" or not isinstance(raw.get("content"), list):
        raise RuntimeError(f"Unexpected Anthropic API response: {raw}")
    text_parts = [
        block["text"]
        for block in raw["content"]
        if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str)
    ]
    summary = "".join(text_parts).strip()
    if not summary:
        raise RuntimeError(f"Anthropic API returned no text blocks: {raw}")
    return summary


def update_changelog(
    *,
    changelog_path: Path,
    manifest: dict[str, Any],
    build_date: str,
    cutoff_iso: str,
    image_tag: str,
    image_digest: str,
    updated_nightly_tag: bool,
    repo_commit: str,
    repo_root: Path,
    github_token: str | None,
    anthropic_api_key: str,
    anthropic_url: str = ANTHROPIC_URL,
) -> dict[str, Any]:
    if changelog_path.exists():
        data = json.loads(changelog_path.read_text(encoding="utf-8"))
    else:
        data = {"schema_version": 1, "entries": []}

    existing = [e for e in (data.get("entries") or []) if e.get("build_date") != build_date]
    earlier = sorted([e for e in existing if e.get("build_date", "") < build_date], key=lambda e: e["build_date"], reverse=True)
    prev = earlier[0] if earlier else None

    tools = manifest.get("tools") or {}
    commits_by_repo: dict[str, list[dict[str, str]]] = {}

    dv_commits = _local_git_commits(
        repo_root,
        repo_commit,
        prev.get("repo_commit") if prev else None,
        cutoff_iso,
    )
    commits_by_repo["Appz4Fun/DV-Analyzer"] = dv_commits

    prev_tools = (prev.get("tools") or {}) if prev else {}
    prev_cutoff = (prev.get("cutoff_iso") or prev.get("built_at")) if prev else None
    for tool_key, repo_slug, _branch in UPSTREAM_ORDER:
        curr_sha = (tools.get(tool_key) or {}).get("commit", "")
        prev_sha = (prev_tools.get(tool_key) or {}).get("commit") if prev_tools else None
        commits_by_repo[repo_slug] = _fetch_upstream_commits(
            repo_slug,
            curr_sha,
            prev_sha,
            cutoff_iso or manifest.get("built_at", ""),
            prev_cutoff,
            github_token,
        )

    prompt = _build_prompt(
        build_date=build_date,
        image_tag=image_tag,
        prev_date=prev.get("build_date") if prev else None,
        tools=tools,
        commits_by_repo=commits_by_repo,
    )
    summary_md = call_anthropic_summary(prompt, api_key=anthropic_api_key, api_url=anthropic_url)

    entry = {
        "build_date": build_date,
        "built_at": manifest.get("built_at") or cutoff_iso or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cutoff_iso": cutoff_iso,
        "image_tag": image_tag,
        "updated_nightly_tag": updated_nightly_tag,
        "image_digest": image_digest,
        "repo_commit": repo_commit,
        "tools": tools,
        "commit_counts": {k: len(v) for k, v in commits_by_repo.items()},
        "commits_by_repo": commits_by_repo,
        "ai_model": ANTHROPIC_MODEL,
        "ai_effort": ANTHROPIC_EFFORT,
        "summary_md": summary_md,
    }
    existing.append(entry)
    existing.sort(key=lambda e: e.get("build_date", ""), reverse=True)
    data = {"schema_version": 1, "entries": existing}
    changelog_path.parent.mkdir(parents=True, exist_ok=True)
    changelog_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return entry


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--changelog", type=Path, default=ROOT / "site" / "data" / "changelog.json")
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--build-date", required=True)
    parser.add_argument("--cutoff-iso", default="")
    parser.add_argument("--image-tag", required=True)
    parser.add_argument("--image-digest", default="")
    parser.add_argument("--updated-nightly-tag", default="true")
    parser.add_argument("--repo-commit", required=True)
    parser.add_argument("--repo-root", type=Path, default=ROOT)
    parser.add_argument("--anthropic-url", default=ANTHROPIC_URL)
    args = parser.parse_args()

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    entry = update_changelog(
        changelog_path=args.changelog.resolve(),
        manifest=manifest,
        build_date=args.build_date,
        cutoff_iso=args.cutoff_iso,
        image_tag=args.image_tag,
        image_digest=args.image_digest,
        updated_nightly_tag=str(args.updated_nightly_tag).lower() == "true",
        repo_commit=args.repo_commit,
        repo_root=args.repo_root.resolve(),
        github_token=os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or None,
        anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY", ""),
        anthropic_url=args.anthropic_url,
    )
    print(json.dumps({"build_date": entry["build_date"], "commit_counts": entry["commit_counts"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
