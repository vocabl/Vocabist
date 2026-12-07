# Session token security

## How sessions work

| Aspect | Implementation |
|---|---|
| Token | `secrets.token_urlsafe(32)`: 256 random bits, 43 characters |
| Issued by | `/api/auth/login`, `/api/auth/register`, `/api/auth/google`; returned once in the response body |
| Kept by the app | device keystore (`expo-secure-store`); sent as `Authorization: Bearer <token>` |
| Lifetime | 7 days (`expires_at`); every sign-in creates a new token (no reuse) |
| Revocation | logout (this token), password change (every other session of the account), password reset (all sessions), account deletion (cascade) |
| Logging | request logs contain method, path, status and latency only; no headers, bodies or query strings |

## Storage (new)

`user_sessions.session_token` now holds `"h1:" + hex(SHA-256(token))`
(`backend/session_tokens.py`). The raw token exists only in the sign-in response and on
the device.

- Plain SHA-256, no secret key: the token has 256 bits of entropy, so the hash cannot be
  reversed or brute-forced; an HMAC key would be one more secret to manage without
  adding protection.
- Lookups stay single indexed equality queries on the existing `UNIQUE (session_token)`
  index (checked in CI with `EXPLAIN`). Comparing a 256-bit hash by database equality
  leaks nothing useful through timing, because the attacker does not know the preimage.
- A value in the stored format (`h1:...`) presented as a bearer token is refused, so a
  leaked hash cannot be replayed through the legacy path.

## Compatibility and migration (nobody is signed out)

1. **Deploy the API.** It reads both forms:
   hashed row -> legacy raw row (then replaced by its hash with one conditional
   `UPDATE ... WHERE session_token = <raw>`) -> hashed row again. The last read covers
   a concurrent request that upgraded the row in between, so parallel requests with
   one old token all succeed (tested with 20 concurrent connections on PostgreSQL).
   Logout deletes both forms.
2. **After the API is live and working**, run `backend/migrations/020_hash_session_tokens.sql`
   in Supabase. It hashes every remaining raw row with the same function
   (`'h1:' || encode(sha256(convert_to(token, 'UTF8')), 'hex')`, checked equal to the
   Python hash in CI). Idempotent.
3. Verify: `SELECT count(*) FROM user_sessions WHERE session_token NOT LIKE 'h1:%';` = 0.

Older app versions need no change: the app never sees the stored value.

**Rollback warning:** once 020 has run, rolling the API back to a release before session
hashing signs everyone out (the old API compares raw tokens). Roll back to this release
or later only. Before 020 runs, a rollback signs out only the devices that used the app
since the deploy (their sessions were created or upgraded as hashes).

### Removing the legacy path

Remove the raw lookup in `session_tokens.lookup_session` when both hold: 020 has run in
production and the query above returns 0; and at least 7 days (the session lifetime)
have passed since the hashed release went live. Removing it does not affect app versions.

## Tests

| Test | Covers |
|---|---|
| `tests/test_session_tokens.py` (in process, CI `test` job) | format and hash; only the hash stored on sign-in; one indexed lookup for new tokens; legacy token works and is upgraded once; 20 concurrent requests with one legacy token; expired, invalid, oversized, revoked tokens; a stored hash presented as token refused; logout of a legacy token without upgrade; password change ends other sessions (including a legacy one) and keeps this device; password reset ends all; raw tokens absent from logs, responses and analytics events |
| `tests/test_pg_session_tokens.py` (PostgreSQL, CI `postgres` job) | SQL hash equals Python hash; 020 upgrades only raw rows, twice idempotent; 20 concurrent first uses across separate connections; unique index used; anon/authenticated cannot SELECT/INSERT/UPDATE/DELETE `user_sessions`; presented hash refused |
| CI `docker` job | real image: register -> token works; the stored value starts with `h1:`; logout -> 401 |
| `tests/test_passwords.py` | sign-in stores the hash, not the token |

Test tokens are generated per run; none is printed.
