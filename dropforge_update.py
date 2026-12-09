"""Opt-in Windows updates from the official DropForge releases."""
from __future__ import annotations

import asyncio
import ctypes
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import aiohttp

OWNER_REPO = "lorderon34/DropForge"
RELEASES_URL = f"https://github.com/{OWNER_REPO}/releases"
API_URL = f"https://api.github.com/repos/{OWNER_REPO}/releases?per_page=30"
ZIP_NAME = "DropForge-Windows.zip"
SHA_NAME = "DropForge-SHA256.txt"
APP_NAME = "DropForge.exe"
WORKER_NAME = "DropForge-update.exe"
WORKER_FLAG = "--dropforge-apply-update"
STAGE_PREFIX = ".dropforge-update-"
BODY_LIMIT = 160 * 1024 * 1024
EXE_LIMIT = 160 * 1024 * 1024
API_LIMIT = 2 * 1024 * 1024
BLOCK = 65536
HEX = re.compile(r"[a-fA-F0-9]{64}\Z")
VERSION = re.compile(r"(20[0-9]{2})\.([0-9]{2})\.([0-9]{2})(?:\.([0-9]{1,3}))?\Z")
DOWNLOAD_HOSTS = frozenset({
    "github.com", "release-assets.githubusercontent.com",
    "objects.githubusercontent.com", "github-releases.githubusercontent.com",
})
HEADERS = {"User-Agent": "DropForge-Updater", "Accept": "application/vnd.github+json"}


class UpdateError(Exception):
    """Contains a UI status key, not data received from GitHub."""


@dataclass(frozen=True)
class Release:
    tag: str
    version: str
    size: int
    zip_digest: str | None = None

    def asset_url(self, name: str) -> str:
        return f"{RELEASES_URL}/download/{self.tag}/{name}"


def version_key(version: str) -> tuple[int, int, int, int] | None:
    if not isinstance(version, str) or not (m := VERSION.fullmatch(version)):
        return None
    y, mo, d, rev = (int(s or "0") for s in m.groups())
    try:
        date(y, mo, d)
    except ValueError:
        return None
    return y, mo, d, rev


def pick_release(entries: list, installed: str) -> Release | None:
    current = version_key(installed)
    if current is None:
        raise UpdateError("unsupported")
    if not isinstance(entries, list):
        raise UpdateError("network")
    found: list[tuple[tuple[int, int, int, int], Release]] = []
    saw_numbered = False
    for row in entries:
        if not isinstance(row, dict) or row.get("draft") is not False or row.get("prerelease") is not False:
            continue
        tag = row.get("tag_name", "")
        if not isinstance(tag, str) or not tag.startswith("dropforge-"):
            continue
        version = tag[len("dropforge-"):]
        number = version_key(version)
        if number is None:
            continue
        saw_numbered = True
        if number <= current:
            continue
        assets = row.get("assets", [])
        if not isinstance(assets, list):
            raise UpdateError("integrity")
        expected = (ZIP_NAME, SHA_NAME)
        selected = {}
        for asset in assets:
            if not isinstance(asset, dict):
                continue
            name = asset.get("name")
            if name not in expected:
                continue
            if name in selected or asset.get("browser_download_url") != f"{RELEASES_URL}/download/{tag}/{name}":
                raise UpdateError("integrity")
            selected[name] = asset
        if set(selected) != set(expected):
            continue
        size = selected[ZIP_NAME].get("size")
        if type(size) is not int or not 1 <= size <= BODY_LIMIT:
            raise UpdateError("integrity")
        manifest_size = selected[SHA_NAME].get("size")
        if type(manifest_size) is not int or not 1 <= manifest_size <= 4096:
            raise UpdateError("integrity")
        digest = selected[ZIP_NAME].get("digest")
        if digest is not None:
            if not isinstance(digest, str) or not digest.startswith("sha256:") or not HEX.fullmatch(digest[7:]):
                raise UpdateError("integrity")
            digest = digest[7:].lower()
        found.append((number, Release(tag, version, size, digest)))
    if not saw_numbered:
        raise UpdateError("unsupported")
    return max(found, key=lambda item: item[0])[1] if found else None


def checksum_from_manifest(data: bytes) -> str:
    match = re.fullmatch(rb"([0-9a-fA-F]{64})[ \t]+\*?DropForge-Windows\.zip\r?\n?", data)
    if not match:
        raise UpdateError("integrity")
    return match[1].decode("ascii").lower()


def _approved_url(url: str, hosts: frozenset[str]) -> bool:
    try:
        parsed = urlsplit(url)
        return (parsed.scheme == "https" and parsed.hostname in hosts
                and parsed.username is None and parsed.password is None
                and parsed.port in (None, 443) and not parsed.fragment)
    except ValueError:
        return False


async def _download(session, url, hosts, limit, path=None):
    for _ in range(5):
        if not _approved_url(url, hosts):
            raise UpdateError("integrity")
        async with session.get(url, allow_redirects=False) as reply:
            if reply.status in (301, 302, 303, 307, 308):
                dest = reply.headers.get("Location")
                if not dest:
                    raise UpdateError("network")
                url = urljoin(url, dest)
                continue
            if reply.status != 200:
                raise UpdateError("network")
            if reply.content_length is not None and reply.content_length > limit:
                raise UpdateError("integrity")
            length = 0
            if path is None:
                content = bytearray()
                async for chunk in reply.content.iter_chunked(BLOCK):
                    length += len(chunk)
                    if length > limit:
                        raise UpdateError("integrity")
                    content.extend(chunk)
                return bytes(content)
            with path.open("xb") as output:
                async for chunk in reply.content.iter_chunked(BLOCK):
                    length += len(chunk)
                    if length > limit:
                        raise UpdateError("integrity")
                    output.write(chunk)
            return length
    raise UpdateError("network")


def _client(total):
    return aiohttp.ClientSession(
        headers=HEADERS, timeout=aiohttp.ClientTimeout(total=total, sock_connect=12, sock_read=20),
        cookie_jar=aiohttp.DummyCookieJar(), trust_env=False,
    )


async def check_update(installed: str) -> Release | None:
    try:
        async with _client(25) as session:
            data = await _download(session, API_URL, frozenset({"api.github.com"}), API_LIMIT)
        return pick_release(json.loads(data), installed)
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, UnicodeError):
        raise UpdateError("network") from None


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(BLOCK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _regular(path: Path, directory: bool = False) -> None:
    metadata = path.lstat()
    valid = stat.S_ISDIR(metadata.st_mode) if directory else stat.S_ISREG(metadata.st_mode)
    is_reparse = getattr(metadata, "st_file_attributes", 0) & 0x400
    if not valid or is_reparse:
        raise UpdateError("integrity")


def is_supported_install() -> bool:
    return bool(sys.platform == "win32" and getattr(sys, "frozen", False)
                and Path(sys.executable).name.casefold() == APP_NAME.casefold())


def _extract_app(archive: Path, output: Path) -> str:
    try:
        with zipfile.ZipFile(archive) as package:
            matches = [item for item in package.infolist() if item.filename.casefold() == APP_NAME.casefold()]
            if len(matches) != 1:
                raise UpdateError("integrity")
            item = matches[0]
            mode = (item.external_attr >> 16) & 0o170000
            if (item.filename != APP_NAME or item.is_dir() or mode not in (0, stat.S_IFREG)
                    or not 1024 <= item.file_size <= EXE_LIMIT):
                raise UpdateError("integrity")
            output_hash = hashlib.sha256()
            actual = 0
            with package.open(item) as stream, output.open("xb") as destination:
                for chunk in iter(lambda: stream.read(BLOCK), b""):
                    actual += len(chunk)
                    if actual > item.file_size:
                        raise UpdateError("integrity")
                    output_hash.update(chunk)
                    destination.write(chunk)
            if actual != item.file_size:
                raise UpdateError("integrity")
            with output.open("rb") as file:
                if file.read(2) != b"MZ":
                    raise UpdateError("integrity")
                file.seek(0x3C)
                offset = int.from_bytes(file.read(4), "little")
                if not 64 <= offset <= actual - 4:
                    raise UpdateError("integrity")
                file.seek(offset)
                if file.read(4) != b"PE\0\0":
                    raise UpdateError("integrity")
            return output_hash.hexdigest()
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, ValueError):
        raise UpdateError("integrity") from None


async def prepare_update(release: Release, target: Path | None = None) -> Path:
    target = Path(sys.executable) if target is None else target
    if not is_supported_install() or target.name.casefold() != APP_NAME.casefold():
        raise UpdateError("unsupported")
    if version_key(release.version) is None or release.tag != f"dropforge-{release.version}":
        raise UpdateError("integrity")
    stage = None
    try:
        _regular(target)
        _regular(target.parent, directory=True)
        stage = Path(tempfile.mkdtemp(prefix=STAGE_PREFIX, dir=target.parent))
        archive = stage / ZIP_NAME
        async with _client(240) as session:
            manifest = await _download(session, release.asset_url(SHA_NAME), DOWNLOAD_HOSTS, 4096)
            expected = checksum_from_manifest(manifest)
            if release.zip_digest and expected != release.zip_digest:
                raise UpdateError("integrity")
            size = await _download(session, release.asset_url(ZIP_NAME), DOWNLOAD_HOSTS, release.size, archive)
        if size != release.size or await asyncio.to_thread(sha256_of, archive) != expected:
            raise UpdateError("integrity")
        candidate = stage / "next.exe"
        exe_hash = await asyncio.to_thread(_extract_app, archive, candidate)
        archive.unlink()
        old_hash = await asyncio.to_thread(sha256_of, target)
        helper = stage / WORKER_NAME
        shutil.copyfile(target, helper)
        if await asyncio.to_thread(sha256_of, helper) != old_hash:
            raise UpdateError("integrity")
        manifest = {"old": old_hash, "new": exe_hash, "pid": os.getpid()}
        (stage / "manifest.json").write_text(json.dumps(manifest), encoding="ascii")
        return stage
    except BaseException as exc:
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)
        if isinstance(exc, (aiohttp.ClientError, asyncio.TimeoutError)):
            raise UpdateError("network") from None
        if isinstance(exc, OSError):
            raise UpdateError("install_failed") from None
        raise


def _restart_env(finished_stage: str | None = None):
    env = os.environ.copy()
    # The helper/restarted app needs its own PyInstaller onefile extraction.
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    env.pop("DROPFORGE_FINISHED_UPDATE", None)
    if finished_stage is not None:
        env["DROPFORGE_FINISHED_UPDATE"] = finished_stage
    return env


def cleanup_finished_update() -> None:
    name = os.environ.pop("DROPFORGE_FINISHED_UPDATE", "")
    if not is_supported_install() or not re.fullmatch(r"\.dropforge-update-[a-z0-9_]{8}", name):
        return
    stage = Path(sys.executable).parent / name
    try:
        _regular(stage, directory=True)
        # Never recursively delete anything during app startup.
        for child in ("manifest.json", WORKER_NAME):
            path = stage / child
            if path.exists():
                _regular(path)
                path.unlink()
        stage.rmdir()
    except (OSError, UpdateError):
        pass


def start_installer(stage: Path, portuguese: bool = False) -> None:
    helper = stage / WORKER_NAME
    _regular(helper)
    try:
        subprocess.Popen(
            [str(helper), WORKER_FLAG, "pt" if portuguese else "en"],
            cwd=stage.parent, env=_restart_env(), close_fds=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        raise UpdateError("install_failed") from None


def _wait_for_parent(pid: int, timeout_ms: int = 90_000):
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE only
    if not handle:
        if ctypes.get_last_error() == 87:  # ERROR_INVALID_PARAMETER: process already gone
            return
        raise UpdateError("install_failed")
    try:
        if kernel.WaitForSingleObject(handle, timeout_ms) != 0:
            raise UpdateError("install_failed")
    finally:
        kernel.CloseHandle(handle)


def _atomic_replace(target: Path, candidate: Path, backup: Path, old_hash: str, new_hash: str):
    _regular(target)
    _regular(candidate)
    if sha256_of(target) != old_hash or sha256_of(candidate) != new_hash:
        raise UpdateError("integrity")
    with target.open("rb") as original, backup.open("xb") as saved:
        shutil.copyfileobj(original, saved, BLOCK)
    if sha256_of(backup) != old_hash:
        raise UpdateError("integrity")
    deadline = time.monotonic() + 15
    while True:
        try:
            os.replace(candidate, target)
            break
        except PermissionError:
            # PyInstaller's bootloader can retain the old file just after the UI exits.
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.4)
    if sha256_of(target) != new_hash:
        _restore(target, backup, candidate.parent)
        raise UpdateError("integrity")


def _restore(target: Path, backup: Path, stage: Path) -> None:
    restore = stage / "restore.exe"
    with backup.open("rb") as src, restore.open("xb") as dst:
        shutil.copyfileobj(src, dst, BLOCK)
    os.replace(restore, target)


def _worker_manifest(stage: Path):
    if not re.fullmatch(r"\.dropforge-update-[a-z0-9_]{8}", stage.name):
        raise UpdateError("integrity")
    for path in (stage, stage.parent):
        _regular(path, directory=True)
    path = stage / "manifest.json"
    _regular(path)
    with path.open("rb") as source:
        data = source.read(2049)
    if len(data) > 2048:
        raise UpdateError("integrity")
    payload = json.loads(data)
    if not isinstance(payload, dict) or set(payload) != {"old", "new", "pid"}:
        raise UpdateError("integrity")
    if any(not isinstance(payload[key], str) or not HEX.fullmatch(payload[key]) for key in ("old", "new")):
        raise UpdateError("integrity")
    if type(payload["pid"]) is not int or not 1 <= payload["pid"] <= 0xffffffff:
        raise UpdateError("integrity")
    return payload


def run_installer(portuguese: bool) -> int:
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return 1
    helper = Path(sys.executable)
    stage = helper.parent
    target = stage.parent / APP_NAME
    try:
        if helper.name != WORKER_NAME:
            return 1
        _regular(helper)
        payload = _worker_manifest(stage)
        if sha256_of(helper) != payload["old"]:
            raise UpdateError("integrity")
        _wait_for_parent(payload["pid"])
        backup = target.with_name(f"{APP_NAME}.before-{stage.name[len(STAGE_PREFIX):]}.bak")
        _atomic_replace(target, stage / "next.exe", backup, payload["old"], payload["new"])
        try:
            subprocess.Popen([str(target)], cwd=target.parent, env=_restart_env(stage.name), close_fds=True)
        except OSError:
            _restore(target, backup, stage)
            subprocess.Popen([str(target)], cwd=target.parent, env=_restart_env(), close_fds=True)
            raise
        return 0
    except (OSError, ValueError, TypeError, UpdateError):
        title = "Atualização do DropForge" if portuguese else "DropForge update"
        text = ("Não foi possível instalar a atualização. Abra o DropForge e tente novamente."
                if portuguese else "Could not install the update. Open DropForge and try again.")
        ctypes.windll.user32.MessageBoxW(None, text, title, 0x10)
        return 1
