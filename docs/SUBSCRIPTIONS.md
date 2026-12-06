# Subscriptions and Pro access

Pro access is decided by the server. A request from the app can never grant it.

## Where Pro comes from

| Source | How it is granted | Ends |
|---|---|---|
| Payment provider (RevenueCat) | The API asks RevenueCat server-to-server (`GET https://api.revenuecat.com/v1/subscribers/{user_id}` with `REVENUECAT_SECRET_API_KEY`) and records the answer with `public.apply_provider_entitlement` | At the expiry RevenueCat reports; re-checked on every sync or webhook |
| Administrator grant | `POST /api/admin/entitlements/grant` with a reason and 1-366 days (`public.admin_grant_entitlement`) | At the end of the grant, or when revoked |
| Legacy access | `users.tier = 'pro'` with `pro_until` NULL: accounts that used the former preview activation before migration 016 | Only when an administrator revokes it |

`users.pro_until` is the latest live grant's end. `get_current_user` treats a past
`pro_until` as free immediately (no write needed), so expiry never waits for a job.

What is **never** trusted: `is_pro`, `plan`, `tier`, `subscription_status`,
transaction ids, receipts or "payment succeeded" responses sent by the app, and
webhook bodies (a webhook only says "check this user again").

## Endpoints

| Endpoint | Who | What it does |
|---|---|---|
| `POST /api/subscription/sync` | signed-in user | Re-checks the user with RevenueCat. 503 `PAYMENT_UNAVAILABLE` without a provider |
| `POST /api/subscription/activate` | signed-in user (older apps) | Same as sync when a provider is configured. Request fields are ignored |
| `POST /api/subscription/cancel` | signed-in user | 409 `MANAGED_ELSEWHERE` for provider/admin access (cancel in the store); ends legacy preview access |
| `POST /api/billing/revenuecat/webhook` | RevenueCat | Authorization header compared in constant time with `REVENUECAT_WEBHOOK_AUTH`; each event id is applied once (`billing_events`); then a server-to-server sync |
| `POST /api/admin/entitlements/grant` / `revoke`, `GET /api/admin/entitlements/{user_id}` | administrators | Audited grants and revocations (`entitlement_audit_log`, actor = admin user id) |

There is no free-trial endpoint; a test asserts that none exists.

## Configuration

| Variable | Purpose |
|---|---|
| `REVENUECAT_SECRET_API_KEY` | Secret (v1) API key; enables provider checks |
| `REVENUECAT_WEBHOOK_AUTH` | Value RevenueCat sends in the webhook `Authorization` header; without it the webhook returns 503 |
| `REVENUECAT_ENTITLEMENT_ID` | Entitlement identifier in RevenueCat, default `pro` |
| `ADMIN_EMAILS` | Administrator e-mail allowlist |
| `ADMIN_USER_IDS` | Optional second allowlist. Sign-up does not verify e-mail ownership, so set this in production: an administrator must then match both lists |
| `VOCABIST_DEV_MOCK_PAYMENTS=1` with `VOCABIST_ENV=development` or `test` | Local development only: `/subscription/activate` grants a mock subscription. Ignored in any other environment |

Do not set `REVENUECAT_SECRET_API_KEY` until the app contains the RevenueCat
purchase SDK. Until then the paywall would offer purchases that cannot be made
(the provider would report no entitlement, so nobody would be granted Pro, but the
flow would confuse users). Today the app shows "not available" because
`provider_connected` is false.

Webhook verification uses the shared Authorization header RevenueCat documents for
webhooks. Signature (HMAC) verification is not implemented: the RevenueCat
documentation could not be retrieved while this was written, so its format was not
verified. The design does not depend on it, because the webhook body is never
trusted.

## Deployment order

1. Run `backend/migrations/016_entitlement_security.sql` in the Supabase SQL editor.
2. Deploy the API.
3. Optionally set `ADMIN_USER_IDS`. Set the RevenueCat variables only together with an
   app release that purchases through RevenueCat.

Rollback: roll the API back first. The 016 tables can stay; do not drop them while
the release runs (they hold the audit trail).

## Tests

- `backend/tests/test_entitlement_security_api.py` (in process): unauthenticated
  activation, ordinary user, forged fields, forged transaction, forged and replayed
  webhooks, duplicate delivery, expired and cancelled access, valid provider payment,
  authorised and unauthorised administrators, no trial endpoint, analytics integrity.
- `backend/tests/test_pg_entitlements.py` (PostgreSQL in CI): the SQL functions,
  permissions, replay, expiry, legacy access and 20 concurrent updates for one user
  (this test found a real race, fixed in 016: the refresh used the transaction
  start time and could ignore a grant inserted while it waited for the lock).

No real payment was made and no live RevenueCat project was used in testing.
