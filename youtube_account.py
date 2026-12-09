"""Independent, memory-only YouTube session for the desktop client."""
import asyncio
import base64
import hashlib
import hmac
import json
import os
import secrets
import socket
import tempfile
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode

import aiohttp
from aiohttp import web

from constants import WORKING_DIR

AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
CHANNELS = "https://www.googleapis.com/youtube/v3/channels"
SCOPE = "https://www.googleapis.com/auth/youtube.readonly"
SETUP_GUIDE = "https://developers.google.com/identity/protocols/oauth2/native-app"
CLIENT_REFERENCE = WORKING_DIR / "youtube-account.json"


class LoginError(Exception):
    """The exception argument is a translation key, never a provider response."""


@dataclass
class ChannelSession:
    title: str
    expires_at: float


def _read_small_json(path: Path):
    if not path.is_file():
        raise FileNotFoundError
    with path.open("rb") as file:
        payload = file.read(65_537)
    if len(payload) > 65_536:
        raise ValueError
    return json.loads(payload.decode("utf-8-sig"))


def read_client_file(path: Path) -> tuple[str, str]:
    try:
        config = _read_small_json(path)["installed"]
        client_id, client_secret = config["client_id"], config["client_secret"]
        if not all(isinstance(value, str) and value.strip() for value in (client_id, client_secret)):
            raise ValueError
    except (KeyError, OSError, ValueError, TypeError):
        raise LoginError("setup") from None
    return client_id, client_secret


def configured_client_file() -> Path | None:
    try:
        saved = _read_small_json(CLIENT_REFERENCE)["path"]
    except (KeyError, OSError, ValueError, TypeError):
        saved = None
    for candidate in (saved, os.getenv("DROPFORGE_YOUTUBE_CLIENT_FILE")):
        if not isinstance(candidate, str) or not candidate:
            continue
        try:
            path = Path(candidate).expanduser()
            if not path.is_absolute():
                continue
            read_client_file(path)
            return path
        except (LoginError, RuntimeError, ValueError):
            continue
    return None


def remember_client_file(path: Path) -> None:
    # Remember only the location. Do not copy OAuth credentials or store tokens.
    if not path.is_absolute():
        raise ValueError("Expected an absolute path")
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=CLIENT_REFERENCE.parent, delete=False,
            prefix=".youtube-account-", suffix=".tmp",
        ) as file:
            temp_path = Path(file.name)
            json.dump({"path": str(path)}, file)
        temp_path.replace(CLIENT_REFERENCE)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


async def connect(client_file: Path | None = None):
    path = client_file if client_file is not None else configured_client_file()
    if path is None:
        raise LoginError("setup")
    client_id, client_secret = read_client_file(path)

    loop = asyncio.get_running_loop()
    response = loop.create_future()
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")

    async def callback(request):
        supplied = request.query.get("state", "").encode()
        if response.done() or not hmac.compare_digest(supplied, state.encode()):
            return web.Response(status=400)
        response.set_result(request.query.copy())
        return web.Response(text="DropForge: return to the app / volte ao aplicativo.",
                            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})

    app = web.Application()
    app.router.add_get("/callback", callback)
    runner = web.AppRunner(app, access_log=None)
    with socket.socket() as sock:
        await runner.setup()
        try:
            sock.bind(("127.0.0.1", 0))
            redirect = f"http://127.0.0.1:{sock.getsockname()[1]}/callback"
            await web.SockSite(runner, sock).start()
            query = urlencode(dict(client_id=client_id, redirect_uri=redirect,
                                   response_type="code", scope=SCOPE, state=state,
                                   code_challenge=challenge, code_challenge_method="S256",
                                   prompt="select_account"))
            try:
                if not await asyncio.to_thread(webbrowser.open, f"{AUTHORIZE}?{query}"):
                    raise LoginError("browser")
                result = await asyncio.wait_for(response, 180)
            except asyncio.TimeoutError:
                raise LoginError("timeout") from None
        finally:
            await runner.cleanup()

    if result.get("error") or not result.get("code"):
        raise LoginError("denied")
    payload = dict(client_id=client_id, client_secret=client_secret,
                   code=result["code"], redirect_uri=redirect, code_verifier=verifier,
                   grant_type="authorization_code")
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20),
                                     cookie_jar=aiohttp.DummyCookieJar()) as session:
        async with session.post(TOKEN, data=payload, allow_redirects=False) as reply:
            reply.raise_for_status()
            grant = await reply.json()
        token = grant["access_token"]
        expires_at = loop.time() + int(grant["expires_in"])
        async with session.get(CHANNELS, params={"mine": "true", "part": "snippet"},
                               headers={"Authorization": f"Bearer {token}"},
                               allow_redirects=False) as reply:
            reply.raise_for_status()
            items = (await reply.json())["items"]
        if not items:
            raise LoginError("no_channel")
        # The token is only needed for the channel lookup, not by the UI.
        return ChannelSession(items[0]["snippet"]["title"], expires_at)
