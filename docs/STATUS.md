# What is tested, what is not, and what needs approval

Written 12 December 2026. Nothing below is overstated: if it says "not tested", treat it as unproven.

## Verified by running it

The server was started for real and its automated test suite passes (32 tests, `backend/tests`). The tests
use a real database and the real application code; only the AI and the eBay/Depop HTTP endpoints are
simulated. They cover:

| Area | What the tests prove |
|---|---|
| Measurement formatting | `24"`, `22.5"`, `21.25"`; comma decimals; rejects zero, negatives and text |
| Measurement screens | Tops, bottoms and non-clothing get the right fields; custom fields work |
| Depop layout | Title, measurements directly below, paragraph, exactly five hashtags; matches your example character for character |
| eBay layout | Title never over 80 characters; measurements at the bottom; no hashtags; numbers the AI wrote are discarded in favour of yours |
| Skipping | The measurement block disappears from both listings |
| Limits and cleanup | Depop 1,000-character cap; emojis, email addresses and stray hashtags removed |
| Never fabricating | Unknown attributes stay empty; low-confidence ones become questions for you |
| Duplicate publishing | Tapping Crosslist twice, five simultaneous requests, and retry-after-partial-failure each create exactly one listing per marketplace |
| Failure handling | One marketplace failing leaves the other live; the error is explained; retry does not re-post the one that worked |
| Sold sync | A sale on eBay removes the Depop listing and a sale on Depop withdraws the eBay offer, once, even if the sale is reported repeatedly |
| Failed removal | You get an urgent alert, the item shows under "Needs attention", and the server keeps retrying |
| Manual listings | Tracked as active; you are told to remove them by hand when the item sells elsewhere |
| Depop webhooks | Signature check; forged and replayed (old) requests are rejected |
| Security | Every data endpoint needs the app token; marketplace sign-ins are encrypted in the database; listing photos use unguessable links |
| Scheduling, bulk, duplicate, delete | Scheduled listings publish once; bulk grouping, creation and publishing; live listings block deletion |
| Dashboard | Confirmed and estimated profit are kept separate; date filters work |
| AI cost control | Repeat analysis and generation use the cache; only Regenerate calls the AI again |

The app's data models were also checked by script against real responses captured from the server, with no
mismatches.

The Swift code was also read through by a second, independent reviewer looking for compile errors and
crashes. It found two compile errors and one crash on unusual input; all three are fixed. That is a reading,
not a compile, so it lowers the risk of the first build failing without removing it.

## Not verified yet

| Item | Why | What it means for you |
|---|---|---|
| **The iPhone app has never been compiled.** | No Mac or Swift compiler on this Windows PC. | The first cloud build will likely show compile errors to fix. Until it builds, no screen has been seen running. |
| Live ChatGPT calls | No API key was available here. | A test sends a real request through the official OpenAI SDK to a local stand-in and checks its shape and the strict output schema, so the plumbing is exercised. The model names (`gpt-6.2-sol` etc.) were read from OpenAI's model pages today. The first real analysis is still the real test of the prompts and of accuracy on vintage pieces. |
| **Sign in with ChatGPT** | Needs your ChatGPT account, and OpenAI limits the feature to open-source partners and selected private clients. | Built from OpenAI's documentation and tested against a stand-in: sign-in request, token renewal, expiry handling and the streaming request format all pass. Whether OpenAI accepts the sign-in for this app, and whether that route accepts photo input with structured answers, is unknown until you try it. If structured answers are refused, the server falls back to plain JSON automatically. |
| Live eBay publishing, order polling, category and condition lookups | Needs your eBay keys and seller account. | Written from eBay's API documentation as I know it, not from a live run. Use the eBay **sandbox** first (`EBAY_ENV=sandbox`). Condition codes for clothing and required item specifics are the likeliest places to need adjustment. |
| Live Depop publishing, orders, webhooks, pricing data | The API is private until Depop approves you. | Request and response shapes were taken from Depop's current published specification, but no call has been made. Ask Depop for staging access and test there first. |
| eBay and Depop sign-in screens end to end | Need real keys. | — |
| Push notifications | Need your Apple key and a signed app. | Until set up, alerts appear in Settings → Activity log only. |
| The Fly.io deployment and the TestFlight workflow | Need your accounts. | Standard configurations, but unrun. |

## Waiting on someone else's approval

| Feature | Blocked on | Meanwhile |
|---|---|---|
| Automatic Depop listing, sold detection and removal | Depop granting Selling API access | Manual copy-and-list workflow; removal alerts tell you to delete by hand |
| Depop's own price prediction and similar sold items | Same | AI estimate, labelled as such |
| Verified eBay sold prices and links | eBay Marketplace Insights API (limited release) | Active-listing comparisons with real links, plus a one-tap eBay sold search |
| Automatic eBay listing and sync | eBay developer account + production keys | Manual workflow |

## Where the build differs from the brief

- **ChatGPT sign-in runs on your PC, not the phone.** ChatGPT's sign-in must finish in a desktop browser.
- **AI provider:** ChatGPT (OpenAI) by default; Claude models are selectable in Settings if you also add an Anthropic key.
- **eBay sold detection** checks for new orders every 3 minutes rather than receiving an instant webhook. Depop uses a webhook plus polling as a backstop.
- **Cropping** offers auto-crop to the item, square and 4:5 presets, not a free-drag crop box.
- **Share Sheet:** shared photos land in an inbox; open the app and tap "Import shared photos" on the Create screen.
- **Scheduling** only works for marketplaces connected by API (a manual listing cannot post itself).
- **eBay shipping method, handling time and returns** come from your eBay business policies, which you select in the app, rather than being typed into the app.
- **Listing status sync** covers sales. If you end or edit a listing directly in the eBay or Depop app, this app will not notice.
- **Offline drafts** save your photos on the phone; identification and listing generation need a connection.
- **Rarity, demand and price trend** are only shown when there is evidence (verified sold data); otherwise they are left blank rather than guessed.
- **Single user:** the server is built for one seller with one account per marketplace.
