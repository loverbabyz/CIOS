"""Check archive retention and its deletion boundaries using disposable archives."""
import fcntl
import os
import plistlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from scripts import dist_artifacts as artifacts


class DistArtifactsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.dist = self.root / "dist"
        self.dist.mkdir()

    def desktop(self, version):
        target = self.dist / f"CIOS-desktop-{version}-macOS-arm64.zip"
        with ZipFile(target, "w") as archive:
            archive.writestr("CIOS.app/Contents/Info.plist", plistlib.dumps({
                "CFBundleIdentifier": "org.cios.workbench", "CFBundleShortVersionString": version}))
            archive.writestr("CIOS.app/Contents/Resources/sample", b"synthetic archive content")
        return target

    def kit(self, label, timestamp):
        target = self.dist / f"CIOS-local-macOS-arm64-{label}.zip"
        with ZipFile(target, "w") as archive:
            for name in ("manage.py", "scripts/build_local_kit.py", "SHA256SUMS"):
                archive.writestr("CIOS/" + name, b"")
        os.utime(target, (timestamp, timestamp))
        return target

    def test_retention_preview_and_repeat(self):
        latest = self.desktop("0.10.0")
        old = self.desktop("0.9.9")
        self.kit("older-scenario", 10)
        kit = self.kit("new-scenario", 20)
        partial = self.dist / ".cios-package-deadbeef.part"
        partial.touch()
        appdir = self.dist / "CIOS-darwin-arm64"
        appdir.mkdir()
        unknown = self.dist / "CIOS-local-macOS-arm64-unrelated.zip"
        with ZipFile(unknown, "w") as archive:
            archive.writestr("my-file", b"")
        link = self.dist / ".cios-package-12345678.part"
        link.symlink_to(self.root / "outside")
        before = set(self.dist.iterdir())
        artifacts.clean(self.dist, preview=True)
        self.assertEqual(set(self.dist.iterdir()), before)
        artifacts.clean(self.dist)
        artifacts.clean(self.dist)
        self.assertEqual(set(self.dist.iterdir()), {latest, kit, unknown, link, appdir})
        self.assertFalse(old.exists())

    def test_corrupt_winner_preserves_previous_archives(self):
        old = self.desktop("1.0.0")
        latest = self.desktop("1.1.0")
        data = latest.read_bytes()
        latest.write_bytes(data.replace(b"synthetic archive content", b"corrupted archive content"))
        with self.assertRaisesRegex(ValueError, "校验失败"):
            artifacts.clean(self.dist)
        self.assertTrue(old.exists())

    def test_rebuilding_an_older_kit_keeps_it_until_success(self):
        replacing = self.kit("previous", 10)
        self.kit("latest", 20)
        artifacts.clean(self.dist, replacing=replacing)
        self.assertTrue(replacing.exists())
        artifacts.clean(self.dist)
        self.assertFalse(replacing.exists())

    def test_custom_kit_names_require_builder_marker(self):
        self.kit("scenario", 10)
        newer = self.kit("custom", 20).rename(self.dist / "nightly.zip")
        preserved_copy = self.kit("archive", 30).rename(self.dist / "my-backup.zip")
        with ZipFile(newer, "a") as archive:
            archive.comment = artifacts.KIT_COMMENT
        artifacts.clean(self.dist)
        self.assertEqual(set(self.dist.iterdir()), {newer, preserved_copy})

    def test_output_lock_and_external_directory(self):
        with patch.object(artifacts, "DIST", self.dist):
            with artifacts.managed_output(self.root) as managed:
                self.assertFalse(managed)
            with artifacts.managed_output(self.dist) as managed:
                self.assertTrue(managed)
                fd = os.open(self.dist, os.O_RDONLY)
                try:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                finally:
                    os.close(fd)
            self.dist.rmdir()
            self.dist.symlink_to(self.root, target_is_directory=True)
            with artifacts.managed_output(self.dist) as managed:
                self.assertFalse(managed)
