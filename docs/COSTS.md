# Estimated running costs

These are estimates from published prices at the time of writing (December 2026). Check each provider's
pricing page before relying on them.

## Fixed

| Item | Cost | Notes |
|---|---|---|
| Server (Fly.io, 1 small always-on machine + 1 GB disk) | about $3–6 / month | Must stay on for sold-item sync. Any $5 VPS works too. |
| Apple Developer Program | $99 / year (about $8.25 / month) | Needed for TestFlight and push notifications. |
| eBay developer account and APIs | $0 | Normal seller fees still apply to sales. |
| Depop Selling API | $0 | Normal seller fees still apply to sales. |
| GitHub Actions cloud Mac builds | $0 for a public repo | Private repos get a monthly free allowance; macOS minutes count 10x, so roughly 10–20 builds a month are free. |

## Per listing: AI

If you sign in with your ChatGPT plan ([CHATGPT-SIGNIN.md](CHATGPT-SIGNIN.md)), AI requests come out of that
plan's usage allowance instead and the per-item prices below do not apply. The prices below are for an API key.

Each new item makes three ChatGPT calls: identify (photos in), write both listings, estimate a price.
Photos are downscaled before sending, and results are cached so reopening or retrying an item costs nothing.

| Model (Settings → AI) | Rough cost per item (6 photos) | 100 items / month |
|---|---|---|
| GPT-6.2 Sol (default) | $0.08–0.15 | $8–15 |
| GPT-6.3 Astra (most capable) | $0.35–0.55 | $35–55 |
| GPT-6.1 Terra | $0.04–0.08 | $4–8 |
| GPT-6 Luna (cheapest) | about $0.01 | about $1 |

These are rough: they assume about 19,000 tokens in and 7,000 out per item, and OpenAI counts image tokens
its own way. Your OpenAI usage page shows the real figure after the first few items.

Tapping **Regenerate** costs one more "write listings" call (a few cents on Sol). Bulk photo sorting adds a
small amount per batch because it uses small thumbnails.

Ways to spend less: keep Sol for everyday items and switch to Astra only for pieces where era and
authenticity details matter; upload 4–6 well-chosen photos instead of 12; set Thoroughness to Fast.

## Typical month

| Volume | GPT-6.2 Sol (default) | GPT-6.3 Astra |
|---|---|---|
| 50 items | about $18 | about $35 |
| 200 items | about $35 | about $100 |

(Server + Apple membership + AI. Marketplace selling fees are separate and are tracked in the app's dashboard.)
