"""Sign in with ChatGPT for Max Crosslist.

Run this on your own computer. It opens ChatGPT's sign-in page in your browser, you approve
"use my ChatGPT plan" there, and the resulting credentials are sent once to your Max Crosslist
server (over HTTPS, using your app token). You never type your ChatGPT password into this tool.

    python tools/chatgpt_signin.py --server https://your-app.fly.dev

This follows OpenAI's documented flow for self-hosted servers: the browser step has to happen on
a computer with a browser because the sign-in returns to http://127.0.0.1, then the server takes
over and renews the sign-in by itself.
"""
from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import json
import os
import secrets
import sys
import threading
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlparse

import httpx
import jwt

AUTHORIZE_URL = "https://auth.openai.com/api/accounts/authorize"
TOKEN_URL = "https://auth.openai.com/api/accounts/oauth/token"
DISCOVERY_URL = "https://auth.openai.com/.well-known/openid-configuration"
ISSUER = "https://auth.openai.com"
RESOURCE = "https://api.openai.com/v1"
SCOPE = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
APP_NAME = "Max Crosslist"
CALLBACK_PATH = "/auth/callback"   # OpenAI requires this path to stay the same on every sign-in
PORTS = [1455, 1456, 1457, 0]       # only the port may vary; 0 = any free port
STATE_FILE = Path.home() / ".maxcrosslist" / "chatgpt-signin.json"  # holds no tokens


def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text())
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=1))


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def build_authorize_url(*, client_id: str | None, host_id: str, redirect_uri: str, state: str, nonce: str,
                        challenge: str, login_hint: str | None) -> str:
    params = {"client_id": client_id or "dynamic_agent_client", "ext_agent_host_id": host_id,
              "response_type": "code", "redirect_uri": redirect_uri, "scope": SCOPE, "resource": RESOURCE,
              "state": state, "nonce": nonce, "code_challenge_method": "S256", "code_challenge": challenge}
    if client_id is None:
        params["agent_name_hint"] = APP_NAME  # first registration only
    elif login_hint:
        params["login_hint"] = login_hint
    return f"{AUTHORIZE_URL}?{urlencode(params, quote_via=quote)}"


class _Callback(BaseHTTPRequestHandler):
    result: dict | None = None
    done = threading.Event()

    def do_GET(self):  # noqa: N802
        url = urlparse(self.path)
        if url.path != CALLBACK_PATH:
            self.send_response(404)
            self.end_headers()
            return
        type(self).result = {k: v[0] for k, v in parse_qs(url.query).items()}
        ok = "code" in type(self).result
        body = ("<h2>Signed in.</h2><p>You can close this tab and return to the terminal.</p>" if ok else
                "<h2>Sign-in was not completed.</h2><p>Return to the terminal for details.</p>")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(f"<html><body style='font-family:sans-serif;margin:3em'>{body}</body></html>".encode())
        type(self).done.set()

    def log_message(self, *args):  # keep the terminal quiet (and codes out of logs)
        pass


def start_listener() -> HTTPServer:
    last: OSError | None = None
    for port in PORTS:
        try:
            return HTTPServer(("127.0.0.1", port), _Callback)
        except OSError as exc:
            last = exc
    raise SystemExit(f"Could not open a local port for the sign-in callback: {last}")


def validate_id_token(id_token: str, client_id: str, nonce: str) -> dict:
    """Signature (OpenAI's published keys), issuer, audience, expiry and nonce."""
    meta = httpx.get(DISCOVERY_URL, timeout=20).json()
    key = jwt.PyJWKClient(meta["jwks_uri"]).get_signing_key_from_jwt(id_token)
    claims = jwt.decode(id_token, key.key, algorithms=meta.get("id_token_signing_alg_values_supported", ["RS256"]),
                        audience=client_id, issuer=ISSUER)
    if claims.get("nonce") != nonce:
        raise SystemExit("Sign-in check failed (nonce mismatch). Nothing was saved; try again.")
    return claims


def main() -> None:
    parser = argparse.ArgumentParser(description="Sign in with ChatGPT for Max Crosslist")
    parser.add_argument("--server", default=os.environ.get("MAXCROSSLIST_SERVER", ""),
                        help="Your server address, e.g. https://your-app.fly.dev")
    parser.add_argument("--new", action="store_true", help="Register again from scratch (different ChatGPT account)")
    args = parser.parse_args()
    server = args.server.rstrip("/")
    if not server:
        raise SystemExit("Give your server address:  python tools/chatgpt_signin.py --server https://your-app.fly.dev")
    local = urlparse(server).hostname in ("localhost", "127.0.0.1")
    if not server.startswith("https://") and not local:
        raise SystemExit("The server address must start with https:// so the credentials are encrypted in transit.")
    app_token = os.environ.get("MAXCROSSLIST_TOKEN") or getpass.getpass("Max Crosslist app token (input hidden): ")

    with httpx.Client(timeout=30, headers={"Authorization": f"Bearer {app_token}"}) as api:
        check = api.get(f"{server}/v1/integrations")
        if check.status_code != 200:
            raise SystemExit(f"Could not reach your server with that token (HTTP {check.status_code}). Nothing was changed.")

        state_file = {} if args.new else load_state()
        host_id = state_file.get("host_id") or f"urn:uuid:{uuid.uuid4()}"
        client_id = state_file.get("client_id")
        listener = start_listener()
        redirect_uri = f"http://127.0.0.1:{listener.server_address[1]}{CALLBACK_PATH}"
        verifier, challenge = pkce()
        state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        url = build_authorize_url(client_id=client_id, host_id=host_id, redirect_uri=redirect_uri, state=state,
                                  nonce=nonce, challenge=challenge, login_hint=state_file.get("email"))
        threading.Thread(target=listener.serve_forever, daemon=True).start()
        print("\nOpening ChatGPT sign-in in your browser. If it doesn't open, paste this address into it:\n")
        print(url + "\n")
        webbrowser.open(url)
        if not _Callback.done.wait(timeout=600):
            raise SystemExit("Timed out waiting for the sign-in. Nothing was changed.")
        listener.shutdown()
        result = _Callback.result or {}

        if result.get("state") != state:
            raise SystemExit("Sign-in check failed (state mismatch). Nothing was saved; try again.")
        if result.get("error"):
            if result["error"] == "access_denied":
                raise SystemExit("ChatGPT plan usage was not approved, so nothing was changed. OpenAI may not have "
                                 "enabled it for this app or account; see docs/CHATGPT-SIGNIN.md.")
            raise SystemExit(f"ChatGPT returned an error: {result['error']} {result.get('error_description', '')}")
        issued = result.get("client_id") or client_id
        if client_id and result.get("client_id") and result["client_id"] != client_id:
            raise SystemExit("ChatGPT returned a different app registration than expected. Run again with --new.")
        if not issued or issued == "dynamic_agent_client":
            raise SystemExit("Registration was incomplete (no client ID was issued). Nothing was saved.")

        tok_resp = httpx.post(TOKEN_URL, timeout=30, data={
            "grant_type": "authorization_code", "client_id": issued, "code": result["code"],
            "code_verifier": verifier, "redirect_uri": redirect_uri, "resource": RESOURCE})
        if tok_resp.status_code != 200:
            raise SystemExit(f"Could not finish sign-in (HTTP {tok_resp.status_code}): {tok_resp.text[:300]}")
        tok = tok_resp.json()
        scopes = str(tok.get("scope") or result.get("scope") or "").replace("+", " ").split()
        claims = validate_id_token(tok["id_token"], issued, nonce)
        if PLAN_SCOPE not in scopes:
            raise SystemExit("You are signed in, but ChatGPT plan usage was not granted, so the app can't use your "
                             "plan. Nothing was changed. See docs/CHATGPT-SIGNIN.md.")

        record = {"email": claims.get("email"), "issuer": ISSUER, "subject": claims.get("sub"), "client_id": issued,
                  "id_token": tok["id_token"], "access_token": tok["access_token"],
                  "refresh_token": tok["refresh_token"], "token_type": tok.get("token_type", "Bearer"),
                  "expires_in": tok.get("expires_in", 3600), "scopes": scopes}
        sent = api.post(f"{server}/v1/ai/chatgpt-session", json=record)
        if sent.status_code != 200:
            raise SystemExit(f"Your server did not accept the sign-in (HTTP {sent.status_code}): {sent.text[:300]}")
        # Remember only what a later sign-in needs. Tokens live on the server, encrypted, not on this computer.
        save_state({"host_id": host_id, "client_id": issued, "email": claims.get("email")})
        print(f"Signed in as {claims.get('email') or 'your ChatGPT account'}. "
              "Max Crosslist will now use your ChatGPT plan and keep the sign-in renewed by itself.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nCancelled. Nothing was changed.")
