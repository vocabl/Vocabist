# External provider configuration

Every external provider is optional. Without one, the features that depend on it show an
honest "not available" state and their fallback; nothing else in the app is blocked.

All settings are environment variables on the **backend** service (Render Dashboard, or a
local `.env` that is never committed). None of them belong in the mobile app. Do not put real
values in this repository, in tickets or in chat.

## Checking what is configured

- **Administrators:** Admin → *Provider readiness* (`GET /api/admin/providers/readiness`).
  For each provider it shows whether it is configured, the names of missing settings, other
  requirements (for example `ffmpeg`), the features it powers and what happens without it.
- **The app:** `GET /api/capabilities` returns booleans only (`ai_coach`, `ai_feedback`,
  `translation`, `generated_audio`, `speaking_assessment`, `semantic_search`,
  `visual_capture_ai`, `purchases`, `google_sign_in`, `password_reset_email`).
- **Load balancer:** `GET /readyz` reports `database` and `nvidia_configured`.

These endpoints check that settings are *present*. They never return a value, prefix, length
or hash of a secret, and they do not call the providers. To confirm that NVIDIA models answer,
use the model ping on Admin → *Providers & Models*.

## Settings

| Provider | Variables | Powers | Without it |
|---|---|---|---|
| NVIDIA API | `NVIDIA_API_KEY` (secret); optional `NVIDIA_API_BASE_URL` | AI Coach, AI sentence and reply feedback, translation, semantic search, Learn From Anything photo extraction, admin generation | Verified checks only for sentences and replies; rule-based learning path copy; text search; translation and AI Coach show "not available"; photo capture points to paste/PDF import (PDF and pasted text need no key) |
| NVIDIA Riva TTS | `NVIDIA_API_KEY`; optional `NVIDIA_NVCF_GRPC_URI` (default `grpc.nvcf.nvidia.com:443`), `TTS_VOICE`; Python package `nvidia-riva-client` (in `requirements.txt`) | Generated pronunciation audio | Dictionary audio where it exists, otherwise the device's speech voice |
| Azure AI Speech | `AZURE_SPEECH_KEY` (secret), `AZURE_SPEECH_REGION` (for example `westeurope`); `ffmpeg` on the server for Android recordings (installed by the `Dockerfile`) | Pronunciation scores in Speaking Studio and spoken scenario replies | Speaking Studio is listen-and-repeat with model audio. The microphone is never requested, nothing is recorded and no score is shown |
| RevenueCat | `REVENUECAT_SECRET_API_KEY` (secret), `REVENUECAT_WEBHOOK_AUTH` (secret), optional `REVENUECAT_ENTITLEMENT_ID` (default `pro`) | Verifying purchases, renewal and cancellation webhooks | Purchases cannot be verified; administrator grants still give Pro |
| Email (Resend) | `EMAIL_PROVIDER=resend`, `RESEND_API_KEY` (secret), `EMAIL_FROM` | Password reset email | Reset emails are not sent; the server logs that sending is disabled, without content |
| Google sign-in | `GOOGLE_OAUTH_CLIENT_IDS` (comma-separated client IDs) | Sign in with Google | Email and password sign-in |
| Admin allowlist | `ADMIN_EMAILS`, optional `ADMIN_USER_IDS` | Admin screens | No one can open the admin screens (the app redirects to Profile) |

Details: Azure in `docs/PRONUNCIATION_STUDIO.md`, purchases in `docs/SUBSCRIPTIONS.md`,
email in `docs/PASSWORD_RESET.md`, secret handling in `docs/SECRETS.md`.

## Turning a provider on

1. Create the credential in the provider's console (least privilege; a separate key per
   environment).
2. Add the variables to the backend service in the Render Dashboard. Do not commit them.
3. Redeploy or restart the backend so the process reads them.
4. Open Admin → *Provider readiness* and confirm the provider shows *Configured*.
5. Try the feature once in the app (for Azure: Speaking practice should now show *Record*).

Turning a provider off is the reverse: remove the variables and restart. The app falls back
on the next `/capabilities` read (cached for up to 10 minutes on the device).
