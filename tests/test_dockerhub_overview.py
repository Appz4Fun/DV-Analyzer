"""Unit tests for scripts/sync_dockerhub_overview.py."""

from __future__ import annotations

import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import sync_dockerhub_overview as dh  # noqa: E402


class RenderOverviewTests(unittest.TestCase):
    def test_real_changelog_renders_within_dockerhub_limits(self) -> None:
        changelog = json.loads((ROOT / "site" / "data" / "changelog.json").read_text(encoding="utf-8"))
        self.assertLessEqual(len(dh.SHORT_DESCRIPTION.encode("utf-8")), 100)

        rendered = dh.render_overview(changelog)
        self.assertLessEqual(len(rendered.encode("utf-8")), dh.MAX_FULL_DESCRIPTION_BYTES)
        self.assertIn(dh.GITHUB_REPO_URL, rendered)
        self.assertIn(dh.CI_WORKFLOW_URL, rendered)
        self.assertIn(dh.DOCS_SITE_URL, rendered)
        self.assertIn("install.sh", rendered)
        self.assertIn("claude-opus-5-6", rendered)
        self.assertIn("2026-12-31", rendered)
        self.assertIn("2026-12-25", rendered)

    def test_many_entries_pack_into_earlier_builds_table_and_preserve_fences(self) -> None:
        entries = []
        for day in range(1, 21):
            bd = f"2026-12-{day:02d}"
            entries.append(
                {
                    "build_date": bd,
                    "built_at": f"{bd}T06:00:00Z",
                    "image_tag": f"{bd}-nightly",
                    "image_digest": f"sha256:{day:064x}",
                    "repo_commit": f"{day:040x}",
                    "ai_model": "claude-opus-5-6",
                    "ai_effort": "medium",
                    "tools": {
                        t: {"version": "1.0", "repo": r, "branch": "main", "commit": "a" * 40}
                        for t, r in [
                            ("bdinfo", "UniqProject/BDInfo"),
                            ("mediainfo", "MediaArea/MediaInfo"),
                            ("mediainfolib", "MediaArea/MediaInfoLib"),
                            ("zenlib", "MediaArea/ZenLib"),
                            ("ffmpeg", "FFmpeg/FFmpeg"),
                            ("dovi_tool", "quietvoid/dovi_tool"),
                        ]
                    },
                    "commit_counts": {"FFmpeg/FFmpeg": 25},
                    "summary_md": (
                        f"# DV-Analyzer Nightly: {bd}\n\n"
                        f"**Image:** `xbmc4lyfe/dv-analyzer:{bd}-nightly`\n\n"
                        "## Highlights\n"
                        "- " + ("Updated HEVC parser & Dolby Vision RPU handling. " * 25) + "\n\n"
                        "```sh\n# comment inside code block should stay untouched\ndv_analyze media/\n```\n"
                    ),
                }
            )

        rendered = dh.render_overview({"schema_version": 1, "entries": entries})
        self.assertLessEqual(len(rendered.encode("utf-8")), dh.MAX_FULL_DESCRIPTION_BYTES)
        self.assertIn("### 2026-12-20 (`2026-12-20-nightly`)", rendered)
        self.assertIn("### Earlier Nightly Builds", rendered)
        self.assertIn("`2026-12-01`", rendered)
        self.assertIn("#### Highlights", rendered)
        self.assertIn("# comment inside code block should stay untouched", rendered)


class PushDockerHubTests(unittest.TestCase):
    def test_push_logs_in_and_patches_repository(self) -> None:
        seen: list[dict[str, Any]] = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                seen.append({"method": "POST", "path": self.path, "body": body})
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"token": "jwt-test-token"}).encode("utf-8"))

            def do_PATCH(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                seen.append(
                    {
                        "method": "PATCH",
                        "path": self.path,
                        "auth": self.headers.get("Authorization"),
                        "body": body,
                    }
                )
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"last_updated": "2027-01-01T00:00:00Z"}).encode("utf-8"))

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            resp = dh.push_dockerhub_overview(
                repo="xbmc4lyfe/dv-analyzer",
                username="xbmc4lyfe",
                password="secret-token-value",
                description="Short desc",
                full_description="# Full markdown",
                hub_base_url=f"http://127.0.0.1:{server.server_port}",
            )
            self.assertEqual(resp["last_updated"], "2027-01-01T00:00:00Z")
            self.assertEqual(len(seen), 2)
            self.assertEqual(seen[0]["path"], "/v2/users/login/")
            self.assertEqual(seen[0]["body"], {"username": "xbmc4lyfe", "password": "secret-token-value"})
            self.assertEqual(seen[1]["path"], "/v2/repositories/xbmc4lyfe/dv-analyzer/")
            self.assertEqual(seen[1]["auth"], "JWT jwt-test-token")
            self.assertEqual(
                seen[1]["body"],
                {"description": "Short desc", "full_description": "# Full markdown"},
            )
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
