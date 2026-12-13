# Sign in with ChatGPT

Max Crosslist can run its AI on your ChatGPT plan instead of a paid API key, using OpenAI's official
"Sign in with ChatGPT" feature (<https://developers.openai.com/siwc>). You sign in on ChatGPT's own page in
your browser; the app never sees your password.

## Before you try it

- **You need ChatGPT Plus or Pro.** OpenAI's docs name those two plans as eligible.
- **OpenAI may not allow it for this app yet.** Their docs say plan usage is available to open-source
  partners and selected private clients, and that the feature is in a limited trial. Max Crosslist is a
  private personal app, so the sign-in may be refused. If it is, nothing is changed and you can either use an
  API key (see [CREDENTIALS.md](CREDENTIALS.md)) or apply at <https://openai.com/form/sign-in-with-chatgpt-interest/>.
- **AI requests count toward your plan's limits.** On Plus, the five-hour usage limit is shared across every
  app that uses your plan, including ChatGPT itself.
- **This has not been run against the real service.** It was built from OpenAI's documentation and tested
  against a stand-in. Your first sign-in is the real test.

## Sign in (about two minutes, on your PC)

Your server must already be deployed (SETUP.md step 2). From the project folder:

```powershell
backend\.venv\Scripts\python backend\tools\chatgpt_signin.py --server https://<name>.fly.dev
```

1. Paste your Max Crosslist **app token** when asked (typing is hidden).
2. Your browser opens ChatGPT's sign-in page. Sign in and approve Max Crosslist using your ChatGPT plan.
3. The terminal prints "Signed in as ...". Done.

In the iPhone app, Settings → AI now shows **ChatGPT: Signed in**.

The helper has to run on a computer because ChatGPT's sign-in finishes by returning to `http://127.0.0.1`,
which a phone app cannot receive. You do this once; the server renews the sign-in by itself every day.

## What is stored where

| Where | What |
|---|---|
| Your server | The ChatGPT access and refresh tokens, encrypted in the database |
| Your PC (`%USERPROFILE%\.maxcrosslist\chatgpt-signin.json`) | The app registration ID and your email, so a later sign-in is quicker. No tokens. |
| The iPhone app | Nothing |

## When something goes wrong

| Message | Meaning |
|---|---|
| "ChatGPT plan usage was not approved" | You declined, or OpenAI has not enabled plan usage for this app or account. |
| "signed in, but ChatGPT plan usage was not granted" | Sign-in worked but the plan permission was not included. Same causes as above. |
| "reached your ChatGPT plan's usage limit" (in the app) | Wait for the limit to reset; see chatgpt.com/settings/usage. |
| "ChatGPT sign-in expired" (app or notification) | Run the helper again. This happens if you disconnect the app in ChatGPT settings or the server was off for over 30 days. |

To use a different ChatGPT account, add `--new` to the command. To stop using your plan, tap
**Sign Out of ChatGPT** in the app's settings, and also remove Max Crosslist under ChatGPT → Settings → Apps.

## How the server chooses

1. Signed in with ChatGPT → uses your plan. If the plan refuses a request, the error is shown; it never
   silently switches to paid API billing.
2. Otherwise, `OPENAI_API_KEY` if set.
3. Otherwise AI features report that ChatGPT is not set up.
