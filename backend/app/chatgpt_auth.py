"""Sign in with ChatGPT: run the app's AI requests on the user's ChatGPT plan instead of an API key.

Follows OpenAI's documented "ChatGPT plan usage" flow for self-hosted servers
(developers.openai.com/siwc): the browser sign-in happens on the user's own computer
(tools/chatgpt_signin.py), the resulting credentials are sent to this server once, and the
server then owns every later token refresh. Tokens are encrypted at rest like marketplace tokens.
"""
from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any

from . import db
from .marketplaces.base import MarketplaceError, request

AUTHORIZE_URL = "https://auth.openai.com/api/accounts/authorize"
TOKEN_URL = "https://auth.openai.com/api/accounts/oauth/token"
DISCOVERY_URL = "https://auth.openai.com/.well-known/openid-configuration"
RESOURCE = "https://api.openai.com/v1"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
ACCOUNT = "chatgpt"
# Refresh errors that mean the session is gone and the user has to sign in again.
DEAD_SESSION = {"invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired",
                "refresh_token_invalidated", "refresh_token_reused"}

_lock = asyncio.Lock()  # refresh tokens rotate, so two refreshes must never race


class SignInRequired(Exception):
    pass


def host_id() -> str:
    """This server's own stable host identifier (never the one from the computer used to sign in)."""
    value = db.kv_get("chatgpt_host_id")
    if not value:
        value = f"urn:uuid:{uuid.uuid4()}"
        db.kv_set("chatgpt_host_id", value)
    return value


def session() -> dict[str, Any] | None:
    return db.account_get(ACCOUNT)


def signed_in() -> bool:
    s = session()
    return bool(s and not s.get("needs_sign_in"))


def status() -> dict[str, Any]:
    s = session()
    if not s:
        return {"signed_in": False, "needs_sign_in": False, "email": None, "signed_in_at": None}
    return {"signed_in": not s.get("needs_sign_in"), "needs_sign_in": bool(s.get("needs_sign_in")),
            "email": s.get("email"), "signed_in_at": s.get("signed_in_at")}


def import_session(record: dict[str, Any]) -> dict[str, Any]:
    """Store credentials produced by the sign-in helper."""
    client_id = str(record.get("client_id") or "")
    scopes = record.get("scopes") or str(record.get("scope") or "").split()
    if not client_id or client_id == "dynamic_agent_client":
        raise ValueError("The sign-in did not return an issued client ID. Run the sign-in helper again.")
    if not record.get("access_token") or not record.get("refresh_token"):
        raise ValueError("The sign-in record is missing its tokens.")
    if PLAN_SCOPE not in scopes:
        raise ValueError("ChatGPT plan usage was not granted during sign-in. Sign in again and allow plan usage.")
    db.account_set(ACCOUNT, {
        "client_id": client_id, "access_token": record["access_token"], "refresh_token": record["refresh_token"],
        "id_token": record.get("id_token"), "email": record.get("email"), "subject": record.get("subject"),
        "scopes": sorted(scopes), "expires_at": time.time() + int(record.get("expires_in") or 3600) - 300,
        "refreshed_at": time.time(), "signed_in_at": db.now(), "needs_sign_in": False,
    })
    host_id()
    db.log("ai", f"Signed in with ChatGPT as {record.get('email') or 'unknown account'}")
    return status()


async def _refresh(s: dict[str, Any]) -> dict[str, Any]:
    try:
        resp = await request("POST", TOKEN_URL, retries=2, data={
            "grant_type": "refresh_token", "client_id": s["client_id"],
            "refresh_token": s["refresh_token"], "resource": RESOURCE})
    except MarketplaceError as exc:
        raise SignInRequired("Could not reach OpenAI to renew the ChatGPT sign-in. Try again shortly.") from exc
    if resp.status_code != 200:
        try:
            body = resp.json()
        except ValueError:
            body = {}
        err = body.get("error")
        code = err.get("code") if isinstance(err, dict) else err
        if code in DEAD_SESSION or resp.status_code in (400, 401):
            s["needs_sign_in"] = True
            db.account_set(ACCOUNT, s)
            db.log("ai", f"ChatGPT sign-in ended ({code or resp.status_code}); sign in again", level="error")
            raise SignInRequired("Your ChatGPT sign-in has expired. Run the ChatGPT sign-in helper on your computer again.")
        raise SignInRequired(f"OpenAI could not renew the ChatGPT sign-in right now ({resp.status_code}).")
    tok = resp.json()
    # Access token, expiry, scopes and the rotating refresh token are replaced together.
    s.update(access_token=tok["access_token"], refresh_token=tok.get("refresh_token", s["refresh_token"]),
             expires_at=time.time() + int(tok.get("expires_in") or 3600) - 300, refreshed_at=time.time(),
             needs_sign_in=False)
    if tok.get("scope"):
        s["scopes"] = sorted(str(tok["scope"]).split())
    if tok.get("id_token"):
        s["id_token"] = tok["id_token"]
    db.account_set(ACCOUNT, s)
    return s


async def access_token(force_refresh: bool = False) -> str:
    async with _lock:
        s = session()
        if not s:
            raise SignInRequired("ChatGPT is not signed in.")
        if s.get("needs_sign_in"):
            raise SignInRequired("Your ChatGPT sign-in has expired. Run the ChatGPT sign-in helper on your computer again.")
        if force_refresh or s["expires_at"] <= time.time():
            s = await _refresh(s)
        return s["access_token"]


async def keep_alive() -> None:
    """Refresh tokens last 30 days from their last use; renew daily so an idle month can't sign you out."""
    s = session()
    if not s or s.get("needs_sign_in") or time.time() - s.get("refreshed_at", 0) < 20 * 3600:
        return
    try:
        await access_token(force_refresh=True)
    except SignInRequired as exc:
        db.log("ai", str(exc), level="error")
        if (session() or {}).get("needs_sign_in"):
            from . import push
            await push.notify("ChatGPT sign-in expired",
                              "Run the ChatGPT sign-in helper on your computer to keep AI listings working.", urgent=True)


async def sign_out() -> None:
    s = session()
    if not s:
        return
    try:  # best-effort revocation; local removal happens regardless
        meta = (await request("GET", DISCOVERY_URL, retries=1)).json()
        if meta.get("revocation_endpoint"):
            await request("POST", meta["revocation_endpoint"], retries=1, data={
                "token": s["refresh_token"], "token_type_hint": "refresh_token", "client_id": s["client_id"]})
    except (MarketplaceError, ValueError, KeyError):
        pass
    db.account_delete(ACCOUNT)
    db.log("ai", "Signed out of ChatGPT")
