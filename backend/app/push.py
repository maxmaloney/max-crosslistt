"""Apple Push Notifications (token-based auth, HTTP/2). Sends work even when the app is closed."""
from __future__ import annotations

import time
from typing import Any

import httpx
import jwt

from . import db
from .config import get_config

_jwt_cache: tuple[str, float] | None = None
_client: httpx.AsyncClient | None = None
sent_log: list[dict[str, Any]] = []  # last notifications, also returned by the API for in-app display


def configured() -> bool:
    c = get_config()
    return bool(c.apns_key_id and c.apns_team_id and c.apns_private_key)


def _auth_token() -> str:
    global _jwt_cache
    c = get_config()
    if _jwt_cache and _jwt_cache[1] > time.time():
        return _jwt_cache[0]
    key = c.apns_private_key.replace("\\n", "\n")
    token = jwt.encode({"iss": c.apns_team_id, "iat": int(time.time())}, key, algorithm="ES256",
                       headers={"kid": c.apns_key_id})
    _jwt_cache = (token, time.time() + 45 * 60)  # Apple accepts a token for up to an hour
    return token


async def notify(title: str, body: str, *, item_id: str | None = None, urgent: bool = False) -> None:
    """Push to every registered device. Always recorded in the event log, even if APNs is not set up."""
    db.log("notification", f"{title}: {body}", level="warning" if urgent else "info", item_id=item_id)
    sent_log.append({"title": title, "body": body, "item_id": item_id, "urgent": urgent, "ts": db.now()})
    del sent_log[:-100]
    if not configured():
        return
    global _client
    c = get_config()
    if _client is None:
        _client = httpx.AsyncClient(http2=True, timeout=10.0)
    host = "https://api.sandbox.push.apple.com" if c.apns_sandbox else "https://api.push.apple.com"
    payload = {"aps": {"alert": {"title": title, "body": body}, "sound": "default",
                       **({"interruption-level": "time-sensitive"} if urgent else {})},
               "item_id": item_id}
    for device in db.q("SELECT token FROM devices"):
        try:
            resp = await _client.post(f"{host}/3/device/{device['token']}", json=payload, headers={
                "authorization": f"bearer {_auth_token()}", "apns-topic": c.apns_bundle_id,
                "apns-push-type": "alert", "apns-priority": "10"})
            if resp.status_code == 410 or (resp.status_code == 400 and "BadDeviceToken" in resp.text):
                db.x("DELETE FROM devices WHERE token=?", (device["token"],))
            elif resp.status_code != 200:
                db.log("push", f"APNs {resp.status_code}: {resp.text[:200]}", level="error")
        except httpx.HTTPError as exc:
            db.log("push", f"APNs unreachable: {exc}", level="error")
