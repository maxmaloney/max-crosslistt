# Building and installing the iPhone app from Windows

iPhone apps can only be compiled and signed on macOS. You have a Windows PC, so the Mac has to be borrowed:
either a cloud Mac that builds for you (recommended) or a Mac you can sit at or rent.

> **Read this first.** The Swift code was written on Windows and has not been compiled yet. Expect the first
> cloud build to report some compile errors. Download the `build-log` artifact from the failed run and paste the errors into a
> Claude Code session in this folder to get them fixed; expect one or two rounds.

## What you need either way

- **Apple Developer Program membership**, $99/year, <https://developer.apple.com/programs/>.
  Required for TestFlight, push notifications and installs that last longer than 7 days.
- A bundle identifier of your own. Edit [ios/project.yml](../ios/project.yml):
  1. Replace `com.maxcrosslist.app` everywhere with something unique, such as `com.yourname.maxcrosslist`
     (the share extension becomes `com.yourname.maxcrosslist.share`).
  2. Replace `group.com.maxcrosslist.app` with `group.com.yourname.maxcrosslist`, and make the same change to
     the `groupID` constant in `ios/MaxCrosslist/Core/AppState.swift` and `ios/ShareExtension/ShareViewController.swift`.
  3. Set `APNS_BUNDLE_ID` on the server to the new bundle identifier.

## Option A (recommended): GitHub builds it, TestFlight installs it

No Mac required at any point.

### One-time setup

1. Put the project on GitHub (a private repository is fine). Install Git and the GitHub CLI, then from the
   project folder:

   ```powershell
   git init
   ```

   ```powershell
   git add .
   ```

   ```powershell
   git commit -m "Max Crosslist"
   ```

   ```powershell
   gh repo create max-crosslist --private --source . --push
   ```

   The **iOS build** workflow runs automatically and confirms the code compiles and the tests pass.

2. In the Apple Developer portal (<https://developer.apple.com/account/resources>):
   - **Identifiers → App Groups → +**: create your group identifier.
   - **Identifiers → App IDs → +**: create the app ID with *Push Notifications* and *App Groups* enabled, and
     a second one for the share extension with *App Groups* enabled. Assign both to the group.

3. In App Store Connect (<https://appstoreconnect.apple.com>):
   - **Apps → + → New App**: platform iOS, choose your bundle identifier. This is only a TestFlight home;
     you never have to publish to the App Store.
   - **Users and Access → Integrations → App Store Connect API → +**: create a key with the **Admin** role.
     Download the `.p8` file and note the **Key ID** and **Issuer ID**.

4. In your GitHub repository: **Settings → Secrets and variables → Actions → New repository secret**, add:

   | Secret | Value |
   |---|---|
   | `APPLE_TEAM_ID` | your Team ID |
   | `ASC_KEY_ID` | the API key's Key ID |
   | `ASC_ISSUER_ID` | the Issuer ID |
   | `ASC_PRIVATE_KEY` | the full contents of the `.p8` file |

### Every build

1. GitHub → **Actions → iOS TestFlight → Run workflow**. Enter a build number higher than the last one.
2. After about 15 minutes the build appears in App Store Connect → your app → **TestFlight**. The first build
   also needs the export-compliance question answered (the app declares it uses no non-exempt encryption).
3. Add yourself under **Internal Testing**, install the **TestFlight** app on your iPhone, and install
   Max Crosslist from it. TestFlight builds last 90 days; run the workflow again to refresh.

## Option B: a Mac you can use (borrowed, or rented by the hour)

Rented cloud Macs such as MacinCloud or MacStadium give you a remote macOS desktop from Windows.

1. Install Xcode from the Mac App Store, then:

   ```bash
   brew install xcodegen
   cd ios && xcodegen generate && open MaxCrosslist.xcodeproj
   ```

2. In Xcode, select each target → **Signing & Capabilities** → choose your team.
3. Plug in the iPhone (or pair it over Wi-Fi), choose it as the run destination, and press **Run**.
4. For TestFlight from the Mac: **Product → Archive → Distribute App → TestFlight**.

### Free Apple ID (no $99) – limited

A free Apple ID can install onto your own phone from Xcode on a Mac, with real limits: the app stops
opening after 7 days until you reinstall, push notifications are not available (delete the
`aps-environment` line from `ios/project.yml` or the build will not sign), and there is no TestFlight.
Sold alerts would then only show in the in-app activity log.

## After installing

Open the app → **Settings** → enter your server address and app token → **Connect**.
For the Share Sheet: in Photos, select pictures → Share → **Max Crosslist** (the first time, tap **More**
at the end of the app row and enable it).
