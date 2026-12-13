# Setup: from zero to your first listing

Do these in order. Steps 1–3 get you a working app with AI listings and the manual copy-and-list workflow.
Steps 4–6 switch on automation as each approval comes through.

| Step | What | Time | Cost |
|---|---|---|---|
| 1 | ChatGPT access: sign in with your plan, or an API key | 5 min | your plan, or pay per use |
| 2 | Deploy the server | 20 min | about $3–6 / month |
| 3 | Build and install the iPhone app | 1–2 hours the first time | $99 / year Apple Developer |
| 4 | eBay keys and account connection | 30 min + eBay review | free |
| 5 | Depop API access | waiting on Depop | free |
| 6 | Push notifications | 10 min | included in Apple Developer |

Send the Depop access request (step 5) first. It has the longest wait.

## 1. ChatGPT access

**Option A: sign in with your ChatGPT Plus or Pro plan.** No key needed now. Deploy the server in step 2
without `OPENAI_API_KEY`, then follow [CHATGPT-SIGNIN.md](CHATGPT-SIGNIN.md). OpenAI may not permit this for
a private app yet; if the sign-in is refused, use option B.

**Option B: an API key.** Create a key at <https://platform.openai.com/api-keys> and add a little credit under Billing. This is the
developer API, which is billed separately from a ChatGPT Plus subscription. You will paste the key into the
server settings in step 2. It never goes in the app.

## 2. Deploy the server (Fly.io, from Windows)

Any host that runs a Docker container with a persistent disk works. These steps use Fly.io because it is
cheap and needs no server administration.

1. Install the Fly CLI and sign up:

   ```powershell
   powershell -Command "iwr https://fly.io/install.ps1 -useb | iex"
   ```

   ```powershell
   fly auth signup
   ```

2. Create the app and its disk. Pick your own app name when asked; it becomes `https://<name>.fly.dev`.

   ```powershell
   cd backend
   ```

   ```powershell
   fly launch --copy-config --no-deploy
   ```

   ```powershell
   fly volumes create data --size 1
   ```

3. Generate the two secrets the server needs:

   ```powershell
   .venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```

   ```powershell
   .venv\Scripts\python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

   The first is your **app token** (you type it into the iPhone app once). The second encrypts marketplace
   sign-ins in the database. Keep both somewhere safe, such as a password manager.

4. Store the secrets on Fly and deploy. Replace each `...`:

   ```powershell
   fly secrets set APP_API_TOKEN=... ENCRYPTION_KEY=... OPENAI_API_KEY=... PUBLIC_BASE_URL=https://<name>.fly.dev
   ```

   Leave out `OPENAI_API_KEY=...` if you are going to sign in with ChatGPT instead.

   ```powershell
   fly deploy
   ```

5. Check it: open `https://<name>.fly.dev/health` in a browser. You should see `{"ok":true}`.

Every setting is listed with comments in [backend/.env.example](../backend/.env.example). Add more later with
`fly secrets set NAME=value`; the server restarts on its own.

**Back up** your data now and then: `fly ssh sftp get /data/maxcrosslist.db`.

## 3. Build and install the iPhone app

Follow [BUILD-IOS.md](BUILD-IOS.md). When the app opens, go to **Settings**, enter your server address and
app token, and tap **Connect**.

You can now create listings. With no marketplace connected, Crosslist takes you to the manual workflow:
copy each field, open the marketplace, paste, tap **I've Listed It**.

## 4. eBay

Follow the eBay section of [CREDENTIALS.md](CREDENTIALS.md), then in the app: **Settings → Connect eBay**.
Under **Settings → eBay settings**, pick your shipping, payment and return policies and Best Offer rules.

## 5. Depop

Follow the Depop section of [CREDENTIALS.md](CREDENTIALS.md). Once the key is on the server:
**Settings → Connect Depop** (this also registers the sold-item webhook and loads Depop's category list),
then **Settings → Depop settings** to choose your ship-from address and parcel size.

## 6. Push notifications

Follow the Apple Push section of [CREDENTIALS.md](CREDENTIALS.md), then in the app tap
**Settings → Turn On Notifications**.

## Everyday use

1. Tap **Create Listing** (the big centre button).
2. Take or choose photos. Include the tags.
3. Check anything the AI asks you to confirm, type the measurements (or Skip).
4. Review both listings and the three suggested prices.
5. Tap **Crosslist**.

For a haul, use **Bulk mode** on the same screen: pick all the photos at once, fix the groups if needed,
enter measurements per item, and crosslist everything together.
