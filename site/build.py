#!/usr/bin/env python3
"""Build the static Oxide documentation site for dv-analyzer.xbmc4lyfe.com.

    python3 site/build.py --out _site
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from markdown_it import MarkdownIt
from markdown_it.token import Token
from mdit_py_plugins.deflist import deflist_plugin
from mdit_py_plugins.tasklists import tasklists_plugin

SITE = Path(__file__).resolve().parent
ROOT = SITE.parent
MARKER = ".dv-analyzer-site"

ALERTS = {
    "NOTE": "note",
    "TIP": "help",
    "IMPORTANT": "important",
    "WARNING": "warning",
    "CAUTION": "caution",
}

SAMPLE_SPECS = [
    {
        "key": "dv-p7-fel",
        "prefix": "dv-p7-fel-sample",
        "page": "sample-dv-p7-fel.html",
        "title": "Dolby Vision Profile 7 FEL Sample",
        "profile": "Profile 7.6 (BL+FEL+RPU)",
        "video": "2160p HDR10 BL + 1080p Non-Neutral FEL EL (24 / 24 non-neutral)",
        "audio_summary": "TrueHD Atmos (eng), TrueHD 7.1 (fra), DD+ 5.1 (spa)",
        "sub_summary": "PGS (eng, fra, jpn) + SRT (eng, fra, deu in MKV)",
    },
    {
        "key": "dv-p7-mel",
        "prefix": "dv-p7-mel-sample",
        "page": "sample-dv-p7-mel.html",
        "title": "Dolby Vision Profile 7 MEL Sample",
        "profile": "Profile 7.6 (BL+MEL+RPU)",
        "video": "2160p HDR10 BL + 1080p Lossless Neutral-512 EL (0 / 24 non-neutral)",
        "audio_summary": "DTS:X (eng), DTS-HD MA (deu), DD+ / Atmos (fra)",
        "sub_summary": "PGS (eng, deu, spa) + SRT (eng, deu, spa, jpn in MKV)",
    },
    {
        "key": "dv-p5",
        "prefix": "dv-p5-sample",
        "page": "sample-dv-p5.html",
        "title": "Dolby Vision Profile 5 Sample",
        "profile": "Profile 5 (dvhe.05.06 BL+RPU)",
        "video": "2160p Full-Range IPTPQc2 Single-Layer RPU",
        "audio_summary": "DD+ / Atmos (eng), DD+ 5.1 (jpn), TrueHD Atmos (eng), DTS-HD MA (fra)",
        "sub_summary": "PGS (eng, jpn, spa) + SRT (eng, fra, jpn, spa in MKV)",
    },
]

TOOL_ORDER = ("bdinfo", "mediainfo", "mediainfolib", "zenlib", "ffmpeg", "ffprobe", "dovi_tool")


@dataclass
class Page:
    slug: str
    source: str
    meta: dict[str, Any]
    body: str = ""
    toc: list[dict[str, Any]] = field(default_factory=list)
    sections: list[dict[str, Any]] = field(default_factory=list)

    @property
    def url(self) -> str:
        return f"{self.slug}.html"

    @property
    def title(self) -> str:
        return self.meta["title"]


def slugify(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text).lower()
    text = re.sub(r"[`'\"’]", "", text)
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-") or "section"


def split_front_matter(text: str, name: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("+++\n"):
        raise SystemExit(f"{name}: missing +++ front matter")
    end = text.index("\n+++\n", 4)
    return tomllib.loads(text[4:end]), text[end + 5 :]


def markdown() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": True, "typographer": False})
    md.enable(["table", "strikethrough"])
    md.use(deflist_plugin)
    md.use(tasklists_plugin)

    def fence(renderer, tokens, idx, options, env):
        token = tokens[idx]
        lang = token.info.strip().split(" ")[0]
        label = html.escape(lang or "text")
        code = html.escape(token.content)
        return (
            f'<div class="code"><div class="code-head"><span>{label}</span>'
            f'<button class="copy" type="button" hidden>Copy</button></div>'
            f'<pre><code class="language-{label}">{code}</code></pre></div>\n'
        )

    md.add_render_rule("fence", fence)
    md.add_render_rule("table_open", lambda *a: '<div class="table-wrap"><table>\n')
    md.add_render_rule("table_close", lambda *a: "</table></div>\n")
    return md


def rewrite_links(tokens: list[Token]) -> None:
    for token in tokens:
        if token.children:
            rewrite_links(token.children)
        if token.type == "link_open":
            href = token.attrGet("href") or ""
            if not re.match(r"^[a-z]+:", href):
                href = re.sub(r"\.md(#|$)", r".html\1", href)
                token.attrSet("href", href)
            else:
                token.attrSet("class", "ext")


def convert_alerts(tokens: list[Token]) -> list[Token]:
    out: list[Token] = []
    closers: dict[int, str] = {}
    for i, token in enumerate(tokens):
        if token.type == "blockquote_open" and i + 2 < len(tokens):
            inline = tokens[i + 2]
            first = inline.children[0] if inline.children else None
            match = first and re.match(r"^\[!(\w+)\]\s*(.*)$", first.content)
            if match and match.group(1) in ALERTS:
                level = ALERTS[match.group(1)]
                title = match.group(2)
                first.content = ""
                if len(inline.children) > 1 and inline.children[1].type == "softbreak":
                    inline.children[1].type = "text"
                    inline.children[1].content = ""
                token.tag = "aside"
                token.attrSet("class", f"diag diag-{level}")
                closers[token.level] = "aside"
                head = Token("html_block", "", 0)
                head.content = (
                    f'<p class="diag-head"><span class="diag-level">{level}</span>'
                    + (f'<span class="diag-title">: {html.escape(title)}</span>' if title else "")
                    + '</p><div class="diag-body">\n'
                )
                out.append(token)
                out.append(head)
                continue
        if token.type == "blockquote_close" and closers.get(token.level):
            del closers[token.level]
            tail = Token("html_block", "", 0)
            tail.content = "</div>\n"
            token.tag = "aside"
            out.append(tail)
        out.append(token)
    cleaned: list[Token] = []
    i = 0
    while i < len(out):
        if (
            out[i].type == "paragraph_open"
            and i + 2 < len(out)
            and out[i + 1].type == "inline"
            and not "".join(c.content for c in out[i + 1].children or []).strip()
            and out[i + 2].type == "paragraph_close"
        ):
            i += 3
            continue
        cleaned.append(out[i])
        i += 1
    return cleaned


def render(md: MarkdownIt, page: Page) -> None:
    env: dict[str, Any] = {}
    tokens = md.parse(page.source, env)
    tokens = convert_alerts(tokens)
    rewrite_links(tokens)
    seen: dict[str, int] = {}
    for i, token in enumerate(tokens):
        if token.type == "heading_open":
            text = tokens[i + 1].content
            slug = slugify(text)
            if slug in seen:
                seen[slug] += 1
                slug = f"{slug}-{seen[slug]}"
            else:
                seen[slug] = 0
            token.attrSet("id", slug)
            plain = re.sub(r"[`*_]", "", text)
            if token.tag in ("h2", "h3"):
                page.toc.append({"level": int(token.tag[1]), "id": slug, "text": plain})
    page.body = md.renderer.render(tokens, md.options, env)
    page.sections = search_sections(page)


def search_sections(page: Page) -> list[dict[str, str]]:
    parts = re.split(r'(<h2 id="[^"]+">.*?</h2>)', page.body)
    sections = [{"s": "", "u": page.url, "x": parts[0]}]
    for i in range(1, len(parts), 2):
        hid = re.search(r'id="([^"]+)"', parts[i]).group(1)
        heading = re.sub(r"<[^>]+>", "", parts[i])
        sections.append({"s": html.unescape(heading), "u": f"{page.url}#{hid}", "x": parts[i + 1]})
    for section in sections:
        text = re.sub(r'<div class="code-head">.*?</div>', " ", section["x"], flags=re.S)
        text = re.sub(r"<[^>]+>", " ", text)
        section["x"] = re.sub(r"\s+", " ", html.unescape(text)).strip()
        section["t"] = page.title
    return [s for s in sections if s["x"] or s["s"]]


def _norm_repo(repo: str) -> str:
    repo = re.sub(r"^https?://github\.com/", "", repo.strip(), flags=re.I)
    return repo.strip("/")


def _short_version(tool_name: str, meta: dict[str, Any]) -> str:
    ver = str(meta.get("version") or "").strip()
    if tool_name in ("ffmpeg", "ffprobe") and ver.lower().startswith(("ffmpeg version ", "ffprobe version ")):
        parts = ver.split()
        if len(parts) >= 3:
            return parts[2]
    return ver


def _fenced_block(lang: str, text: str) -> str:
    """Wrap raw tool output in a fenced block immune to backticks inside the output."""
    cleaned = text.rstrip("\n")
    runs = re.findall(r"`+", cleaned)
    fence = "`" * max(3, max((len(r) for r in runs), default=2) + 1)
    return f"{fence}{lang}\n{cleaned}\n{fence}\n"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def _fmt_bytes(n: int) -> str:
    if n >= 1024 * 1024:
        return f"{n:,} B ({n / (1024 * 1024):.2f} MiB)"
    return f"{n:,} B ({n / 1024:.1f} KiB)"


def _render_tools_table(tools: dict[str, Any]) -> str:
    lines = [
        "| Tool | Reported version | Upstream repository | Branch | Exact git commit |",
        "| --- | --- | --- | --- | --- |",
    ]
    for name in TOOL_ORDER:
        meta = tools.get(name) or {}
        if not meta:
            continue
        repo = _norm_repo(str(meta.get("repo", "")))
        branch = str(meta.get("branch", ""))
        commit = str(meta.get("commit", ""))
        ver = _short_version(name, meta)
        commit_cell = (
            f"[`{commit[:12]}`](https://github.com/{repo}/commit/{commit})"
            if repo and len(commit) >= 7
            else f"`{commit}`"
        )
        repo_cell = f"[{repo}](https://github.com/{repo})" if repo else ""
        lines.append(f"| `{name}` | `{ver}` | {repo_cell} | `{branch}` | {commit_cell} |")
    return "\n".join(lines) + "\n"


def _load_json(path: Path, default: Any) -> Any:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def _render_sample_matrix(samples_dir: Path, evidence_dir: Path) -> str:
    lines = [
        "| Profile & page | MKV sample | Blu-ray ISO sample | Audio codecs | Subtitles | dovi_tool check |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for spec in SAMPLE_SPECS:
        prefix = spec["prefix"]
        mkv_path = samples_dir / f"{prefix}.mkv"
        iso_path = samples_dir / f"{prefix}.iso"
        mkv_sz = _fmt_bytes(mkv_path.stat().st_size) if mkv_path.exists() else "pending"
        iso_sz = _fmt_bytes(iso_path.stat().st_size) if iso_path.exists() else "pending"
        ev_iso = _load_json(evidence_dir / f"{prefix}-iso.json", {})
        ev_mkv = _load_json(evidence_dir / f"{prefix}-mkv.json", {})
        ev = ev_iso or ev_mkv
        dovi = ev.get("dovi_tool") or {}
        rc = dovi.get("residual_check") or {}
        if dovi.get("fel_frames"):
            dv_summary = f"{dovi['fel_frames']} FEL, {rc.get('non_neutral_frames', '?')}/{rc.get('decoded_frames', '?')} non-neutral"
        elif dovi.get("mel_frames"):
            dv_summary = f"{dovi['mel_frames']} MEL, {rc.get('neutral_frames', '?')}/{rc.get('decoded_frames', '?')} neutral (512)"
        else:
            dv_summary = f"{dovi.get('total_rpus', '?')} Profile 5 RPUs"
        lines.append(
            f"| [{spec['title']}]({spec['page']}) (`{spec['profile']}`) "
            f"| [`{prefix}.mkv`](samples/{prefix}.mkv) ({mkv_sz}) "
            f"| [`{prefix}.iso`](samples/{prefix}.iso) ({iso_sz}) "
            f"| {spec['audio_summary']} | {spec['sub_summary']} | {dv_summary} |"
        )
    return "\n".join(lines) + "\n"


def _describe_tracks(evidence: dict[str, Any]) -> list[dict[str, str]]:
    tracks = ((evidence.get("mediainfo") or {}).get("json") or {}).get("media", {}).get("track") or []
    rows = []
    for tr in tracks:
        kind = tr.get("@type", "")
        if kind == "General":
            continue
        fmt = str(tr.get("Commercial") or tr.get("Format_Commercial_IfAny") or tr.get("Format") or "")
        hdr = str(tr.get("HDR_Format") or "")
        detail = hdr or fmt
        if kind == "Audio":
            ch = tr.get("Channels") or tr.get("Channels_Original") or ""
            sr = tr.get("SamplingRate") or ""
            bd = tr.get("BitDepth") or ""
            parts = [fmt]
            if ch:
                parts.append(f"{ch}ch")
            if sr:
                parts.append(f"{int(float(sr)) // 1000} kHz" if sr.replace(".", "", 1).isdigit() else str(sr))
            if bd:
                parts.append(f"{bd}-bit")
            detail = " · ".join(parts)
        lang = str(tr.get("Language") or tr.get("Title") or "—")
        codec_id = str(tr.get("CodecID") or "")
        rows.append({"kind": kind, "detail": detail, "codec_id": codec_id, "lang": lang})
    return rows


def _render_sample_page(key: str, samples_dir: Path, evidence_dir: Path) -> str:
    spec = next((s for s in SAMPLE_SPECS if s["key"] == key), None)
    if not spec:
        raise ValueError(f"Unknown sample key: {key}")
    prefix = spec["prefix"]
    mkv_path = samples_dir / f"{prefix}.mkv"
    iso_path = samples_dir / f"{prefix}.iso"
    ev_mkv = _load_json(evidence_dir / f"{prefix}-mkv.json", {})
    ev_iso = _load_json(evidence_dir / f"{prefix}-iso.json", {})
    primary = ev_iso or ev_mkv
    prov = primary.get("provenance") or {}
    tools = prov.get("tools") or {}

    parts: list[str] = []
    parts.append(
        '<div class="actions">'
        f'<a class="button primary" href="samples/{prefix}.mkv" download>Download {prefix}.mkv</a>'
        f'<a class="button" href="samples/{prefix}.iso" download>Download {prefix}.iso</a>'
        f'<a class="button" href="samples/evidence/{prefix}-mkv.json">MKV evidence JSON</a>'
        f'<a class="button" href="samples/evidence/{prefix}-iso.json">ISO evidence JSON</a>'
        "</div>\n"
    )

    parts.append("## Artifacts and checksums\n")
    parts.append("| Container | File | Size | SHA-256 | Evidence bundle |\n| --- | --- | --- | --- | --- |\n")
    for label, fpath, ev_name in [
        ("Matroska (`.mkv`)", mkv_path, f"{prefix}-mkv.json"),
        ("UHD Blu-ray ISO (`.iso`)", iso_path, f"{prefix}-iso.json"),
    ]:
        if fpath.exists():
            sz = _fmt_bytes(fpath.stat().st_size)
            digest = _sha256(fpath)
            parts.append(
                f"| {label} | [`{fpath.name}`](samples/{fpath.name}) | {sz} | `{digest}` | [`{ev_name}`](samples/evidence/{ev_name}) |\n"
            )

    parts.append("\n## Track and subtitle layout\n")
    for container_label, ev in [("UHD Blu-ray ISO", ev_iso), ("Matroska MKV", ev_mkv)]:
        if not ev:
            continue
        rows = _describe_tracks(ev)
        parts.append(f"\n### {container_label} tracks (`{ev.get('input_name', '')}`)\n\n")
        parts.append("| Stream type | Format / details | Codec ID | Language / title |\n| --- | --- | --- | --- |\n")
        for r in rows:
            parts.append(
                f"| `{r['kind']}` | {r['detail']} | `{r['codec_id']}` | {r['lang']} |\n"
            )

    parts.append("\n## Container and tool provenance\n\n")
    img = prov.get("image", "xbmc4lyfe/dv-analyzer")
    tag = prov.get("image_tag", "nightly")
    img_digest = prov.get("image_digest", "")
    parts.append(f"- **Analyzer image:** `{img}:{tag}`" + (f" (`{img_digest}`)" if img_digest else "") + "\n")
    parts.append(f"- **Analyzed at:** `{primary.get('analyzed_at', '')}` (`{prov.get('arch', '')}`)\n\n")
    parts.append(_render_tools_table(tools))

    for container_label, ev in [("UHD Blu-ray ISO", ev_iso), ("Matroska MKV", ev_mkv)]:
        dovi = (ev or {}).get("dovi_tool") or {}
        if not dovi:
            continue
        parts.append(f"\n## dovi_tool verification ({container_label})\n\n")
        rc = dovi.get("residual_check") or {}
        parts.append(
            "| Metric | Value |\n| --- | --- |\n"
            f"| Source stream | `{dovi.get('source_stream', '')}` |\n"
            f"| `RPU.bin` SHA-256 | `{dovi.get('rpu_sha256', '')}` |\n"
            f"| Extracted HEVC SHA-256 | `{dovi.get('hevc_sha256', '')}` |\n"
            f"| Total RPUs / FEL / MEL | `{dovi.get('total_rpus', 0)}` total · `{dovi.get('fel_frames', 0)}` FEL · `{dovi.get('mel_frames', 0)}` MEL |\n"
        )
        if rc.get("decoded_frames") is not None:
            parts.append(
                f"| 10-bit EL residual check | `{rc['decoded_frames']}` decoded · `{rc['non_neutral_frames']}` non-neutral · `{rc['neutral_frames']}` neutral (value `{rc['neutral_sample_value']}`) |\n"
            )
        if dovi.get("rpu_summary_raw"):
            parts.append(f"\n### {container_label} `dovi_tool info -s`\n\n")
            parts.append(_fenced_block("text", dovi["rpu_summary_raw"]))

    if ev_iso and (ev_iso.get("bdinfo") or {}).get("raw"):
        parts.append("\n## Raw BDInfo output (ISO)\n\n")
        parts.append(_fenced_block("text", ev_iso["bdinfo"]["raw"]))

    for container_label, ev in [("UHD Blu-ray ISO", ev_iso), ("Matroska MKV", ev_mkv)]:
        mi_raw = ((ev or {}).get("mediainfo") or {}).get("raw")
        if mi_raw:
            parts.append(f"\n## Raw MediaInfo output ({container_label})\n\n")
            parts.append(_fenced_block("text", mi_raw))

    for container_label, ev in [("UHD Blu-ray ISO", ev_iso), ("Matroska MKV", ev_mkv)]:
        ff_raw = ((ev or {}).get("ffprobe") or {}).get("raw")
        if ff_raw:
            parts.append(f"\n## Raw ffprobe output ({container_label})\n\n")
            parts.append(_fenced_block("text", ff_raw))

    return "".join(parts)


def _render_changelog(changelog_data: dict[str, Any]) -> str:
    entries = sorted(changelog_data.get("entries") or [], key=lambda e: e.get("build_date", ""), reverse=True)
    if not entries:
        return (
            "> [!NOTE] Awaiting initial nightly run\n"
            "> No nightly changelog entries have been recorded in `site/data/changelog.json` yet.\n"
        )
    parts: list[str] = []
    for entry in entries:
        bdate = entry.get("build_date", "")
        tag = entry.get("image_tag", f"{bdate}-nightly")
        digest = entry.get("image_digest", "")
        updated_nightly = bool(entry.get("updated_nightly_tag"))
        ai_model = entry.get("ai_model", "claude-opus-5-6")
        ai_effort = entry.get("ai_effort", "medium")
        cutoff = entry.get("cutoff_iso") or entry.get("built_at", "")

        parts.append(f"\n## {tag}\n\n")
        badges = [
            f'<span class="tag tag-primary">{html.escape(tag)}</span>',
        ]
        if updated_nightly:
            badges.append('<span class="tag tag-ok">:nightly updated</span>')
        if digest:
            badges.append(f'<span class="tag tag-ref">{html.escape(digest[:19])}…</span>')
        badges.append(f'<span class="tag">{html.escape(ai_model)} · {html.escape(ai_effort)}</span>')
        parts.append(
            f'<div class="changelog-meta">{" ".join(badges)}<span>cutoff: <code>{html.escape(cutoff)}</code></span></div>\n\n'
        )

        summary_md = (entry.get("summary_md") or "").strip()
        if summary_md:
            # Demote accidental h1/h2 headings inside model output so page hierarchy stays clean.
            demoted = re.sub(r"^#{1,2}\s+", "### ", summary_md, flags=re.M)
            parts.append(demoted + "\n\n")

        tools = entry.get("tools") or {}
        if tools:
            parts.append(f"### Tool versions & commits ({bdate})\n\n")
            parts.append(_render_tools_table(tools) + "\n")

        commits_by_repo = entry.get("commits_by_repo") or {}
        for repo_name, commits in commits_by_repo.items():
            if not commits:
                continue
            repo_clean = _norm_repo(repo_name)
            parts.append(
                f'<details class="commit-details"><summary>{html.escape(repo_clean)} — {len(commits)} commit{"s" if len(commits) != 1 else ""}</summary>\n<ul>\n'
            )
            for c in commits[:100]:
                sha = c.get("sha", "")
                msg = (c.get("subject") or c.get("message", "")).splitlines()[0]
                date_str = c.get("date", "")
                link = f"https://github.com/{repo_clean}/commit/{sha}" if sha and "/" in repo_clean else ""
                sha_html = f'<a href="{html.escape(link)}"><code>{html.escape(sha[:10])}</code></a>' if link else f"<code>{html.escape(sha[:10])}</code>"
                parts.append(
                    f"<li>{sha_html} {html.escape(msg)}"
                    + (f' <span class="m">({html.escape(date_str[:10])})</span>' if date_str else "")
                    + "</li>\n"
                )
            if len(commits) > 100:
                parts.append(f"<li>…and {len(commits) - 100} additional commits</li>\n")
            parts.append("</ul>\n</details>\n\n")
    return "".join(parts)


def prepare_output(out: Path) -> None:
    if out == ROOT or out in ROOT.parents or out == SITE or SITE in out.parents or out in SITE.parents:
        raise SystemExit(f"refusing to write site into {out}: choose a separate directory, such as _site")
    if out.exists():
        if not out.is_dir():
            raise SystemExit(f"{out} exists and isn't a directory")
        if (out / MARKER).exists():
            shutil.rmtree(out)
        elif any(out.iterdir()):
            raise SystemExit(f"{out} isn't empty and wasn't made by site/build.py")
    out.mkdir(parents=True, exist_ok=True)
    (out / MARKER).write_text("Output of site/build.py.\n", encoding="utf-8")


def git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def build(out: Path, base_url: str | None = None) -> None:
    config = tomllib.loads((SITE / "site.toml").read_text(encoding="utf-8"))
    if base_url:
        config["site"]["base_url"] = base_url.rstrip("/") + "/"

    changelog = _load_json(SITE / "data" / "changelog.json", {"schema_version": 1, "entries": []})
    entries = sorted(changelog.get("entries") or [], key=lambda e: e.get("build_date", ""), reverse=True)
    latest_entry = entries[0] if entries else {}
    samples_dir = ROOT / "samples"
    evidence_dir = SITE / "data" / "samples"
    fallback_ev = _load_json(evidence_dir / "dv-p7-fel-sample-iso.json", {})
    latest_tools = latest_entry.get("tools") or (fallback_ev.get("provenance") or {}).get("tools") or {}
    latest_tag = latest_entry.get("image_tag") or (fallback_ev.get("provenance") or {}).get("image_tag") or "2026-12-31-nightly"

    replacements = {
        "{{latest_image_tag}}": latest_tag,
        "{{latest_tools_table}}": _render_tools_table(latest_tools),
        "{{sample_matrix_table}}": _render_sample_matrix(samples_dir, evidence_dir),
        "{{changelog_entries}}": _render_changelog(changelog),
    }
    for spec in SAMPLE_SPECS:
        replacements[f"{{{{sample_page:{spec['key']}}}}}"] = _render_sample_page(spec["key"], samples_dir, evidence_dir)

    md = markdown()
    pages: dict[str, Page] = {}
    nav = []
    for group in config["nav"]:
        items = []
        for slug in group["pages"]:
            source = SITE / "content" / f"{slug}.md"
            meta, body = split_front_matter(source.read_text(encoding="utf-8"), source.name)
            for token, value in replacements.items():
                body = body.replace(token, value)
            page = Page(slug=slug, source=body, meta=meta)
            pages[slug] = page
            items.append(page)
        nav.append({"title": group["title"], "pages": items})

    for page in pages.values():
        render(md, page)

    order = [p for group in nav for p in group["pages"]]
    site_config = dict(config["site"])
    site_config["branch"] = (
        os.environ.get("GITHUB_HEAD_REF") or os.environ.get("GITHUB_REF_NAME") or site_config["branch"]
    )
    sha = git("rev-parse", "--short=8", "HEAD")
    built = git("log", "-1", "--format=%cs")

    jenv = Environment(
        loader=FileSystemLoader(SITE / "templates"),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    prepare_output(out)
    shutil.copytree(SITE / "assets", out / "assets")
    if samples_dir.is_dir():
        dst_samples = out / "samples"
        dst_samples.mkdir(parents=True, exist_ok=True)
        for item in samples_dir.iterdir():
            if item.is_file() and item.suffix.lower() in {".mkv", ".iso"}:
                shutil.copy2(item, dst_samples / item.name)
    if evidence_dir.is_dir():
        shutil.copytree(evidence_dir, out / "samples" / "evidence")
    if (ROOT / "install.sh").is_file():
        shutil.copy2(ROOT / "install.sh", out / "install.sh")
    if (ROOT / "bin" / "dv_analyze").is_file():
        shutil.copy2(ROOT / "bin" / "dv_analyze", out / "dv_analyze")
    (out / ".assetsignore").write_text(f"{MARKER}\n**/.lock\n", encoding="utf-8")

    index = []
    for i, page in enumerate(order):
        template = jenv.get_template(page.meta.get("template", "page") + ".html")
        rendered = template.render(
            site=site_config,
            nav=nav,
            page=page,
            prev=order[i - 1] if i > 0 else None,
            next=order[i + 1] if i + 1 < len(order) else None,
            sha=sha,
            built=built,
            latest_tag=latest_tag,
            root="",
        )
        (out / page.url).write_text(rendered, encoding="utf-8")
        index.extend(page.sections)

    base_path = urlsplit(site_config["base_url"]).path or "/"
    not_found = Page(slug="404", source="", meta={"title": "Page not found", "description": "The page does not exist."})
    not_found.body = (
        '<p class="lede-sm">This page does not exist. It may have moved when the documentation was reorganized.</p>'
        f'<p><a class="button primary" href="{base_path}index.html">Go to the overview</a></p>'
    )
    (out / "404.html").write_text(
        jenv.get_template("page.html").render(
            site=site_config,
            nav=nav,
            page=not_found,
            prev=None,
            next=None,
            sha=sha,
            built=built,
            latest_tag=latest_tag,
            root=base_path,
        ),
        encoding="utf-8",
    )
    (out / "search.json").write_text(json.dumps(index, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    print(f"built {len(order)} pages into {out}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=ROOT / "_site", help="output directory (default: _site)")
    parser.add_argument(
        "--base-url",
        default=os.environ.get("DOCS_BASE_URL") or None,
        help="site address for 404 links (default: DOCS_BASE_URL or site.toml base_url)",
    )
    args = parser.parse_args()
    build(args.out.resolve(), base_url=args.base_url)


if __name__ == "__main__":
    main()
