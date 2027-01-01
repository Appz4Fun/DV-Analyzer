"""Unit tests for the bin/dv_analyze host CLI wrapper."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
BIN_PATH = ROOT / "bin" / "dv_analyze"

_LOADER = importlib.machinery.SourceFileLoader("dv_analyze_cli", str(BIN_PATH))
_SPEC = importlib.util.spec_from_loader("dv_analyze_cli", _LOADER)
assert _SPEC is not None
dv_cli = importlib.util.module_from_spec(_SPEC)
assert _SPEC.loader is not None
_SPEC.loader.exec_module(dv_cli)


class ResolveMediaTargetTests(unittest.TestCase):
    def test_direct_files_and_bdmv_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            mkv = base / "movie.mkv"
            iso = base / "disc.iso"
            mkv.write_bytes(b"mkv")
            iso.write_bytes(b"iso")
            bdmv = base / "bdmv_release"
            (bdmv / "BDMV" / "PLAYLIST").mkdir(parents=True)

            t_mkv, k_mkv, disc_mkv = dv_cli.resolve_media_target(str(mkv))
            self.assertEqual((t_mkv, k_mkv, disc_mkv), (mkv, ".mkv", False))

            t_iso, k_iso, disc_iso = dv_cli.resolve_media_target(str(iso))
            self.assertEqual((t_iso, k_iso, disc_iso), (iso, ".iso", False))

            t_bdmv, k_bdmv, disc_bdmv = dv_cli.resolve_media_target(str(bdmv))
            self.assertEqual((t_bdmv, k_bdmv, disc_bdmv), (bdmv, "bdmv", False))

    def test_release_folder_prefers_iso_and_ignores_sample(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rel = Path(tmp).resolve() / "Movie.2024.UHD"
            rel.mkdir()
            (rel / "sample").mkdir()
            (rel / "sample" / "sample.mkv").write_bytes(b"x" * 2048)
            (rel / "Movie.2024.sample.mkv").write_bytes(b"x" * 4096)
            iso = rel / "Movie.2024.iso"
            iso.write_bytes(b"i" * 1024)

            target, kind, discovered = dv_cli.resolve_media_target(str(rel))
            self.assertEqual((target, kind, discovered), (iso, ".iso", True))

    def test_folder_with_only_sample_falls_back(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rel = Path(tmp).resolve() / "SampleOnly"
            rel.mkdir()
            sample_mkv = rel / "clip.sample.mkv"
            sample_mkv.write_bytes(b"s" * 512)

            target, kind, discovered = dv_cli.resolve_media_target(str(rel))
            self.assertEqual((target, kind, discovered), (sample_mkv, ".mkv", True))

    def test_nested_bdmv_folder_is_discovered(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "Collection"
            disc = root / "Disc1"
            (disc / "BDMV" / "PLAYLIST").mkdir(parents=True)
            stream = disc / "BDMV" / "STREAM"
            stream.mkdir(parents=True)
            (stream / "00001.m2ts").write_bytes(b"m" * 4096)
            (root / "extra.mkv").write_bytes(b"e" * 1024)

            target, kind, discovered = dv_cli.resolve_media_target(str(root))
            self.assertEqual((target, kind, discovered), (disc, "bdmv", True))

    def test_empty_folder_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                dv_cli.resolve_media_target(tmp)


class BuildDockerCmdTests(unittest.TestCase):
    def test_implicit_folder_defaults_to_stdout_and_injects_digest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp).resolve() / "Movie.2024" / "disc.iso"
            media.parent.mkdir()
            media.write_bytes(b"x")

            with mock.patch.object(
                dv_cli,
                "inspect_image_digest",
                return_value="sha256:abcdef1234567890",
            ):
                cmd = dv_cli.build_analyze_docker_cmd(media)

            self.assertEqual(
                cmd,
                [
                    "docker",
                    "run",
                    "--rm",
                    "-v",
                    f"{media.parent}:/data:ro",
                    "xbmc4lyfe/dv-analyzer:nightly",
                    "analyze",
                    "/data/disc.iso",
                    "--output-dir",
                    "/tmp/dv-out",
                    "--stdout",
                    "--image-digest",
                    "sha256:abcdef1234567890",
                ],
            )

    def test_explicit_output_dir_and_temp_dir_and_flags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            mkv = base / "media" / "movie.mkv"
            mkv.parent.mkdir()
            mkv.write_bytes(b"x")
            out_dir = base / "out"
            scratch = base / "scratch"

            cmd = dv_cli.build_analyze_docker_cmd(
                mkv,
                image="xbmc4lyfe/dv-analyzer:2026-12-31-nightly",
                output_dir=str(out_dir),
                temp_dir=str(scratch),
                platform="linux/amd64",
                sanitize_name="Movie.2024.mkv",
                verify_residuals=True,
                probe_mb=512,
                image_digest="sha256:999",
            )
            self.assertTrue(out_dir.is_dir())
            self.assertTrue(scratch.is_dir())
            self.assertEqual(
                cmd,
                [
                    "docker",
                    "run",
                    "--rm",
                    "--platform",
                    "linux/amd64",
                    "-v",
                    f"{mkv.parent}:/data:ro",
                    "-v",
                    f"{out_dir}:/out",
                    "-v",
                    f"{scratch}:/scratch",
                    "xbmc4lyfe/dv-analyzer:2026-12-31-nightly",
                    "analyze",
                    "/data/movie.mkv",
                    "--output-dir",
                    "/out",
                    "--temp-dir",
                    "/scratch",
                    "--sanitize-name",
                    "Movie.2024.mkv",
                    "--verify-residuals",
                    "--probe-mb",
                    "512",
                    "--image-digest",
                    "sha256:999",
                ],
            )
            self.assertNotIn("--stdout", cmd)

    def test_env_tmpdir_is_mounted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            mkv = base / "movie.mkv"
            mkv.write_bytes(b"x")
            scratch = base / "env_scratch"

            with (
                mock.patch.dict(os.environ, {"DV_ANALYZER_TMPDIR": str(scratch)}),
                mock.patch.object(dv_cli, "inspect_image_digest", return_value=None),
            ):
                cmd = dv_cli.build_analyze_docker_cmd(mkv)

            self.assertTrue(scratch.is_dir())
            self.assertIn(f"{scratch}:/scratch", cmd)
            self.assertIn("--temp-dir", cmd)
            self.assertIn("/scratch", cmd)


class DispatchTests(unittest.TestCase):
    def test_manifest_selftest_update_and_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rel = Path(tmp).resolve() / "Release"
            rel.mkdir()
            iso = rel / "movie.iso"
            iso.write_bytes(b"x" * 16)

            fake_ok = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
            with mock.patch.object(dv_cli.subprocess, "run", return_value=fake_ok) as m_run:
                self.assertEqual(dv_cli.main(["manifest"]), 0)
                self.assertEqual(dv_cli.main(["selftest"]), 0)
                self.assertEqual(dv_cli.main(["update"]), 0)

            invoked = [c.args[0] for c in m_run.call_args_list]
            self.assertIn(["docker", "run", "--rm", dv_cli.DEFAULT_IMAGE, "manifest"], invoked)
            self.assertIn(["docker", "run", "--rm", dv_cli.DEFAULT_IMAGE, "selftest"], invoked)
            self.assertIn(["docker", "pull", dv_cli.DEFAULT_IMAGE], invoked)

            stderr = io.StringIO()
            stdout = io.StringIO()
            with (
                mock.patch.object(dv_cli, "inspect_image_digest", return_value="sha256:dry"),
                mock.patch("sys.stderr", stderr),
                mock.patch("sys.stdout", stdout),
            ):
                rc = dv_cli.main([str(rel), "--verify-residuals", "--dry-run"])

            self.assertEqual(rc, 0)
            self.assertEqual(stdout.getvalue(), "")
            self.assertIn("[dv_analyze] Selected: movie.iso", stderr.getvalue())
            self.assertIn("docker run --rm", stderr.getvalue())
            self.assertIn("--verify-residuals", stderr.getvalue())
            self.assertIn("--stdout", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
