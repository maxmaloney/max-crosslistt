"""Photo storage. One stored copy per photo serves the app, the AI and both marketplaces."""
from __future__ import annotations

import base64
import hashlib
import io
import secrets
import uuid
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from . import db
from .config import get_config

MAX_STORE_PX = 2400   # marketplace-quality master
MAX_AI_PX = 1568      # larger images cost more tokens without improving recognition
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 80_000_000


class ImageError(ValueError):
    pass


def _open(data: bytes) -> Image.Image:
    if len(data) > MAX_UPLOAD_BYTES:
        raise ImageError("Photo is larger than 25 MB.")
    try:
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img)
        return img.convert("RGB")
    except ImageError:
        raise
    except Exception as exc:  # Pillow raises many types for corrupt input
        raise ImageError("That file is not a readable image.") from exc


def dhash(img: Image.Image) -> str:
    """64-bit difference hash; near-identical photos differ by only a few bits."""
    small = img.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    px = small.tobytes()
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (1 if px[row * 9 + col] > px[row * 9 + col + 1] else 0)
    return f"{bits:016x}"


def hamming(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def _encode(img: Image.Image, max_px: int, quality: int = 88) -> bytes:
    img = img.copy()
    img.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality, optimize=True)
    return buf.getvalue()


def _path(photo_id: str) -> Path:
    return get_config().data_dir / "photos" / f"{photo_id}.jpg"


def public_url(photo: dict[str, Any]) -> str:
    return f"{get_config().public_base_url.rstrip('/')}/public/img/{photo['token']}.jpg"


def to_api(photo: dict[str, Any]) -> dict[str, Any]:
    return {"id": photo["id"], "item_id": photo["item_id"], "position": photo["position"],
            "url": public_url(photo), "width": photo["width"], "height": photo["height"],
            "sha256": photo["sha256"], "dhash": photo["dhash"]}


def store(data: bytes, item_id: str | None = None, position: int | None = None) -> dict[str, Any]:
    img = _open(data)
    jpeg = _encode(img, MAX_STORE_PX)
    stored = Image.open(io.BytesIO(jpeg))
    photo_id = uuid.uuid4().hex
    _path(photo_id).write_bytes(jpeg)
    if position is None:
        row = db.one("SELECT COALESCE(MAX(position),-1)+1 AS p FROM photos WHERE item_id IS ?", (item_id,))
        position = row["p"] if row else 0
    db.x(
        "INSERT INTO photos(id,item_id,position,sha256,dhash,path,width,height,token,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (photo_id, item_id, position, hashlib.sha256(jpeg).hexdigest(), dhash(stored), str(_path(photo_id)),
         stored.width, stored.height, secrets.token_urlsafe(24), db.now()),
    )
    return get(photo_id)


def replace(photo_id: str, data: bytes) -> dict[str, Any]:
    """Overwrite a photo after an edit (crop, rotate, background removal...). New token busts caches."""
    if not get(photo_id):
        raise ImageError("Photo not found.")
    img = _open(data)
    jpeg = _encode(img, MAX_STORE_PX)
    stored = Image.open(io.BytesIO(jpeg))
    _path(photo_id).write_bytes(jpeg)
    db.x("UPDATE photos SET sha256=?, dhash=?, width=?, height=?, token=? WHERE id=?",
         (hashlib.sha256(jpeg).hexdigest(), dhash(stored), stored.width, stored.height, secrets.token_urlsafe(24), photo_id))
    return get(photo_id)


def get(photo_id: str) -> dict[str, Any] | None:
    return db.one("SELECT * FROM photos WHERE id=?", (photo_id,))


def for_item(item_id: str) -> list[dict[str, Any]]:
    return db.q("SELECT * FROM photos WHERE item_id=? ORDER BY position, created_at", (item_id,))


def delete(photo_id: str) -> None:
    photo = get(photo_id)
    if photo:
        Path(photo["path"]).unlink(missing_ok=True)
        db.x("DELETE FROM photos WHERE id=?", (photo_id,))


def read(photo: dict[str, Any]) -> bytes:
    return Path(photo["path"]).read_bytes()


def ai_base64(photo: dict[str, Any], max_px: int = MAX_AI_PX) -> str:
    img = Image.open(io.BytesIO(read(photo))).convert("RGB")
    return base64.standard_b64encode(_encode(img, max_px, quality=82)).decode()


def duplicate_groups(photos: list[dict[str, Any]], threshold: int = 4) -> list[list[str]]:
    """Groups of photo ids that are byte-identical or visually near-identical."""
    groups: list[list[dict[str, Any]]] = []
    for p in photos:
        for g in groups:
            if p["sha256"] == g[0]["sha256"] or hamming(p["dhash"], g[0]["dhash"]) <= threshold:
                g.append(p)
                break
        else:
            groups.append([p])
    return [[p["id"] for p in g] for g in groups if len(g) > 1]
