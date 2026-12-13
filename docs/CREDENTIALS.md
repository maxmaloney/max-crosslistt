# API credentials

Every key goes on the **server** as a secret (`fly secrets set NAME=value`). Nothing goes in the app or the
source code. `<server>` below means your server address, for example `https://max-crosslist.fly.dev`.

## ChatGPT / OpenAI (required)

You can skip the API key if you sign in with your ChatGPT plan instead: see [CHATGPT-SIGNIN.md](CHATGPT-SIGNIN.md).

| Secret | Where it comes from |
|---|---|
| `OPENAI_API_KEY` | <https://platform.openai.com/api-keys> (add credit under Billing; a ChatGPT Plus subscription does not include API use) |

The default model is `gpt-6.2-sol`. Change it in the app under Settings → Listing defaults → AI, or set
`AI_MODEL` on the server. Photos and listings are sent with storage turned off (`store: false`).

Optional: the app can also use Claude models. Set `ANTHROPIC_API_KEY` (<https://console.anthropic.com>) and
pick a Claude model in the same settings screen.

## eBay

1. Sign up at <https://developer.ebay.com> and wait for the developer account to be approved.
2. **Application Keys → Production → Create a keyset.**
3. eBay will not enable production keys until you handle *Marketplace Account Deletion* notices:
   - Invent a verification token: 32–80 letters and numbers. Save it as `EBAY_VERIFICATION_TOKEN` and deploy.
   - In the developer portal under **Alerts & Notifications**, enter the endpoint
     `<server>/webhooks/ebay/account-deletion` and the same token, then save. eBay calls the endpoint to verify it.
4. **User Tokens → Get a Token from eBay via Your Application → Add eBay Redirect URL.**
   - Set **Your auth accepted URL** to `<server>/oauth/ebay/callback`.
   - Copy the **RuName** it gives you.
5. Set the secrets:

| Secret | Value |
|---|---|
| `EBAY_CLIENT_ID` | App ID (Client ID) |
| `EBAY_CLIENT_SECRET` | Cert ID (Client Secret) |
| `EBAY_RUNAME` | the RuName from step 4 |
| `EBAY_VERIFICATION_TOKEN` | the token from step 3 |

6. On your **seller** account, opt in to business policies and create one shipping, one payment and one
   return policy at <https://www.ebay.com/bp/manage>. Listings created through the API require them.
7. In the app: Settings → Connect eBay.

To try things safely first, create **Sandbox** keys instead and also set `EBAY_ENV=sandbox`.

### Verified sold prices (optional, needs approval)

eBay only exposes sold-item data through the **Marketplace Insights API**, which is limited release. Apply
through the developer portal's support/application-growth channels. If you are approved, set
`EBAY_INSIGHTS_ENABLED=true`. Until then pricing uses active listings and a clearly labelled AI estimate,
plus a link that opens eBay's sold search for you to check by hand.

## Depop

Depop's Selling API is **private**. Email **business@depop.com**, say you want Selling API access to manage
your own shop from a personal tool, and include your shop username.

They will issue one of:

| You receive | Secrets to set |
|---|---|
| A partner API key (`pak_...`): the usual case for one shop | `DEPOP_API_KEY` |
| An OAuth client | `DEPOP_CLIENT_ID`, `DEPOP_CLIENT_SECRET`, and ask them to register the redirect URL `<server>/oauth/depop/callback` |

Also worth knowing:

- From **11 January 2027** Depop requires a separate *developer API key* to register webhooks. When you have
  one, set `DEPOP_DEVELOPER_API_KEY`. Without a webhook, sales are still found by polling every few minutes.
- To test before going live, ask for staging credentials and set `DEPOP_ENV=staging`.
- Depop's category and size list has bot protection. If **Download Depop Category List** fails in the app,
  open <https://api.depop.com/api/v3/attributes/> in a browser, save the page as a `.json` file to iCloud
  Drive, and use **Import Category File** in Settings.

## Apple Push Notifications

Requires the paid Apple Developer Program.

1. <https://developer.apple.com/account> → **Keys** → **+** → tick **Apple Push Notifications service (APNs)** → Continue → Download the `.p8` file (one chance only).
2. Note the **Key ID** on that page and your **Team ID** (top right of the account page).
3. Set the secrets:

| Secret | Value |
|---|---|
| `APNS_KEY_ID` | the Key ID |
| `APNS_TEAM_ID` | your Team ID |
| `APNS_BUNDLE_ID` | the app's bundle identifier from `ios/project.yml` |
| `APNS_PRIVATE_KEY` | the full text of the `.p8` file, with each line break written as `\n` |
| `APNS_SANDBOX` | `false` for TestFlight builds, `true` for builds run straight from Xcode |

## If a key leaks

Rotate it at the provider, set the new value with `fly secrets set`, and for marketplace keys reconnect the
account in the app. Changing `APP_API_TOKEN` signs the app out until you enter the new token.
Changing `ENCRYPTION_KEY` invalidates saved marketplace sign-ins; reconnect them afterwards.
