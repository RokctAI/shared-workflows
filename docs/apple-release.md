# Apple release (iPhone + Mac)

`apple-release.yml` (distributed to every repo by The-Rokct-Protocol) calls
`universal-apple-release.yml` here. It builds a Flutter app shell for iPhone and Mac on GitHub's
macOS runners, monthly (1st, 06:00 UTC) or by hand (Actions → Apple Release → Run workflow).

**It is off until you switch it on, one app at a time.** In that app's repo:
Settings → Secrets and variables → Actions → Variables → `APPLE_RELEASE_ENABLED` = `true`.
The launcher and repos that are not app shells always skip. While off, no macOS minutes are used.

## Keys

All Apple values live in **RokctAI/Occultation `.env/production.env`**, like the Google service
files, below the `END_FLUTTER` marker so they are never built into an app. The step-by-step guide
for getting each one without a Mac is **Occultation `.env/APPLE_SETUP.md`**.

| Entry | Used for |
|---|---|
| `APPLE_TEAM_ID` | Signing team |
| `APP_STORE_CONNECT_KEY_ID` | API key ID |
| `APP_STORE_CONNECT_ISSUER_ID` | API issuer ID |
| `APP_STORE_CONNECT_KEY_P8_BASE64` | The .p8 key, base64 on one line |
| `<APP>_IOS_PACKAGE_NAME` | Bundle ID per app (already in production.env) |

No certificates or provisioning profiles are stored. Signing is cloud-managed: xcodebuild uses the
API key (`-allowProvisioningUpdates`) to create and refresh the iPhone distribution and Mac
Developer ID certificates and profiles itself. The key needs the **Admin** role for that.

## What it does

1. **Compose (Linux):** composes the SDKs, adds `ios/`/`macos/` with `flutter create` if missing,
   fetches `production.env` and `GoogleService-Info.plist` from Occultation.
2. **iPhone (macOS runner):** archives with automatic signing and uploads to App Store Connect,
   where the build appears in TestFlight.
3. **Mac (macOS runner):** archives, exports with Developer ID, notarises, staples, and attaches
   `<app>-macos.zip` to a GitHub release.

Each job fails early naming any empty entry.

## Cost

macOS runner minutes on private repos are billed at 10× Linux minutes. One monthly run of both
apps is roughly 30–50 macOS minutes per app.
