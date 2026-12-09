import asyncio
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import dropforge_update as updater


def bundle(version, *, draft=False, preview=False):
    tag = f"dropforge-{version}"
    return {
        "tag_name": tag, "draft": draft, "prerelease": preview,
        "assets": [
            {
                "name": name,
                "size": size,
                "browser_download_url": f"{updater.RELEASES_URL}/download/{tag}/{name}",
            }
            for name, size in ((updater.ZIP_NAME, 4000), (updater.SHA_NAME, 88))
        ],
    }


def fake_pe(marker=240):
    body = bytearray(1024)
    body[:2] = b"MZ"
    body[0x3c:0x40] = (128).to_bytes(4, "little")
    body[128:132] = b"PE\0\0"
    body[-1] = marker
    return bytes(body)


class UpdateDiscoveryTests(unittest.TestCase):
    def test_only_newer_stable_public_numbered_release(self):
        rows = [bundle("2026.12.09"), bundle("2026.12.09.1"), bundle("2026.12.10", draft=True),
                bundle("2026.12.11", preview=True), bundle("2026.13.01"), {"tag_name": "monthly-2026-12"}]
        release = updater.pick_release(rows, "2026.12.09")
        self.assertEqual(release.version, "2026.12.09.1")
        self.assertIsNone(updater.pick_release(rows, "2026.12.09.1"))

    def test_only_exact_official_assets_are_accepted(self):
        row = bundle("2026.12.10")
        row["assets"][0]["browser_download_url"] = "https://example.org/DropForge-Windows.zip"
        with self.assertRaisesRegex(updater.UpdateError, "integrity"):
            updater.pick_release([row], "2026.12.09")
        self.assertFalse(updater._approved_url("https://github.com@evil.example/x", updater.DOWNLOAD_HOSTS))
        self.assertFalse(updater._approved_url("http://github.com/x", updater.DOWNLOAD_HOSTS))
        self.assertFalse(updater._approved_url("https://github.com:8080/x", updater.DOWNLOAD_HOSTS))
        self.assertTrue(updater._approved_url("https://release-assets.githubusercontent.com/x", updater.DOWNLOAD_HOSTS))

    def test_manifest_requires_exact_package_name_and_digest(self):
        digest = "a" * 64
        self.assertEqual(updater.checksum_from_manifest(f"{digest}  {updater.ZIP_NAME}\n".encode()), digest)
        with self.assertRaisesRegex(updater.UpdateError, "integrity"):
            updater.checksum_from_manifest(f"{digest}  Other.exe\n".encode())


class UpdateDownloadTests(unittest.IsolatedAsyncioTestCase):
    async def test_wrong_digest_leaves_current_binary_intact(self):
        class Client:
            async def __aenter__(self):
                return None

            async def __aexit__(self, *args):
                pass

        async def download(_, url, hosts, limit, path=None):
            if path is None:
                return (("a" * 64) + "  DropForge-Windows.zip\n").encode()
            path.write_bytes(b"not that zip")
            return 12

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / updater.APP_NAME
            target.write_bytes(fake_pe())
            release = updater.Release("dropforge-2026.12.10", "2026.12.10", 12)
            with patch.object(updater, "is_supported_install", return_value=True), patch.object(
                updater, "_client", return_value=Client()
            ), patch.object(updater, "_download", new=AsyncMock(side_effect=download)):
                with self.assertRaisesRegex(updater.UpdateError, "integrity"):
                    await updater.prepare_update(release, target)
            self.assertEqual(list(root.iterdir()), [target])
            self.assertEqual(target.read_bytes(), fake_pe())


class UpdateStagingTests(unittest.TestCase):
    def test_only_the_expected_executable_is_extracted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "payload.zip"
            output = root / "next.exe"
            with zipfile.ZipFile(archive, "w") as bundle_file:
                bundle_file.writestr("DropForge.exe", fake_pe())
                bundle_file.writestr("../../settings.json", "not extracted")
            digest = updater._extract_app(archive, output)
            self.assertEqual(output.read_bytes(), fake_pe())
            self.assertEqual(updater.sha256_of(output), digest)
            self.assertEqual(set(p.name for p in root.iterdir()), {"payload.zip", "next.exe"})

    def test_duplicate_or_unexpected_executable_does_not_install(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "payload.zip"
            with zipfile.ZipFile(archive, "w") as bundle_file:
                bundle_file.writestr("DropForge.exe", fake_pe())
                bundle_file.writestr("dropforge.exe", fake_pe())
            with self.assertRaisesRegex(updater.UpdateError, "integrity"):
                updater._extract_app(archive, root / "next.exe")

    def test_replacement_creates_backup_without_rewriting_user_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target, candidate, backup = (root / n for n in ("DropForge.exe", "next.exe", "before.bak"))
            settings = root / "settings.json"
            target.write_bytes(fake_pe(1))
            candidate.write_bytes(fake_pe(2))
            settings.write_text('{"theme":"saved"}', encoding="utf-8")
            updater._atomic_replace(target, candidate, backup, updater.sha256_of(target), updater.sha256_of(candidate))
            self.assertEqual(target.read_bytes(), fake_pe(2))
            self.assertEqual(backup.read_bytes(), fake_pe(1))
            self.assertEqual(settings.read_text(), '{"theme":"saved"}')
            updater._restore(target, backup, root)
            self.assertEqual(target.read_bytes(), fake_pe(1))

    def test_changed_binary_is_refused_before_a_backup_or_write(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target, candidate, backup = (root / n for n in ("DropForge.exe", "next.exe", "before.bak"))
            target.write_bytes(fake_pe(1))
            candidate.write_bytes(fake_pe(2))
            with self.assertRaisesRegex(updater.UpdateError, "integrity"):
                updater._atomic_replace(target, candidate, backup, "0" * 64, updater.sha256_of(candidate))
            self.assertEqual(target.read_bytes(), fake_pe(1))
            self.assertFalse(backup.exists())
