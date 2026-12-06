# Password reset

For email-and-password accounts. Uses the existing database-backed sessions and
bcrypt hashing (`backend/passwords.py`). No JWT, no Supabase Auth.

## Flow

1. Login screen -> **Forgot password?** -> enter email -> **Send reset link**
   (`POST /api/auth/password-reset/request`). The app always shows "Check your email"
   with the same wording, whether or not the address is registered.
2. The email links to `https://<api>/reset-password#token=<token>`. That page offers
   **Open in the Vocabist app** (`vocabist://reset-password?token=...`) and a fallback
   form to set the password in the browser.
3. The app's Reset password screen checks the link (`POST .../validate`), then sets
   the new password (`POST .../confirm`). On success: "Password updated" -> **Back to log in**.

## API

| Endpoint | Body | Answer |
|---|---|---|
| `POST /api/auth/password-reset/request` | `{email}` | Always `200 {"ok": true, "message": ...}`; `429` when rate-limited; `422` if not an email address |
| `POST /api/auth/password-reset/validate` | `{token}` | `200 {"valid": true\|false}` |
| `POST /api/auth/password-reset/confirm` | `{token, new_password}` | `200 {"ok": true}`; `400` invalid, used or expired link; `422` password rules |
| `GET /reset-password` | | HTML landing page for the emailed link |

## Security

| Property | How |
|---|---|
| Unguessable tokens | `secrets.token_urlsafe(32)`, 256 bits |
| Hash only in the database | `password_reset_tokens.token_hash` = SHA-256 hex; the token exists only in the email |
| Short life | 30 minutes (`PASSWORD_RESET_TTL_MINUTES`, 5 to 120) |
| Single use | `confirm` is one conditional `UPDATE ... WHERE used_at IS NULL AND expires_at > now()`; two concurrent uses cannot both succeed |
| Only the newest link works | A new request marks earlier unused links used; so does a completed reset |
| No account enumeration | `request` returns the same status and body for every address. Lookup, token creation and sending run in a background task, so response time does not depend on the account. Rate limits are keyed by the address whether or not it exists |
| Rate limits | Request: 3 per address per 30 min, 10 per IP per hour. Validate: 30 per IP per 15 min. Confirm: 10 per IP per 15 min. `429` with `Retry-After` |
| Token kept out of logs | The token is in the URL fragment (`#token=`), which browsers never send to servers, so it cannot reach Render or proxy logs. The page removes it from the address bar. The API logs only an outcome label. Tokens, token hashes, passwords and addresses are never logged (tested) |
| Landing page hardening | `Cache-Control: no-store`, `Referrer-Policy: no-referrer`, CSP with per-response nonce, `frame-ancestors 'none'` |
| Password rules | Same as registration: at least 6 characters, at most 72 UTF-8 bytes (bcrypt), stored as `$2b$12$` |

### Sessions after a reset (chosen behaviour)

A completed reset **deletes every session of that user** (`user_sessions` rows), so
every device is signed out, including the one that made the request. Someone resets
a password because they forgot it or because they think someone else knows it. In
the second case, any session opened with the old password must stop working. The
user logs in again with the new password. Other users are not affected.

Google-only accounts (no password) receive an email saying the account signs in
with Google. No token is created for them.

## Deployment (in this order)

1. **Database.** Run `backend/migrations/010_password_reset_tokens.sql` once in the
   Supabase SQL Editor. It adds one table and changes nothing else. Without it,
   `request` still answers `200`, but the background task fails
   (`"outcome": "error:..."` in the logs) and no email is sent.
2. **Email provider.** Set these on the Render service (Environment page):

   | Key | Value |
   |---|---|
   | `EMAIL_PROVIDER` | `resend` |
   | `RESEND_API_KEY` | API key from resend.com (secret) |
   | `EMAIL_FROM` | `Vocabist <no-reply@your-domain>`, a domain verified in Resend |
   | `PASSWORD_RESET_URL_BASE` | `https://vocabist-api-staging.onrender.com` (optional if `PUBLIC_API_URL` is set) |

   Without them the feature runs, but no email is sent (log: `email_not_configured`).
3. **API.** Deploy the backend (merge to `main`; Render auto-deploys from `main`).
4. **App.** Install a build containing the new screens.

### Checking delivery after deployment

1. In the app, request a reset for an account whose inbox you can read.
2. In Render logs, look for `{"event": "password_reset_request", "outcome": "sent"}`.
   `not_configured`, `send_failed` or `error:...` mean step 1 or 2 is missing.
3. Open the email on the phone, tap the button, then **Open in the Vocabist app**, and
   set a new password. Log in with it.

## Limits

- Rate limits are kept in process memory. They reset when the service restarts and
  would need a shared store (for example a table or Redis) if the API ever runs more
  than one instance.
- `POST /api/auth/password` (change password while signed in) is unchanged and still
  keeps other sessions. That is separate from this feature.
