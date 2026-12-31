"""Unit tests for manifest parsing, AI changelog generation, and site build."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "site"))

import generate_manifest  # noqa: E402
import resolve_upstream  # noqa: E402
import update_changelog  # noqa: E402


class ManifestTests(unittest.TestCase):
    def test_parse_ffmpeg_version_extracts_version_token(self) -> None:
        self.assertEqual(
            generate_manifest._parse_ffmpeg_version("ffmpeg version N-12345-gabcdef Copyright (c) 2000-2026"),
            "N-12345-gabcdef",
        )
        self.assertEqual(
            generate_manifest._parse_ffmpeg_version("ffprobe version git-2026-12-31-76128e4 Copyright"),
            "git-2026-12-31-76128e4",
        )


class ResolveUpstreamTests(unittest.TestCase):
    def test_resolve_all_passes_cutoff_iso(self) -> None:
        calls: list[tuple[str, str, str]] = []

        def fake_gh(repo: str, branch: str, cutoff_iso: str, token: str | None) -> str:
            calls.append((repo, branch, cutoff_iso))
            return f"deadbeef_{repo.split('/')[-1]}"

        with mock.patch.object(resolve_upstream, "_resolve_via_github", side_effect=fake_gh):
            out = resolve_upstream.resolve_all(
                build_date="2026-12-25",
                cutoff_iso="2026-12-25T06:00:00Z",
                token="t",
            )
        self.assertEqual(out["date_tag"], "2026-12-25-nightly")
        self.assertEqual(out["build_timestamp"], "2026-12-25T06:00:00Z")
        self.assertEqual(len(calls), 6)
        self.assertTrue(all(c[2] == "2026-12-25T06:00:00Z" for c in calls))


class UpdateChangelogTests(unittest.TestCase):
    def test_update_changelog_uses_claude_opus_5_6_medium_and_filters_thinking(self) -> None:
        captured: dict[str, object] = {}

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                captured["body"] = json.loads(self.rfile.read(length).decode("utf-8"))
                captured["api_key"] = self.headers.get("x-api-key")
                resp = json.dumps({
                    "id": "msg_1",
                    "type": "message",
                    "role": "assistant",
                    "stop_reason": "end_turn",
                    "content": [
                        {"type": "thinking", "thinking": "internal thoughts"},
                        {"type": "text", "text": "- **FFmpeg**: Updated HEVC parser.\n- **MediaInfo**: Improved JOC parsing."},
                    ],
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(resp)

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                changelog_path = tmp_path / "changelog.json"
                changelog_path.write_text(json.dumps({
                    "schema_version": 1,
                    "entries": [
                        {
                            "build_date": "2026-12-25",
                            "built_at": "2026-12-25T06:00:00Z",
                            "cutoff_iso": "2026-12-25T06:00:00Z",
                            "image_tag": "2026-12-25-nightly",
                            "updated_nightly_tag": False,
                            "image_digest": "sha256:aaa",
                            "repo_commit": "0000000",
                            "tools": {
                                t: {"commit": f"old_{t}", "repo": "o/r", "branch": "main", "version": "1"}
                                for t, _, _ in update_changelog.UPSTREAM_ORDER
                            },
                            "commit_counts": {},
                            "commits_by_repo": {},
                            "ai_model": "claude-opus-5-6",
                            "ai_effort": "medium",
                            "summary_md": "Baseline",
                        }
                    ],
                }), encoding="utf-8")

                manifest = {
                    "schema_version": 1,
                    "image": "xbmc4lyfe/dv-analyzer",
                    "image_tag": "2026-12-26-nightly",
                    "built_at": "2026-12-26T06:00:00Z",
                    "tools": {
                        t: {"commit": f"new_{t}", "repo": r, "branch": b, "version": "2"}
                        for t, r, b in update_changelog.UPSTREAM_ORDER
                    },
                }

                with (
                    mock.patch.object(
                        update_changelog,
                        "_fetch_upstream_commits",
                        return_value=[{"sha": "1234567890abcdef", "date": "2026-12-26T01:00:00Z", "author": "dev", "subject": "Fix parser"}],
                    ),
                    mock.patch.object(update_changelog, "_local_git_commits", return_value=[]),
                ):
                    entry = update_changelog.update_changelog(
                        changelog_path=changelog_path,
                        manifest=manifest,
                        build_date="2026-12-26",
                        cutoff_iso="2026-12-26T06:00:00Z",
                        image_tag="2026-12-26-nightly",
                        image_digest="sha256:bbb",
                        updated_nightly_tag=False,
                        repo_commit="1111111",
                        repo_root=tmp_path,
                        github_token="ghp_test",
                        anthropic_api_key="sk-ant-test",
                        anthropic_url=f"http://127.0.0.1:{server.server_port}/v1/messages",
                    )

                self.assertEqual(captured["api_key"], "sk-ant-test")
                req_body = captured["body"]
                assert isinstance(req_body, dict)
                self.assertEqual(req_body["model"], "claude-opus-5-6")
                self.assertEqual(req_body["output_config"], {"effort": "medium"})
                self.assertNotIn("internal thoughts", entry["summary_md"])
                self.assertIn("Updated HEVC parser", entry["summary_md"])

                saved = json.loads(changelog_path.read_text(encoding="utf-8"))
                self.assertEqual([e["build_date"] for e in saved["entries"]], ["2026-12-26", "2026-12-25"])
        finally:
            server.shutdown()
            server.server_close()


class SiteBuildTests(unittest.TestCase):
    def test_site_builds_and_checks_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "site"
            env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
            subprocess.run(
                [sys.executable, str(ROOT / "site" / "build.py"), "--out", str(out_dir)],
                check=True,
                env=env,
            )
            subprocess.run(
                [sys.executable, str(ROOT / "site" / "check.py"), str(out_dir)],
                check=True,
                env=env,
            )
            self.assertTrue((out_dir / "changelog.html").exists())
            self.assertTrue((out_dir / "samples" / "dv-p7-fel-sample.iso").exists())


if __name__ == "__main__":
    unittest.main()
