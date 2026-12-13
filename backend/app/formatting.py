"""Deterministic assembly and validation of marketplace listing text.

The AI supplies titles, prose and hashtags. This module owns layout, limits and the
measurement block, so formatting rules hold no matter what the model returns.
"""
from __future__ import annotations

import html
import re
from typing import Any

from . import measurements as meas

EBAY_TITLE_MAX = 80
DEPOP_DESCRIPTION_MAX = 1000
DEPOP_HASHTAGS = 5

_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF\U00002B00-\U00002BFF\U0000FE0F\U0000200D]"
)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def clean_text(text: str | None) -> str:
    text = _EMOJI.sub("", text or "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    return text.strip()


def clean_title(text: str | None) -> str:
    return re.sub(r"\s+", " ", clean_text(text)).strip(" .,-")


def ebay_title(text: str | None) -> str:
    """Never longer than 80 characters; cut at a word boundary when the model overshoots."""
    title = clean_title(text)
    if len(title) <= EBAY_TITLE_MAX:
        return title
    cut = title[: EBAY_TITLE_MAX + 1]
    cut = cut[: cut.rfind(" ")] if " " in cut else title[:EBAY_TITLE_MAX]
    return cut.strip(" .,-")[:EBAY_TITLE_MAX]


def normalize_hashtags(tags: list[str] | None) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for tag in tags or []:
        word = re.sub(r"[^A-Za-z0-9]", "", str(tag))
        if word and word.lower() not in seen:
            seen.add(word.lower())
            out.append("#" + word)
    return out


def ebay_description(body: str | None, measurements: dict[str, Any] | None) -> str:
    """Plain-text eBay description: prose, then the measurement block at the bottom."""
    text = clean_text(body)
    # The model must not write measurements; drop a stray block if it did.
    text = re.split(r"\n\s*Measurements:\s*\n", text, flags=re.I)[0].strip()
    m_lines = meas.lines(measurements)
    if m_lines:
        text += "\n\nMeasurements:\n" + "\n".join(m_lines)
    return text


def ebay_description_html(plain: str) -> str:
    blocks = [b for b in plain.split("\n\n") if b.strip()]
    return "".join("<p>" + html.escape(b).replace("\n", "<br>") + "</p>" for b in blocks)


def depop_description(title: str | None, body: str | None, hashtags: list[str] | None,
                      measurements: dict[str, Any] | None) -> str:
    """Title, measurements directly below it, short paragraph, exactly five hashtags."""
    head = clean_title(title)
    m_lines = meas.lines(measurements)
    tags = " ".join(normalize_hashtags(hashtags)[:DEPOP_HASHTAGS])
    para = _EMAIL.sub("", clean_text(body))
    para = re.sub(r"#\w+", "", para).strip()  # hashtags live only in the tag line

    def build(p: str) -> str:
        top = "\n".join([head, *m_lines])
        return "\n\n".join(part for part in (top, p, tags) if part)

    text = build(para)
    if len(text) > DEPOP_DESCRIPTION_MAX:
        room = DEPOP_DESCRIPTION_MAX - len(build("")) - 2
        trimmed = para[: max(room, 0)]
        stop = max(trimmed.rfind(". "), trimmed.rfind("! "), trimmed.rfind("? "))
        trimmed = trimmed[: stop + 1] if stop > 40 else trimmed[: trimmed.rfind(" ")] if " " in trimmed else trimmed
        text = build(trimmed.strip())
    return text


def render(item: dict[str, Any]) -> dict[str, Any]:
    """Final copy for both marketplaces, built from stored drafts + stored measurements."""
    m = item.get("measurements")
    out: dict[str, Any] = {}
    eb = item.get("ebay") or {}
    if eb:
        desc = ebay_description(eb.get("description"), m)
        out["ebay"] = {"title": ebay_title(eb.get("title")), "description": desc,
                       "description_html": ebay_description_html(desc)}
    dp = item.get("depop") or {}
    if dp:
        out["depop"] = {"title": clean_title(dp.get("title")),
                        "description": depop_description(dp.get("title"), dp.get("body"), dp.get("hashtags"), m)}
    return out


def problems(item: dict[str, Any], marketplace: str) -> list[str]:
    """Reasons this item cannot be published to a marketplace yet (empty list = ready)."""
    issues: list[str] = []
    draft = item.get(marketplace) or {}
    if not draft:
        return ["The listing has not been generated yet."]
    if not item.get("photos"):
        issues.append("Add at least one photo.")
    price = draft.get("price")
    if not isinstance(price, (int, float)) or price < 1:
        issues.append("Set a price of at least 1.00.")
    if item.get("measurements") is None and (item.get("template") or []):
        issues.append("Enter measurements or tap Skip.")
    if marketplace == "ebay":
        title = clean_title(draft.get("title"))
        if not title:
            issues.append("The eBay title is empty.")
        if len(title) > EBAY_TITLE_MAX:
            issues.append(f"The eBay title is {len(title)} characters; the limit is {EBAY_TITLE_MAX}.")
        if not clean_text(draft.get("description")):
            issues.append("The eBay description is empty.")
        if "#" in (draft.get("description") or ""):
            issues.append("Remove hashtags from the eBay description.")
    if marketplace == "depop":
        if not clean_title(draft.get("title")):
            issues.append("The Depop title is empty.")
        tags = normalize_hashtags(draft.get("hashtags"))
        if len(tags) != DEPOP_HASHTAGS:
            issues.append(f"Depop needs exactly {DEPOP_HASHTAGS} hashtags; this listing has {len(tags)}.")
    return issues
