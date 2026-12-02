# Mobile builds and store release (Expo SDK 57, EAS)

Vocabist is an Expo / React Native app (`frontend/`). Identifiers:

| | Value |
|---|---|
| iOS bundle identifier | `com.vocabist.app` |
| Android application ID | `com.vocabist.app` |
| URL scheme (deep links) | `vocabist://` |
| Version | `1.0.0` (build numbers managed remotely by EAS, `autoIncrement` on production) |

The identifiers changed from the inherited `com.vocably.app` / `vocably` because the
app had never been published under them. Confirm `com.vocabist.app` is free in App
Store Connect and Play Console before the first upload; change both places in
`app.json` if not.

## Build profiles (`frontend/eas.json`)

| Profile | Android | iOS | Use |
|---|---|---|---|
| `development` | APK with dev client | internal (device) dev client | Day-to-day development on a real phone with fast refresh |
| `preview` | installable APK | internal ad-hoc build | Install on your own phones / testers |
| `production` | App Bundle (AAB) | App Store build | Play internal testing and TestFlight / App Store |

`eas submit --profile production` sends Android builds to the Play **internal**
track as a draft, never to production.

## Environment

The only build-time setting is the API URL. It is public (not a secret):

```
cd frontend
npx eas-cli env:create --environment preview    --name EXPO_PUBLIC_BACKEND_URL --value https://<cloud-run-url> --visibility plaintext
npx eas-cli env:create --environment production --name EXPO_PUBLIC_BACKEND_URL --value https://<cloud-run-url> --visibility plaintext
npx eas-cli env:create --environment development --name EXPO_PUBLIC_BACKEND_URL --value http://<your-LAN-IP>:8001 --visibility plaintext
```

Optional, to show "Continue with Google" (also set `GOOGLE_OAUTH_CLIENT_IDS` on the
API): `EXPO_PUBLIC_GOOGLE_IOS_CLIENT_ID`, `EXPO_PUBLIC_GOOGLE_ANDROID_CLIENT_ID`,
`EXPO_PUBLIC_GOOGLE_WEB_CLIENT_ID`. Without them the button is hidden and email sign-in
works as before. No NVIDIA or Supabase key is ever needed in the app.

## One-time account setup (external)

1. **Expo account**: `npx eas-cli login`, then `npx eas-cli init` in `frontend/`
   (writes the project ID into `app.json`).
2. **Android**: on the first `eas build -p android`, let EAS generate and store the
   upload keystore (recommended). For Play: a Google Play Console developer account
   (one-time USD 25), create the app `com.vocabist.app`, upload the first AAB
   manually to Internal testing, then use `eas submit`.
3. **iOS**: Apple Developer Program membership (USD 99/year). EAS creates the
   certificates and provisioning profiles on the first `eas build -p ios`. Create
   the app in App Store Connect with bundle ID `com.vocabist.app`.
   For ad-hoc preview builds, register test devices with `npx eas-cli device:create`.

## Commands

```
cd frontend
npx eas-cli build --profile preview -p android      # installable APK (link + QR code)
npx eas-cli build --profile development -p android  # dev-client APK
npx eas-cli build --profile production -p android   # AAB for Play
npx eas-cli build --profile production -p ios       # App Store / TestFlight build
npx eas-cli submit --profile production -p ios      # upload to TestFlight
npx eas-cli submit --profile production -p android  # Play internal track (draft)
```

## Server address in preview builds

The app reads its API address from `EXPO_PUBLIC_BACKEND_URL` at build time. Preview
builds can also be pointed at a server on the device: Welcome screen → Server
settings (bottom link) → enter the address → **Check and connect**. The address is
saved only if `GET <address>/api/` answers as a Vocabist server. When no address is
set, the welcome screen says so and sign-up/sign-in are unavailable instead of
failing silently.

Until Cloud Run is deployed, test a phone against your PC with
`deploy\dev-tunnel.ps1`: it starts the local API and prints a temporary
`https://….trycloudflare.com` address to paste into Server settings.

## Local Android build (no EAS)

Requires JDK 17, Android SDK (platform 36, build-tools, NDK as requested by Gradle)
and `ANDROID_HOME`:

```
cd frontend
npx expo prebuild -p android --clean
cd android && gradlew assembleRelease
```
The APK is in `android/app/build/outputs/apk/release/`. Release signing for a store
upload must use the EAS-managed or your own upload keystore (never commit it;
`*.jks`/`*.keystore` are git-ignored).

## Permissions

| Platform | Permission | Why |
|---|---|---|
| iOS | Camera (`NSCameraUsageDescription`) | Visual Capture: photograph a page to extract vocabulary |
| iOS | Photo library (`NSPhotoLibraryUsageDescription`) | Visual Capture: choose an existing photo |
| Android | `CAMERA`, `READ_MEDIA_IMAGES` | Same as above |
| Android (from expo-audio) | `MODIFY_AUDIO_SETTINGS`, `FOREGROUND_SERVICE(_MEDIA_PLAYBACK)` | Pronunciation playback |
| both | Microphone | **Not requested.** `RECORD_AUDIO` is explicitly blocked; the app never records |

Network access (`INTERNET`) is implicit. No location, contacts, tracking or ads.
