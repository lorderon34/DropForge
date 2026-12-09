
"""Local Twitch account profiles for one DropForge installation.

The legacy account keeps its files exactly where they were. Additional
profiles are opened only on a clean app restart under the installation lock.
The index contains labels, identifiers and the active choice, not credentials.
"""
from __future__ import annotations

import errno
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unicodedata
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Mapping, Sequence


DEFAULT_PROFILE_ID = "default"
PROFILE_DIR_NAME = ".dropforge-accounts"
INDEX_NAME = "profiles.json"
MAX_PROFILES = 20
MAX_INDEX_SIZE = 32 * 1024
_ID = re.compile(r"[0-9a-f]{32}\Z", re.ASCII)


class AccountProfilesError(Exception):
    """A user-facing, stable error key for the profile picker."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class AccountProfile:
    profile_id: str
    label: str


DEFAULT_ACCOUNT = AccountProfile(DEFAULT_PROFILE_ID, "Default")


def _safe_path(path: Path, *, folder: bool) -> bool:
    """Whether a path exists; reject links, reparse points and unexpected types."""
    try:
        entry = path.lstat()
    except FileNotFoundError:
        return False
    if (
        not (stat.S_ISDIR if folder else stat.S_ISREG)(entry.st_mode)
        or getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise AccountProfilesError("storage")
    return True


def _ensure_directory(path: Path) -> None:
    if not _safe_path(path, folder=True):
        path.mkdir()
        if not _safe_path(path, folder=True):
            raise AccountProfilesError("storage")


def _check_profile_files(directory: Path) -> None:
    # A profile must not accidentally read a linked legacy cookie jar or
    # history. Default/legacy paths remain unmodified for compatibility.
    for name in (
        "cookies.jar", "settings.json", "drop-history.json", "log.txt",
        "dump.dat", "game-profiles.json",
    ):
        _safe_path(directory / name, folder=False)


def _write_json(path: Path, record: dict) -> None:
    _safe_path(path, folder=False)
    pointer = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=path.parent,
            prefix=".account-write-", suffix=".tmp", delete=False,
        ) as temp:
            pointer = Path(temp.name)
            json.dump(record, temp, ensure_ascii=False, indent=2)
            temp.write("\n")
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(pointer, path)
    finally:
        if pointer is not None:
            try:
                pointer.unlink(missing_ok=True)
            except OSError:
                pass


def _clean_label(label: object) -> str:
    if not isinstance(label, str):
        raise AccountProfilesError("invalid_name")
    label = unicodedata.normalize("NFC", label.strip())
    if not 1 <= len(label) <= 40 or not label.isprintable():
        raise AccountProfilesError("invalid_name")
    return label


def _seed_preferences(preferences: Mapping[str, object] | None) -> dict:
    if not preferences:
        return {}
    out = {}
    for key in ("dark_mode", "autostart_tray", "tray_notifications"):
        val = preferences.get(key)
        if type(val) is bool:
            out[key] = val
    language = preferences.get("language")
    if isinstance(language, str) and 1 <= len(language) <= 40 and language.isprintable():
        out["language"] = language
    close = preferences.get("close_behavior")
    if isinstance(close, str) and close in {"ask", "tray", "quit"}:
        out["close_behavior"] = close
    return out


class AccountProfiles:
    """One in-process store, accessed after acquiring the installation lock."""

    def __init__(self, install_dir: Path) -> None:
        self.install_dir = install_dir.resolve()
        self.root = self.install_dir / PROFILE_DIR_NAME
        self.index = self.root / INDEX_NAME
        self._profiles: tuple[AccountProfile, ...] = (DEFAULT_ACCOUNT,)
        self._active = DEFAULT_ACCOUNT
        self._pending: AccountProfile | None = None
        try:
            self._load_index()
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            raise AccountProfilesError("storage") from exc

    @property
    def profiles(self) -> tuple[AccountProfile, ...]:
        return self._profiles

    @property
    def active(self) -> AccountProfile:
        return self._active

    @property
    def pending(self) -> AccountProfile | None:
        return self._pending

    def _load_index(self) -> None:
        if not _safe_path(self.root, folder=True) or not _safe_path(self.index, folder=False):
            return
        with self.index.open("rb") as f:
            raw = f.read(MAX_INDEX_SIZE + 1)
        if len(raw) > MAX_INDEX_SIZE:
            raise ValueError("oversized profile index")
        payload = json.loads(raw)
        if (
            not isinstance(payload, dict)
            or set(payload) != {"format", "active", "profiles"}
            or type(payload["format"]) is not int
            or payload["format"] != 1
            or not isinstance(payload["active"], str)
            or not isinstance(payload["profiles"], list)
            or len(payload["profiles"]) >= MAX_PROFILES
        ):
            raise ValueError("invalid profile index")
        seen_ids: set[str] = {DEFAULT_PROFILE_ID}
        seen_names: set[str] = {DEFAULT_ACCOUNT.label.casefold()}
        profiles = [DEFAULT_ACCOUNT]
        for row in payload["profiles"]:
            if not isinstance(row, dict) or set(row) != {"id", "label"}:
                raise ValueError("invalid profile")
            profile_id = row["id"]
            try:
                name = _clean_label(row["label"])
            except AccountProfilesError as exc:
                raise ValueError("invalid profile label") from exc
            if (
                not isinstance(profile_id, str)
                or not _ID.fullmatch(profile_id)
                or profile_id in seen_ids
                or name.casefold() in seen_names
            ):
                raise ValueError("invalid profile identifier")
            seen_ids.add(profile_id)
            seen_names.add(name.casefold())
            profiles.append(AccountProfile(profile_id, name))
        active = next((profile for profile in profiles if profile.profile_id == payload["active"]), None)
        if active is None:
            raise ValueError("unknown active profile")
        self._profiles = tuple(profiles)
        self._active = active

    def _write_index(self, profiles: tuple[AccountProfile, ...], active: AccountProfile) -> None:
        _ensure_directory(self.root)
        _write_json(self.index, {
            "format": 1,
            "active": active.profile_id,
            "profiles": [
                {"id": profile.profile_id, "label": profile.label}
                for profile in profiles if profile.profile_id != DEFAULT_PROFILE_ID
            ],
        })

    def active_data_directory(self) -> Path:
        try:
            if self._active.profile_id == DEFAULT_PROFILE_ID:
                return self.install_dir
            _ensure_directory(self.root)
            profile_dir = self.root / self._active.profile_id
            _ensure_directory(profile_dir)
            _check_profile_files(profile_dir)
            return profile_dir
        except OSError as exc:
            raise AccountProfilesError("storage") from exc

    def add(
        self, label: str, *, preferences: Mapping[str, object] | None = None,
    ) -> AccountProfile:
        label = _clean_label(label)
        if any(label.casefold() == profile.label.casefold() for profile in self._profiles):
            raise AccountProfilesError("duplicate_name")
        if len(self._profiles) >= MAX_PROFILES:
            raise AccountProfilesError("limit")
        profile = AccountProfile(uuid.uuid4().hex, label)
        folder = self.root / profile.profile_id
        created = False
        seeded = False
        try:
            _ensure_directory(self.root)
            folder.mkdir()  # exclusive: do not reuse an existing directory or link
            created = True
            appearance = _seed_preferences(preferences)
            if appearance:
                _write_json(folder / "settings.json", appearance)
                seeded = True
            profiles = (*self._profiles, profile)
            self._write_index(profiles, self._active)
        except (OSError, AccountProfilesError) as exc:
            if created:
                try:
                    if seeded:
                        (folder / "settings.json").unlink()
                    folder.rmdir()
                except OSError:
                    pass
            raise AccountProfilesError("storage") from exc
        self._profiles = profiles
        return profile

    def request_switch(self, profile_id: str) -> bool:
        """Stage a switch; the active selection on disk must not change yet."""
        selected = next((p for p in self._profiles if p.profile_id == profile_id), None)
        if selected is None:
            raise AccountProfilesError("invalid_profile")
        if selected == self._active:
            return False
        if self._pending is not None:
            return False
        try:
            if selected.profile_id != DEFAULT_PROFILE_ID:
                _ensure_directory(self.root)
                directory = self.root / selected.profile_id
                _ensure_directory(directory)
                _check_profile_files(directory)
        except OSError as exc:
            raise AccountProfilesError("storage") from exc
        self._pending = selected
        return True

    def commit_switch(self) -> bool:
        """Persists only after the old account has shut down and saved."""
        selected = self._pending
        if selected is None:
            return False
        try:
            self._write_index(self._profiles, selected)
        except OSError as exc:
            raise AccountProfilesError("storage") from exc
        self._active = selected
        self._pending = None
        return True


_current_store: AccountProfiles | None = None


def get_account_profiles() -> AccountProfiles | None:
    return _current_store


def initialize_account_profiles(install_dir: Path) -> AccountProfiles:
    global _current_store
    _current_store = AccountProfiles(install_dir)
    return _current_store


def acquire_install_lock(path: Path) -> BinaryIO | None:
    """Use the same installation-wide lock as older DropForge versions."""
    _safe_path(path, folder=False)
    file = path.open("a+b")
    try:
        if sys.platform == "win32":
            import msvcrt

            # Legacy DropForge wrote its three-byte UTF-8 marker and locked
            # three bytes from the current offset. Use the same region without
            # truncating or writing to an in-use installation lock file.
            file.seek(3)
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 3)
        else:
            import fcntl

            fcntl.lockf(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        file.close()
        if exc.errno not in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
            raise
        return None
    return file


def restart_for_profile(
    app_path: Path, args: Sequence[str], *, packaged: bool,
) -> None:
    """Start the same app only after its old installation lock was released."""
    command = [str(app_path)] if packaged else [sys.executable, str(app_path)]
    # A manually selected account should be visible even when normal startup
    # is configured to minimize, and must not inherit a debug capture request.
    command.extend(arg for arg in args if arg not in {"--tray", "--dump"})
    env = os.environ.copy()
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    env.pop("DROPFORGE_FINISHED_UPDATE", None)
    try:
        subprocess.Popen(command, cwd=app_path.parent, env=env, close_fds=True)
    except OSError as exc:
        raise AccountProfilesError("storage") from exc
