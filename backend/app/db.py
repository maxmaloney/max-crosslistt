"""SQLite persistence. One file on a persistent volume keeps hosting costs near zero."""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any

from cryptography.fernet import Fernet

from .config import get_config

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
  id TEXT PRIMARY KEY, sku TEXT UNIQUE NOT NULL, status TEXT NOT NULL DEFAULT 'draft',
  name TEXT, brand TEXT, size TEXT, kind TEXT,
  analysis TEXT, template TEXT, measurements TEXT,
  ebay TEXT, depop TEXT, ai_drafts TEXT, pricing TEXT,
  purchase_cost REAL, storage_location TEXT, notes TEXT,
  scheduled_at TEXT, scheduled_marketplaces TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, listed_at TEXT,
  sold_at TEXT, sold_price REAL, sold_platform TEXT,
  fees REAL, shipping_cost REAL, fees_confirmed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS photos (
  id TEXT PRIMARY KEY, item_id TEXT, position INTEGER NOT NULL DEFAULT 0,
  sha256 TEXT NOT NULL, dhash TEXT NOT NULL, path TEXT NOT NULL,
  width INTEGER, height INTEGER, token TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS photos_item ON photos(item_id, position);
CREATE TABLE IF NOT EXISTS listings (
  item_id TEXT NOT NULL, marketplace TEXT NOT NULL, state TEXT NOT NULL,
  mode TEXT NOT NULL DEFAULT 'api', external_id TEXT, offer_id TEXT, url TEXT,
  error TEXT, price REAL, attempts INTEGER NOT NULL DEFAULT 0, next_retry_at TEXT,
  updated_at TEXT NOT NULL, PRIMARY KEY (item_id, marketplace)
);
CREATE TABLE IF NOT EXISTS accounts (marketplace TEXT PRIMARY KEY, data BLOB NOT NULL, connected_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ai_cache (key TEXT PRIMARY KEY, value TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS orders (
  id INTEGER PRIMARY KEY AUTOINCREMENT, marketplace TEXT NOT NULL, external_order_id TEXT NOT NULL,
  sku TEXT NOT NULL, item_id TEXT, amount REAL, fees REAL, shipping REAL, sold_at TEXT, raw TEXT,
  UNIQUE (marketplace, external_order_id, sku)
);
CREATE TABLE IF NOT EXISTS devices (token TEXT PRIMARY KEY, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, level TEXT NOT NULL,
  kind TEXT NOT NULL, item_id TEXT, message TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS oauth_states (state TEXT PRIMARY KEY, marketplace TEXT NOT NULL, verifier TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS style_examples (
  id INTEGER PRIMARY KEY AUTOINCREMENT, marketplace TEXT NOT NULL, text TEXT NOT NULL, created_at TEXT NOT NULL
);
"""

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None
_fernet: Fernet | None = None


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def conn() -> sqlite3.Connection:
    global _conn
    with _lock:
        if _conn is None:
            path = get_config().data_dir / "maxcrosslist.db"
            _conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
            _conn.row_factory = sqlite3.Row
            _conn.execute("PRAGMA journal_mode=WAL")
            _conn.execute("PRAGMA foreign_keys=ON")
            _conn.executescript(SCHEMA)
        return _conn


def close() -> None:
    global _conn, _fernet
    with _lock:
        if _conn is not None:
            _conn.close()
        _conn = None
        _fernet = None


def q(sql: str, params: tuple | list = ()) -> list[dict[str, Any]]:
    with _lock:
        return [dict(r) for r in conn().execute(sql, params).fetchall()]


def one(sql: str, params: tuple | list = ()) -> dict[str, Any] | None:
    rows = q(sql, params)
    return rows[0] if rows else None


def x(sql: str, params: tuple | list = ()) -> int:
    """Execute a write; returns affected row count."""
    with _lock:
        return conn().execute(sql, params).rowcount


def dumps(v: Any) -> str | None:
    return None if v is None else json.dumps(v, separators=(",", ":"), sort_keys=True)


def loads(v: str | None, default: Any = None) -> Any:
    if v is None or v == "":
        return default
    return json.loads(v)


# --- key/value -------------------------------------------------------------

def kv_get(key: str, default: Any = None) -> Any:
    row = one("SELECT value FROM kv WHERE key=?", (key,))
    return loads(row["value"], default) if row else default


def kv_set(key: str, value: Any) -> None:
    x("INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, dumps(value)))


def next_counter(key: str) -> int:
    with _lock:
        n = int(kv_get(key, 0)) + 1
        kv_set(key, n)
        return n


# --- encrypted account storage --------------------------------------------

def _crypto() -> Fernet:
    global _fernet
    if _fernet is None:
        cfg = get_config()
        key = cfg.encryption_key
        if not key:
            # Dev convenience only: persist a generated key next to the database.
            key_file = cfg.data_dir / "secret.key"
            if not key_file.exists():
                key_file.write_bytes(Fernet.generate_key())
            key = key_file.read_text().strip()
        _fernet = Fernet(key.encode() if isinstance(key, str) else key)
    return _fernet


def account_get(marketplace: str) -> dict | None:
    row = one("SELECT data FROM accounts WHERE marketplace=?", (marketplace,))
    if not row:
        return None
    return json.loads(_crypto().decrypt(row["data"]))


def account_set(marketplace: str, data: dict) -> None:
    blob = _crypto().encrypt(json.dumps(data).encode())
    x(
        "INSERT INTO accounts(marketplace,data,connected_at) VALUES(?,?,?) "
        "ON CONFLICT(marketplace) DO UPDATE SET data=excluded.data",
        (marketplace, blob, now()),
    )


def account_delete(marketplace: str) -> None:
    x("DELETE FROM accounts WHERE marketplace=?", (marketplace,))


# --- event log --------------------------------------------------------------

def log(kind: str, message: str, *, level: str = "info", item_id: str | None = None) -> None:
    x("INSERT INTO events(ts,level,kind,item_id,message) VALUES(?,?,?,?,?)", (now(), level, kind, item_id, message[:2000]))
    x("DELETE FROM events WHERE id < (SELECT MAX(id) FROM events) - 5000")
