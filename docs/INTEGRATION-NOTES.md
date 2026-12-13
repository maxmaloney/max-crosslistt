# Max Crosslist – integration notes (verified 2026-12-12)

Reference facts checked against the live Depop docs while building. The eBay section is from prior knowledge and still needs checking against a live sandbox.

## Environment
- Windows machine: Python 3.13 and git present. Node, Swift and Docker are NOT installed.
- Backend is therefore Python (FastAPI + SQLite), venv at `backend/.venv` with
  anthropic 2.20, fastapi, uvicorn, httpx[http2], pillow, cryptography, pyjwt, pytest, respx installed.
- iOS code cannot be compiled on this machine; it needs a Mac or a cloud macOS build (e.g. GitHub Actions).

## Depop Selling API (https://partnerapi.depop.com/api-docs/, spec at /api-docs/openapi.yaml)
- PRIVATE API. Access must be requested from business@depop.com. Until approved, Depop must use the manual copy/paste workflow.
- Hosts: `https://partnerapi.depop.com`, staging `https://partnerapi-staging.depop.com`.
- Auth: static partner API key (`Authorization: Bearer pak_...`, right for one personal shop) or OAuth 2.0 auth-code + PKCE (S256).
  - Authorize: `https://www.depop.com/settings/oauth/apps/?response_type=code&client_id&redirect_uri&state&scope&code_challenge&code_challenge_method=S256` (scopes joined with `+`).
  - Token: `POST /api/v1/oauth2/access-token/` form-encoded: grant_type (authorization_code | refresh_token), code, redirect_uri, client_id, client_secret, code_verifier / refresh_token.
  - Access token 1h, refresh token 1y and ROTATES on every refresh (store the new one).
  - Scopes: products_read products_write orders_read orders_write offers_read offers_write shop_read.
- Create/update listing (upsert, idempotent by SKU): `PUT /api/v1/products/by-sku/{sku}/` (SKU max 50 chars) -> `{product_id, slug, sku}`.
  - Required: address{country_code,state}, description, price_currency, price_amount, quantity, pictures[1..8]{url}, department, product_type, condition, brand_name, attributes ({} allowed).
  - Either `national_shipping_cost` OR `depop_shipping{address_id, shipping_provider_id, parcel_size_id, payer: buyer|seller}` (manual shipping mostly unavailable in the US).
  - There is NO title field: the description's first line is the title. Description max 1000 chars, max 5 hashtags, no emails.
  - condition: brand_new, used_like_new, used_excellent, used_good, used_fair.
  - colour (max 2): black grey white brown tan cream yellow red burgundy orange pink purple blue navy green khaki multi silver gold.
  - style (max 3): streetwear sportswear loungewear goth retro boho western indie skater rave costume cosplay grunge emo minimalist preppy avant_garde punk glam regency casual techwear futuristic cottage fairy kidcore y2_k biker gorpcore twee coquette whimsygoth.
  - age (max 1): modern y2k 90s 80s 70s 60s 50s antique. source (max 2): vintage preloved reworked custom handmade deadstock designer repaired.
  - department: womenswear, menswear, kidswear, everything-else. size_set_id + size_id mandatory when the product type has sizes.
  - Taxonomy (product types, size sets, attributes) is at `https://api.depop.com/api/v3/attributes/` and is bot-protected; may need a browser download.
- Remove when sold elsewhere: `POST /api/v1/products/by-sku/{sku}/mark-as-sold/` (stays visible with sold overlay) or `DELETE /api/v1/products/by-sku/{sku}/`.
- Orders: `GET /api/v1/orders/?limit<=200&cursor&from&to`; line_items carry `sku`, `sold_price`; order has seller_receives_amount and fees.
- Webhooks: `POST /api/v1/webhooks/ {url, enabled, event_types}` -> `{webhook_id, secret}` (secret shown once). Events include `v1:order.new`.
  - Verify: `X-Depop-Signature` = hex HMAC-SHA256(secret, f"{X-Depop-Timestamp}.{raw_body}"). Best-effort delivery, so also reconcile via orders.
  - From 2027-01-11 webhook config endpoints need a separate developer API key.
- Pricing: `POST /api/v1/pricing/inspiration/` returns price_prediction{lower_bound, balanced, upper_bound} and similar_sold_items (real sold prices).
- Shipping setup: `GET /api/v1/shop/seller-addresses/`, `GET /api/v1/shop/seller-addresses/{id}/shipping-providers/`.
- Rate limits: creates/full updates 200 per 10s per shop; everything else 6000/min.

## eBay (from prior knowledge – verify in the eBay sandbox)
- Sell Inventory API (inventory_item -> offer -> publish/withdraw), Account API (business policies), Fulfillment API (order polling for sold detection), Taxonomy API (category + aspects), Browse API (active comps).
- Sold comps need the Marketplace Insights API, which is limited-release and needs eBay approval.
- Production keys require a marketplace-account-deletion notification endpoint.

## Claude
- Anthropic Python SDK 2.20: `client.messages.parse(output_format=PydanticModel)` for structured output; `client.beta.messages.parse` also accepts `fallbacks` + `betas`.
- Default model `claude-opus-5-5` ($4/$20 per MTok); cheaper options for the in-app model setting: `claude-sonnet-5-5`, `claude-haiku-5-5`.

## OpenAI (ChatGPT) - the default AI provider
- OpenAI Python SDK 3.68: `client.responses.parse(model, instructions, input, text_format=PydanticModel, reasoning={"effort"}, store=False)` -> `response.output_parsed`.
- Models read from developers.openai.com on 2026-12-12 (per 1M tokens, in/out): `gpt-6.3-astra` $8/$40, `gpt-6.2-sol` $2/$10 (default), `gpt-6.1-terra` $1/$5, `gpt-6-luna` $0.10/$0.50. All take image input and structured outputs. `gpt-6.2-sol` rejects reasoning effort "none"; low/medium/high work on all four.
