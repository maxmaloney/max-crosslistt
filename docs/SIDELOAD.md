# Sideload Max Crosslist onto your iPhone (the simple route)

No Apple Developer account, no cloud server, no monthly cost. Your PC runs the server, GitHub builds the
app for free, and a free tool installs it on your phone.

**What you give up on this route:** the app must be refreshed every 7 days (the install tool can do it
automatically), there are no push notifications, no Share Sheet shortcut, and the app only works while
your PC is on and your phone is on the same Wi-Fi. AI listings, measurements, inventory, sales tracking and
the copy-and-paste listing workflow all work. Automatic eBay/Depop publishing needs the cloud server later
(see SETUP.md).

## Part 1 – Get the app file (once, about 20 minutes)

1. Make a free account at <https://github.com>.
2. Install **GitHub Desktop** from <https://desktop.github.com> and sign in.
3. In GitHub Desktop: **File → Add local repository →** choose `C:\Max Crosslist` **→ "create a repository"
   → Create repository**. Then click **Publish repository**, keep **"Keep this code private"** ticked, and publish.
4. On github.com open the repository → **Actions** tab → **iOS sideload build**. A build starts by itself
   (or click **Run workflow**). It takes about 10 minutes.
5. Green tick: open the run, scroll to **Artifacts**, download **MaxCrosslist-ipa**, and unzip it. You now
   have `MaxCrosslist.ipa`.

   Red cross: the app code has never been compiled before, so errors on the first build are expected.
   Open the failed run, copy what is under **Show compile errors**, and paste it into a Claude Code session
   in this folder to have them fixed. Then click **Push origin** in GitHub Desktop and the build reruns.

## Part 2 – Put it on your iPhone (about 10 minutes)

1. Install **iTunes** and **iCloud** from Apple's website (not the Microsoft Store versions) if you don't
   have them.
2. Install **Sideloadly** from <https://sideloadly.io>.
3. Plug the iPhone into the PC and tap **Trust** on the phone.
4. Open Sideloadly, drag `MaxCrosslist.ipa` into it, type your Apple ID, click **Start**, and enter your
   Apple ID password when Sideloadly asks. It goes to Apple to create a free signing certificate. Using a
   spare Apple ID is a common precaution.
5. On the iPhone: **Settings → General → VPN & Device Management →** your Apple ID **→ Trust**.
6. On the iPhone: **Settings → Privacy & Security → Developer Mode → On**, then restart when asked.

The app expires after 7 days. In Sideloadly, tick **Automatic refresh** (keep the Sideloadly daemon running
and the phone on the same Wi-Fi) or just repeat step 4; your data is on the PC, so nothing is lost.

## Part 3 – Start the server and connect (every time you want to use it)

1. Double-click **`start-server.bat`** in `C:\Max Crosslist`. A window shows a **Server** address and an
   **App token**. If Windows Firewall asks, allow it on private networks. Leave the window open.
2. First time only, to use your ChatGPT plan: double-click **`chatgpt-sign-in.bat`** and sign in in the
   browser. (Already done on this PC on 12 December 2026.)
3. Open Max Crosslist on the phone → **Settings** → type the Server address and App token → **Connect**.
   Allow the "find devices on your local network" prompt.

If it won't connect: check the phone is on the same Wi-Fi (not mobile data or a guest network), turn off
any VPN on the PC, and try the second address if the window lists one.

## Later, if you want the full version

Push notifications, the Share Sheet, 90-day installs and working away from home need the paid Apple
Developer account and the cloud server: see BUILD-IOS.md and SETUP.md.
