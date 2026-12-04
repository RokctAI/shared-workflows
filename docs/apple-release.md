# Apple release (iPhone + Mac)

`apple-release.yml` (caller, distributed by The-Rokct-Protocol) and `universal-apple-release.yml` (this repo) build a Flutter app shell for iPhone and Mac on GitHub's macOS
runners, monthly (1st, 06:00 UTC) or by hand (Actions → Apple Release → Run workflow).

**It is off until you switch it on.** Nothing runs on a Mac runner (no paid minutes) until the

The launcher and repos that are not Flutter app shells always skip. Each app repo has its own switch,
so it can be turned on one app at a time.
repository variable `APPLE_RELEASE_ENABLED` is `true`.

## Switch it on

In the app repo: Settings → Secrets and variables → Actions.

### Variables

| Name | Value |
|---|---|
| `APPLE_RELEASE_ENABLED` | `true` to switch on; delete or set anything else to switch off |
| `APPLE_TEAM_ID` | 10-character Team ID (developer.apple.com → Membership) |
| `IOS_BUNDLE_ID` | iPhone bundle ID, e.g. `za.co.rokct.sticks` (must match the App ID and profile) |
| `APPLE_DEVELOPER_NAME` | Name on the Developer ID certificate, e.g. `ROKCT (Pty) Ltd` |
| `APPLE_ORG_PREFIX` | Optional. Org prefix if `ios/`/`macos/` need creating (default `za.co.rokct`) |

### Secrets

| Name | What it is |
|---|---|
| `IOS_P12_BASE64` | Apple Distribution certificate + private key, exported as .p12, base64 |
| `IOS_CERTIFICATE_PASSWORD` | Password of that .p12 |
| `IOS_MOBILEPROVISION_BASE64` | App Store provisioning profile for `IOS_BUNDLE_ID`, base64 |
| `MACOS_DEVELOPER_ID_P12_BASE64` | Developer ID Application certificate + key, .p12, base64 |
| `MACOS_DEVELOPER_ID_P12_PASSWORD` | Password of that .p12 |
| `APP_STORE_CONNECT_KEY_ID` | App Store Connect API key ID (Users and Access → Integrations) |
| `APP_STORE_CONNECT_ISSUER_ID` | Issuer ID shown on the same page |
| `APP_STORE_CONNECT_KEY_P8_BASE64` | The downloaded AuthKey_XXXX.p8, base64 |

`MONOREPO_PAT` (already set) is used to compose the app and fetch `production.env`.

Base64 on Linux: `base64 -w0 file.p12`. Certificates can be made without a Mac: create a CSR
with `openssl`, upload it at developer.apple.com, then combine the downloaded .cer and your key
into a .p12 with `openssl pkcs12 -export`.

## What it does

1. **Compose (Linux):** composes the SDKs, adds `ios/`/`macos/` with `flutter create` if the
   compose did not, fetches `production.env`, and hands the tree to the Mac jobs.
2. **iPhone (macOS runner):** `flutter build ipa` signed for the App Store, then uploads to App
   Store Connect, where it appears in TestFlight.
3. **Mac (macOS runner):** `flutter build macos`, signs with Developer ID (hardened runtime),
   notarises with `notarytool`, staples, and attaches `sticks-macos.zip` to a GitHub release.

Each job fails early with the name of any missing secret.

## Cost

macOS runner minutes on private repos are billed at 10× Linux minutes. One monthly run of both
apps is roughly 30–50 macOS minutes.
