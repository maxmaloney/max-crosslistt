"""AI vision and listing generation (ChatGPT by default; Claude optional).

Design rules:
  * Every factual attribute carries a confidence and the evidence it was read from.
    Anything not visible is returned as null/unknown and surfaced to the user as a question.
  * The model never writes measurements. It may read a measuring tape in a photo, but those
    readings are only suggestions the user must confirm.
  * Results are cached by photo content + model + prompt version, so re-opening or retrying
    an item never pays for the same analysis twice.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Literal, Protocol

import anthropic
import openai
from pydantic import BaseModel

from . import chatgpt_auth, db, images, measurements, prefs
from .config import get_config

PROMPT_VERSION = "2026-12-a"

Confidence = Literal["high", "medium", "low", "unknown"]
MeasurementKind = Literal["tops", "bottoms", "dress", "skirt", "shoes", "hat", "bag", "other_clothing", "non_clothing"]
EbayCondition = Literal["new_with_tags", "new_without_tags", "new_with_defects",
                        "pre_owned_excellent", "pre_owned_good", "pre_owned_fair"]
DepopCondition = Literal["brand_new", "used_like_new", "used_excellent", "used_good", "used_fair"]
DepopColour = Literal["black", "grey", "white", "brown", "tan", "cream", "yellow", "red", "burgundy", "orange", "pink",
                      "purple", "blue", "navy", "green", "khaki", "multi", "silver", "gold"]
DepopStyle = Literal["streetwear", "sportswear", "loungewear", "goth", "retro", "boho", "western", "indie", "skater",
                     "rave", "costume", "cosplay", "grunge", "emo", "minimalist", "preppy", "avant_garde", "punk", "glam",
                     "regency", "casual", "techwear", "futuristic", "cottage", "fairy", "kidcore", "y2_k", "biker",
                     "gorpcore", "twee", "coquette", "whimsygoth"]
DepopAge = Literal["modern", "y2k", "90s", "80s", "70s", "60s", "50s", "antique"]
DepopSource = Literal["vintage", "preloved", "reworked", "custom", "handmade", "deadstock", "designer", "repaired"]
DepopDepartment = Literal["menswear", "womenswear", "kidswear", "everything-else"]

ATTRIBUTE_FIELDS = ("item_type", "brand", "product_name", "model", "tagged_size", "color", "material", "condition",
                    "era", "gender", "style", "rarity", "country_of_manufacture")


class Attr(BaseModel):
    value: str | None
    confidence: Confidence
    evidence: str


class Flaw(BaseModel):
    description: str
    location: str
    photo_index: int


class TapeReading(BaseModel):
    field: str
    inches: float
    photo_index: int


class Question(BaseModel):
    field: str
    question: str


class ItemAnalysis(BaseModel):
    short_name: str
    is_clothing: bool
    measurement_kind: MeasurementKind
    suggested_measurement_fields: list[str]
    item_type: Attr
    brand: Attr
    product_name: Attr
    model: Attr
    tagged_size: Attr
    color: Attr
    material: Attr
    condition: Attr
    era: Attr
    gender: Attr
    style: Attr
    rarity: Attr
    country_of_manufacture: Attr
    vintage_characteristics: list[str]
    graphics: list[str]
    tag_details: list[str]
    manufacturing_details: list[str]
    flaws: list[Flaw]
    tape_measurements: list[TapeReading]
    questions: list[Question]
    cover_photo_index: int


class Aspect(BaseModel):
    name: str
    value: str


class EbayDraft(BaseModel):
    title: str
    description: str
    condition: EbayCondition
    condition_note: str | None
    category_query: str
    aspects: list[Aspect]


class DepopDraft(BaseModel):
    title: str
    paragraph: str
    hashtags: list[str]
    department: DepopDepartment
    product_type: str
    condition: DepopCondition
    colour: list[DepopColour]
    style: list[DepopStyle]
    age: list[DepopAge]
    source: list[DepopSource]


class ListingDrafts(BaseModel):
    ebay: EbayDraft
    depop: DepopDraft


class PriceEstimate(BaseModel):
    low: float
    typical: float
    high: float
    confidence: Confidence
    reasoning: str
    search_query: str


class PhotoGroup(BaseModel):
    photo_indexes: list[int]
    label: str


class PhotoGrouping(BaseModel):
    groups: list[PhotoGroup]
    unsure_photo_indexes: list[int]


ANALYZE_SYSTEM = """You identify secondhand items for a reseller from photos. You are an expert in vintage clothing, \
streetwear, designer fashion, Y2K clothing and collectibles: tag eras and typefaces, RN/CA numbers, union labels, \
single-stitch vs double-stitch hems, made-in labels, fabric composition tags, licensing and copyright dates on graphics, \
care-label conventions, zipper and hardware makers, selvedge, and known reproductions.

All photos show ONE item. Study every photo together before answering.

Accuracy rules. These matter more than completeness, because the output becomes a public sales listing:
- Report only what the photos support. For each attribute give the value, how confident you are, and the visible \
evidence (for example "neck tag reads 'Hanes Beefy-T, XL, Made in USA'").
- If something is not visible or you would be guessing, set value to null and confidence to "unknown". Never infer a \
material, size, country or date that no tag, print or construction detail supports.
- "era" is a decade estimate such as "1990s" and needs dating evidence (tag style, stitching, copyright date). A printed \
copyright year dates the artwork, not necessarily the garment: say so in the evidence.
- "condition" describes visible wear in plain words. List each visible flaw (hole, stain, fading, cracking, pilling, \
repair) with where it is and which photo shows it. Do not invent flaws and do not hide them.
- "rarity" is only non-null when you have a specific reason; otherwise null/unknown.
- "tagged_size" is exactly what a size tag shows. Null if no size tag is visible.
- Add a question for every attribute a buyer would care about that you could not determine or are unsure of.

Measurements: never estimate measurements. Only if a photo clearly shows a measuring tape laid across the item with a \
readable number, add a tape_measurements entry (these are suggestions the seller must confirm). Otherwise leave it empty.

measurement_kind: tops = t-shirts, shirts, hoodies, jackets, sweaters, vests; bottoms = jeans, pants, shorts; \
other_clothing = anything else wearable (list sensible fields in suggested_measurement_fields); non_clothing = not wearable.
short_name is a brief inventory name such as "Harley Davidson Denton TX Long Sleeve". Photo indexes start at 0."""

GENERATE_SYSTEM = """You write marketplace listings for a reseller from a verified item record. Write like a \
knowledgeable human seller: specific, natural, no hype, no filler, no emojis.

Hard rules:
- Use only facts in the item record. Attributes marked confidence "low" or "unknown", or with a null value, must not be \
stated or implied. Never invent materials, dates, washing instructions, fit claims or condition details.
- Do NOT write any measurements or a measurements section. The app inserts the seller's measurements itself.
- Mention each listed flaw plainly. If the record lists none, do not claim the item is flawless.

eBay:
- title: at most 80 characters, and use most of that space. Order keywords the way buyers search: era, brand, product \
name or graphic, item type, color, size, style keywords. No punctuation padding, no keyword stuffing, no ALL CAPS words \
unless it is a brand's own styling.
- description: one or two detailed, professional paragraphs: what it is, graphics and where they sit, color and wash, \
construction details, tags, size, condition and flaws. No hashtags.
- category_query: a few words to look up the eBay category, such as "mens vintage graphic t-shirt".
- aspects: eBay item specifics you can support from the record, using eBay's usual names (Brand, Type, Size, Size Type, \
Department, Color, Material, Theme, Pattern, Fit, Sleeve Length, Neckline, Vintage, Country/Region of Manufacture, Style, \
Model, Decade). Omit any you cannot support.
- condition_note: one sentence on flaws for used items, or null.

Depop:
- title: search-optimized, natural, may be longer than the eBay title.
- paragraph: two or three short sentences in a relaxed human voice covering graphics, colors, fading, stitching, tags \
and fit character. Include the tagged size when known. No hashtags in the paragraph.
- hashtags: exactly five single-word tags without the # sign, most searchable first (brand, era, aesthetic, type).
- product_type: Depop's category slug for the item if you know it (for example "tshirts", "jeans", "hoodies"); \
otherwise your best plain description.
- colour: at most 2. style: at most 3. age: at most 1, only with dating evidence. source: at most 2.

If seller style notes or past listings are provided, match their voice and structure."""

PRICE_SYSTEM = """You estimate secondhand resale value for a reseller from an item record. You have no access to live \
sales data, so this is an estimate from general market knowledge, and it will be labelled as an unverified AI estimate.
Give a realistic sold-price range in the requested currency for this condition: low (quick sale), typical, high (patient \
seller). Be conservative; do not anchor on optimistic asking prices. Set confidence to "low" or "unknown" when the brand \
or item is obscure or under-identified. search_query is the keyword string a buyer would type to find comparable sold \
items (brand, product or graphic, item type), without size or condition words."""

GROUP_SYSTEM = """You sort a reseller's photo dump into separate items. Each photo is labelled with its index. Photos \
of the same physical item (front, back, tag, detail and flaw shots) belong in one group. Use garment color, fabric, \
graphics, tags and background continuity. Tag and detail close-ups usually follow the item they belong to in the \
sequence. Every index must appear in exactly one group; put an index in unsure_photo_indexes as well when you are not \
confident where it belongs. label is a few words naming the item."""


class AIError(RuntimeError):
    pass


class AIProvider(Protocol):
    async def analyze(self, photos: list[dict[str, Any]], settings: dict[str, Any]) -> ItemAnalysis: ...
    async def generate(self, record: dict[str, Any], settings: dict[str, Any], style: dict[str, list[str]]) -> ListingDrafts: ...
    async def estimate_price(self, record: dict[str, Any], settings: dict[str, Any]) -> PriceEstimate: ...
    async def group(self, photos: list[dict[str, Any]], settings: dict[str, Any]) -> PhotoGrouping: ...


def _generate_text(record: dict[str, Any], settings: dict[str, Any], style: dict[str, list[str]]) -> str:
    parts = ["Item record (verified by the seller where confidence is 'confirmed'):", json.dumps(record, indent=1)]
    if settings.get("description_preferences"):
        parts += ["Seller style notes:", settings["description_preferences"]]
    for mp, examples in style.items():
        if examples:
            parts.append(f"Recent {mp} listings the seller wrote or approved (match this voice, not these facts):")
            parts += [f"---\n{e}" for e in examples]
    return "\n\n".join(parts)


class OpenAIProvider:
    """ChatGPT via the official OpenAI SDK (Responses API with structured outputs).
    The API key lives only in the server environment."""

    PLAN_ERRORS = {
        "subscription_sharing_usage_limit_exceeded":
            "You've reached your ChatGPT plan's usage limit for now. Check chatgpt.com/settings/usage and try again later.",
        "subscription_sharing_user_not_eligible":
            "This ChatGPT account isn't eligible for plan usage in apps (it needs ChatGPT Plus or Pro).",
        "subscription_sharing_usage_unavailable": "ChatGPT plan usage is temporarily unavailable. Try again shortly.",
        "subscription_sharing_user_unavailable": "ChatGPT plan usage is temporarily unavailable. Try again shortly.",
        "subscription_sharing_invalid_user": "ChatGPT didn't accept the saved sign-in. Run the sign-in helper again.",
        "chatpass_v2_scope_not_authorized": "ChatGPT plan usage wasn't authorized. Run the sign-in helper and allow it.",
        "chatpass_v2_invalid_authorization_context": "ChatGPT plan usage wasn't authorized. Run the sign-in helper again.",
    }

    def __init__(self) -> None:
        key = get_config().openai_api_key
        if not key and chatgpt_auth.session() is None:
            raise AIError("ChatGPT isn't set up on the server yet. Sign in with ChatGPT (run the sign-in helper), "
                          "or set OPENAI_API_KEY.")
        self.client = openai.AsyncOpenAI(api_key=key, timeout=180.0) if key else None
        # Plan-usage requests use the signed-in user's access token; the SDK must not retry them itself.
        self.plan_client = openai.AsyncOpenAI(api_key="set-per-request", base_url=chatgpt_auth.RESOURCE,
                                              max_retries=0, timeout=180.0)

    @staticmethod
    def _error_code(exc: openai.APIStatusError) -> tuple[str, str]:
        body = exc.body if isinstance(exc.body, dict) else {}
        inner = body.get("error") if isinstance(body.get("error"), dict) else body
        return str(exc.code or inner.get("code") or ""), str(exc.param or inner.get("param") or "")

    async def _parse_with_plan(self, *, system: str, content: list[dict[str, Any]], schema: type[BaseModel],
                               settings: dict[str, Any]) -> Any:
        """Run on the user's ChatGPT plan. That route requires stream=true and store=false, and rejects
        max_output_tokens. Whether it accepts structured-output schemas or reasoning effort is not documented,
        so if it rejects either one the request is retried without it."""
        use_schema, use_reasoning, refreshed = True, True, False
        for _ in range(4):
            try:
                token = await chatgpt_auth.access_token(force_refresh=refreshed)
            except chatgpt_auth.SignInRequired as exc:
                raise AIError(str(exc)) from exc
            call: dict[str, Any] = {"model": settings["ai_model"], "input": [{"role": "user", "content": content}],
                                    "instructions": system, "store": False}
            if use_reasoning:
                call["reasoning"] = {"effort": settings.get("ai_effort", "medium")}
            if use_schema:
                call["text_format"] = schema
            else:
                call["instructions"] = (system + "\n\nReply with a single JSON object and nothing else. It must match "
                                        "this JSON Schema exactly:\n" + json.dumps(schema.model_json_schema()))
            try:
                async with self.plan_client.copy(api_key=token).responses.stream(**call) as stream:
                    final = await stream.get_final_response()
            except openai.APIStatusError as exc:
                code, param = self._error_code(exc)
                if code == "subscription_sharing_unsupported_capability":
                    if "reasoning" in param and use_reasoning:
                        use_reasoning = False
                        continue
                    if use_schema and ("text" in param or "format" in param or not param):
                        use_schema = False
                        continue
                if exc.status_code == 401 and not refreshed:
                    refreshed = True  # the access token may have been revoked early; renew once
                    continue
                raise AIError(self.PLAN_ERRORS.get(code) or
                              f"ChatGPT returned an error ({exc.status_code}{': ' + code if code else ''}): {exc.message}") from exc
            except openai.APIConnectionError as exc:
                raise AIError("Could not reach ChatGPT.") from exc
            except RuntimeError as exc:  # stream ended without a completed response
                raise AIError("ChatGPT stopped before finishing. Try again.") from exc
            except ValueError as exc:  # the answer did not match the expected structure
                raise AIError("ChatGPT's answer wasn't in the expected format. Try again.") from exc
            if final.status != "completed":
                detail = getattr(final.error, "code", None) or final.status
                raise AIError(f"ChatGPT did not finish the response ({detail}). Try again with fewer photos.")
            if use_schema:
                if final.output_parsed is None:
                    raise AIError("The AI declined to process this item.")
                return final.output_parsed
            text = final.output_text
            start, end = text.find("{"), text.rfind("}")
            try:
                return schema.model_validate_json(text[start:end + 1])
            except ValueError as exc:
                raise AIError("ChatGPT's answer wasn't in the expected format. Try again.") from exc
        raise AIError("ChatGPT rejected the request format.")

    async def _parse(self, *, system: str, content: list[dict[str, Any]], schema: type[BaseModel],
                     settings: dict[str, Any], max_tokens: int = 16000) -> Any:
        if chatgpt_auth.session() is not None:
            return await self._parse_with_plan(system=system, content=content, schema=schema, settings=settings)
        if self.client is None:
            raise AIError("ChatGPT isn't set up on the server. Sign in with ChatGPT or set OPENAI_API_KEY.")
        try:
            response = await self.client.responses.parse(
                model=settings["ai_model"],
                instructions=system,
                input=[{"role": "user", "content": content}],
                text_format=schema,
                reasoning={"effort": settings.get("ai_effort", "medium")},
                max_output_tokens=max_tokens,
                store=False,
            )
        except openai.AuthenticationError as exc:
            raise AIError("The ChatGPT key on the server is missing or invalid (OPENAI_API_KEY).") from exc
        except openai.RateLimitError as exc:
            raise AIError("ChatGPT is rate limited or the OpenAI account is out of credit. Try again shortly.") from exc
        except openai.APIStatusError as exc:
            raise AIError(f"ChatGPT returned an error ({exc.status_code}): {exc.message}") from exc
        except openai.APIConnectionError as exc:
            raise AIError("Could not reach ChatGPT.") from exc
        except ValueError as exc:  # the answer did not match the expected structure
            raise AIError("ChatGPT's answer wasn't in the expected format. Try again.") from exc
        if response.status == "incomplete":
            raise AIError("The AI response was cut off. Try again with fewer photos.")
        if response.output_parsed is None:
            raise AIError("The AI declined to process this item.")
        return response.output_parsed

    @staticmethod
    def _image_parts(photos: list[dict[str, Any]], max_px: int = images.MAX_AI_PX) -> list[dict[str, Any]]:
        parts: list[dict[str, Any]] = []
        for index, photo in enumerate(photos):
            parts.append({"type": "input_text", "text": f"Photo {index}:"})
            parts.append({"type": "input_image",
                          "image_url": f"data:image/jpeg;base64,{images.ai_base64(photo, max_px)}"})
        return parts

    async def analyze(self, photos, settings):
        content = self._image_parts(photos) + [{"type": "input_text", "text": "Identify this item."}]
        return await self._parse(system=ANALYZE_SYSTEM, content=content, schema=ItemAnalysis, settings=settings)

    async def generate(self, record, settings, style):
        content = [{"type": "input_text", "text": _generate_text(record, settings, style)}]
        return await self._parse(system=GENERATE_SYSTEM, content=content, schema=ListingDrafts, settings=settings)

    async def estimate_price(self, record, settings):
        text = f"Currency: {settings['currency']}\nItem record:\n{json.dumps(record, indent=1)}"
        return await self._parse(system=PRICE_SYSTEM, content=[{"type": "input_text", "text": text}],
                                 schema=PriceEstimate, settings=settings, max_tokens=6000)

    async def group(self, photos, settings):
        content = self._image_parts(photos, max_px=640)  # thumbnails are enough to tell items apart
        content.append({"type": "input_text", "text": f"Group these {len(photos)} photos into items."})
        return await self._parse(system=GROUP_SYSTEM, content=content, schema=PhotoGrouping, settings=settings)


class ClaudeProvider:
    """Anthropic SDK implementation, used when a Claude model is selected in Settings."""

    # Models with server-side refusal fallback (Haiku has none).
    FALLBACK_MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2")

    def __init__(self) -> None:
        key = get_config().anthropic_api_key
        if not key:
            raise AIError("A Claude model is selected but ANTHROPIC_API_KEY is not set on the server.")
        self.client = anthropic.AsyncAnthropic(api_key=key)

    async def _parse(self, *, system: str, content: list[dict[str, Any]], schema: type[BaseModel],
                     settings: dict[str, Any], max_tokens: int = 16000) -> Any:
        model = settings["ai_model"]
        extra: dict[str, Any] = {}
        if model in self.FALLBACK_MODELS:
            extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        try:
            response = await self.client.beta.messages.parse(
                model=model,
                max_tokens=max_tokens,
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": content}],
                output_format=schema,
                output_config={"effort": settings.get("ai_effort", "medium")},
                **extra,
            )
        except anthropic.AuthenticationError as exc:
            raise AIError("The AI key on the server is missing or invalid (ANTHROPIC_API_KEY).") from exc
        except anthropic.RateLimitError as exc:
            raise AIError("The AI service is rate limited right now. Try again in a minute.") from exc
        except anthropic.APIStatusError as exc:
            raise AIError(f"The AI service returned an error ({exc.status_code}): {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise AIError("Could not reach the AI service.") from exc
        if response.stop_reason == "refusal":
            raise AIError("The AI declined to process these photos.")
        if response.stop_reason == "max_tokens" or response.parsed_output is None:
            raise AIError("The AI response was cut off. Try again with fewer photos.")
        return response.parsed_output

    @staticmethod
    def _image_blocks(photos: list[dict[str, Any]], max_px: int = images.MAX_AI_PX) -> list[dict[str, Any]]:
        blocks: list[dict[str, Any]] = []
        for index, photo in enumerate(photos):
            blocks.append({"type": "text", "text": f"Photo {index}:"})
            blocks.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                         "data": images.ai_base64(photo, max_px)}})
        return blocks

    async def analyze(self, photos, settings):
        content = self._image_blocks(photos)
        content.append({"type": "text", "text": "Identify this item."})
        return await self._parse(system=ANALYZE_SYSTEM, content=content, schema=ItemAnalysis, settings=settings)

    async def generate(self, record, settings, style):
        return await self._parse(system=GENERATE_SYSTEM,
                                 content=[{"type": "text", "text": _generate_text(record, settings, style)}],
                                 schema=ListingDrafts, settings=settings)

    async def estimate_price(self, record, settings):
        text = f"Currency: {settings['currency']}\nItem record:\n{json.dumps(record, indent=1)}"
        return await self._parse(system=PRICE_SYSTEM, content=[{"type": "text", "text": text}],
                                 schema=PriceEstimate, settings=settings, max_tokens=4000)

    async def group(self, photos, settings):
        content = self._image_blocks(photos, max_px=640)  # thumbnails are enough to tell items apart
        content.append({"type": "text", "text": f"Group these {len(photos)} photos into items."})
        return await self._parse(system=GROUP_SYSTEM, content=content, schema=PhotoGrouping, settings=settings)


_override: AIProvider | None = None          # tests inject a stand-in here
_providers: dict[str, AIProvider] = {}


def provider(settings: dict[str, Any] | None = None) -> AIProvider:
    """The provider for the model chosen in Settings: Claude for claude-* models, ChatGPT otherwise."""
    if _override is not None:
        return _override
    model = (settings or prefs.get())["ai_model"]
    kind = "claude" if model.startswith("claude") else "openai"
    if kind not in _providers:
        _providers[kind] = ClaudeProvider() if kind == "claude" else OpenAIProvider()
    return _providers[kind]


def set_provider(p: AIProvider | None) -> None:
    global _override
    _override = p
    _providers.clear()


# --- caching ------------------------------------------------------------------

def _cache_key(kind: str, settings: dict[str, Any], payload: Any) -> str:
    blob = json.dumps([kind, PROMPT_VERSION, settings["ai_model"], settings.get("ai_effort"), payload], sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


def _cached(key: str) -> Any | None:
    row = db.one("SELECT value FROM ai_cache WHERE key=?", (key,))
    return json.loads(row["value"]) if row else None


def _remember(key: str, value: Any) -> None:
    db.x("INSERT OR REPLACE INTO ai_cache(key,value,created_at) VALUES(?,?,?)", (key, json.dumps(value), db.now()))


# --- public operations ----------------------------------------------------------

def analysis_to_record(a: ItemAnalysis) -> dict[str, Any]:
    data = a.model_dump()
    attributes = {name: data.pop(name) for name in ATTRIBUTE_FIELDS}
    for attr in attributes.values():
        if attr["value"] is not None and not str(attr["value"]).strip():
            attr["value"] = None
        if attr["value"] is None:
            attr["confidence"] = "unknown"
    data["attributes"] = attributes
    asked = {q["field"] for q in data["questions"]}
    for name, attr in attributes.items():
        if attr["confidence"] == "low" and name not in asked:
            data["questions"].append({"field": name, "question": f"Is the {name.replace('_', ' ')} '{attr['value']}' correct?"})
    return data


async def analyze_item(item: dict[str, Any], photos: list[dict[str, Any]], *, force: bool = False) -> dict[str, Any]:
    """Returns {analysis, template, kind, name, brand, size}."""
    if not photos:
        raise AIError("Add at least one photo first.")
    settings = prefs.get()
    key = _cache_key("analyze", settings, [p["sha256"] for p in photos])
    record = None if force else _cached(key)
    if record is None:
        record = analysis_to_record(await provider(settings).analyze(photos[:20], settings))
        _remember(key, record)
    kind = record["measurement_kind"] if record["is_clothing"] else "non_clothing"
    attrs = record["attributes"]
    return {
        "analysis": record,
        "kind": kind,
        "template": measurements.template_for(kind, record.get("suggested_measurement_fields")),
        "name": record["short_name"],
        "brand": attrs["brand"]["value"],
        "size": attrs["tagged_size"]["value"],
    }


def record_for_generation(item: dict[str, Any]) -> dict[str, Any]:
    """Trim the analysis to what a listing may state: no tape readings, no open questions."""
    analysis = item["analysis"] or {}
    return {
        "name": item.get("name"),
        "attributes": analysis.get("attributes", {}),
        "graphics": analysis.get("graphics", []),
        "vintage_characteristics": analysis.get("vintage_characteristics", []),
        "tag_details": analysis.get("tag_details", []),
        "manufacturing_details": analysis.get("manufacturing_details", []),
        "flaws": [{"description": f["description"], "location": f["location"]} for f in analysis.get("flaws", [])],
        "is_clothing": analysis.get("is_clothing", True),
    }


def style_examples() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for mp in ("ebay", "depop"):
        rows = db.q("SELECT text FROM style_examples WHERE marketplace=? ORDER BY id DESC LIMIT 4", (mp,))
        out[mp] = [r["text"] for r in rows]
    return out


async def generate_listings(item: dict[str, Any], *, force: bool = False) -> dict[str, Any]:
    """Returns {'ebay': {...}, 'depop': {...}} drafts (without prices or measurements)."""
    if not item.get("analysis"):
        raise AIError("Analyze the photos before generating listings.")
    settings = prefs.get()
    record = record_for_generation(item)
    style = style_examples()
    key = _cache_key("generate", settings, [record, settings.get("description_preferences"), style])
    drafts = None if force else _cached(key)
    if drafts is None:
        drafts = (await provider(settings).generate(record, settings, style)).model_dump()
        _remember(key, drafts)
    eb, dp = drafts["ebay"], drafts["depop"]
    aspects: dict[str, str] = {}
    for a in eb["aspects"]:
        if a["name"].strip() and a["value"].strip():
            aspects.setdefault(a["name"].strip(), a["value"].strip())
    from . import formatting  # local import avoids a cycle at module load
    return {
        "ebay": {"title": formatting.ebay_title(eb["title"]), "description": formatting.clean_text(eb["description"]),
                 "condition": eb["condition"], "condition_note": eb["condition_note"],
                 "category_query": eb["category_query"], "aspects": aspects},
        "depop": {"title": formatting.clean_title(dp["title"]), "body": formatting.clean_text(dp["paragraph"]),
                  "hashtags": formatting.normalize_hashtags(dp["hashtags"])[:5], "department": dp["department"],
                  "product_type": dp["product_type"], "condition": dp["condition"], "colour": dp["colour"][:2],
                  "style": dp["style"][:3], "age": dp["age"][:1], "source": dp["source"][:2]},
    }


async def estimate_price(item: dict[str, Any]) -> dict[str, Any]:
    settings = prefs.get()
    record = record_for_generation(item)
    key = _cache_key("price", settings, [record, settings["currency"]])
    est = _cached(key)
    if est is None:
        est = (await provider(settings).estimate_price(record, settings)).model_dump()
        _remember(key, est)
    return est


async def group_photos(photos: list[dict[str, Any]]) -> dict[str, Any]:
    """Split a bulk upload into items. Returns {groups:[{photo_ids,label}], unsure:[photo_id], duplicates:[[id]]}."""
    settings = prefs.get()
    duplicates = images.duplicate_groups(photos)  # reported to the user, who decides about look-alikes
    # Only byte-identical copies are dropped automatically; similar-looking photos may be deliberate.
    seen: set[str] = set()
    unique = [p for p in photos if not (p["sha256"] in seen or seen.add(p["sha256"]))]
    groups: list[dict[str, Any]] = []
    unsure: list[str] = []
    batch = 40  # keeps each request small; consecutive photos of one item rarely straddle more than one boundary
    for start in range(0, len(unique), batch):
        chunk = unique[start:start + batch]
        key = _cache_key("group", settings, [p["sha256"] for p in chunk])
        result = _cached(key)
        if result is None:
            result = (await provider(settings).group(chunk, settings)).model_dump()
            _remember(key, result)
        assigned: set[int] = set()
        for g in result["groups"]:
            idx = [i for i in g["photo_indexes"] if 0 <= i < len(chunk) and i not in assigned]
            assigned.update(idx)
            if idx:
                groups.append({"photo_ids": [chunk[i]["id"] for i in idx], "label": g["label"]})
        for i in range(len(chunk)):
            if i not in assigned:  # the model skipped a photo: keep it visible rather than lose it
                groups.append({"photo_ids": [chunk[i]["id"]], "label": "Unsorted photo"})
                unsure.append(chunk[i]["id"])
        unsure += [chunk[i]["id"] for i in result["unsure_photo_indexes"] if 0 <= i < len(chunk)]
    return {"groups": groups, "unsure": sorted(set(unsure)), "duplicates": duplicates}
