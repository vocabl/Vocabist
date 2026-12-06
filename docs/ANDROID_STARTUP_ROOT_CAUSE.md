# Android startup: blank screen with a green spinner

## Round 3 (build 2ab85b4 still failed on a device)

Device report for `2ab85b4`: second launch shows a white screen with a small green
spinner for 20-30 s or more, no "Still connecting..." text, no startup-phase text.

### What draws that spinner (from the code)

| Candidate | Can it be the screenshot? |
|---|---|
| Native splash screen | No. `assets/splash-icon.png` is a plain green 200x200 square on `#FDFDFB` (`app.json`, `expo-splash-screen` plugin). It contains no spinner. |
| `Loading` in `app/_layout.tsx` | Unlikely. In `2ab85b4` it adds "Still connecting..." after 6 s and "Startup phase: ..." after 15 s; neither appeared. |
| `app/index.tsx` (root URL placeholder) | Yes. A bare `ActivityIndicator` in brand green on `colors.surface`, with no text and no timer. |
| Other app spinners | No. They are inside buttons, panels or admin screens, not full-screen at startup. |
| Library spinners | Checked in CI ("Startup source audit" step) against the installed packages. |

A spinner is a React Native view, so **JavaScript was running** on the failing launch.
What remained on screen was most likely the root placeholder, which means navigation
away from `/` did not happen.

### Structural defect found

`RootLayout` returned `null` until fonts loaded, then `RootNav` returned `<Loading/>`
while booting. The `<Stack>` navigator was mounted only after the session was known,
and the guard called `router.replace` in the same commit. Expo Router expects the
root layout to render a navigator from its first render, and a replace issued before
the navigator is ready may be dropped. This does not reproduce on every launch, and
it fits the observed split:

- First launch (no token): the session is "known" within milliseconds and the user is
  sent to Welcome. Navigating from Welcome to login and Home happens later, well after
  the navigator is up.
- Second launch (token): the session becomes known only after `/auth/me`. The navigator
  mounts and is asked to navigate in the same commit. If that call is dropped, nothing
  retries it, and `index.tsx` stays.

This explanation **is not confirmed on a device**. It is the defect in the code that
matches the evidence. The diagnostics in this build are meant to confirm or refute it.

### Changes

- `app/_layout.tsx`:
  - The `<Stack>` is always mounted, from the first render. Loading, connection error
    and the stall panel are overlays on top of it.
  - Startup navigation waits for `useRootNavigationState().key` and re-runs when it
    appears. Errors from `router.replace` are caught and recorded (`nav.replace.error`).
  - The native splash is released on the first React mount.
  - The layout never returns `null`.
  - Uncaught JS errors and errors from the error boundary are recorded in the trace.
- `app/index.tsx`: a placeholder only. `RootNav` is the single owner of startup navigation.
- `src/startup/StartupDiagnostics.tsx`: uses plain React Native only (no custom fonts,
  theme, auth, storage, network or router).
  - `DiagnosticBanner` (temporary, on when `EXPO_PUBLIC_STARTUP_DIAGNOSTICS=1`): a red
    strip reading "VOCABIST DIAGNOSTIC <build>". It shows a tick counter, the last
    startup phase, the auth status, navReady and the pathname. It renders outside the
    error boundary.
  - `StallPanel` (every build): replaces any unexplained spinner. It appears after 8 s
    in the "ready" state without reaching a screen, or 45 s in "booting". It shows the
    trace and offers Retry and Open Home / Sign in.
- `src/startup/startup.ts`: `navTarget`, `isLanded`, `isStalled`, `createDiagState`.
- `tests/early-startup.test.mjs`: 18 tests.

### How to read the next device result

| What you see | Meaning |
|---|---|
| No red banner at all | JS never reached React. The problem is native, or the bundle failed to load. |
| Banner, tick counting, `navReady false` | The navigator never became ready. |
| Banner, `navReady true`, path `/`, stall panel | Navigation was attempted and failed. The trace shows `nav.replace` or `nav.replace.error`. |
| Banner, path `/home` | Startup completed. If the screen still looks wrong, the problem is in Home. |

---

## Update: the actual cause of the second-launch spinner (found after the first fix)

The first round of fixes (below) hardened session restore, but the spinner on the
**second launch** had a different cause, which that round missed.

**Cause.** `app/index.tsx` is the screen for the root URL `/` and is only a spinner.
The root layout's guard (`RootNav` in `app/_layout.tsx`) decided where to go with
three rules:

1. no user and not in `(auth)` -> Welcome
2. user not onboarded and not in `onboarding` -> Onboarding
3. user onboarded and in `(auth)` or `onboarding` -> Home

A signed-in, onboarded user opening the app at `/` matched none of them, so nothing
ever navigated away from the spinner. `loading` was already false at that point, so
no timeout, retry or "Still connecting" hint could apply.

**Why it fit the symptoms.**

- First launch: no token, rule 1 sends the user to Welcome. Login happens inside
  `(auth)`, so rule 3 sends the user Home. Works.
- Second launch: the session restores correctly (`/auth/me` succeeds), the user is
  signed in and onboarded, the app starts at `/`, and no rule matches. Endless spinner.
- Clearing app data removes the token, which returns to the first-launch path.
- The screenshot shows a bare spinner. The boot spinner would show "Still connecting..."
  after 6 s, so it was the `Index` placeholder.

This logic was already in the original app; the earlier report (that the boot
sequence was the stuck step) was incomplete.

**Fix.** `routeFor()` in `src/startup/startup.ts` is a pure function that gives a
destination for every (status, user, location) pair, including the root URL. The guard
uses it, and `app/index.tsx` now redirects with the same function, so the placeholder
cannot stay on screen once the session is known. `tests/lifecycle.test.mjs` includes
the failing case and checks that every ready state at `/` resolves.

**Also added:** a fixed 4 s limit on the native splash screen (`createSplashGuard`,
created at module load), a 3.5 s limit on font loading, one shared HTTP deadline
(`exchange()`) covering the response body even if the platform ignores abort,
single-flight bootstrap/refresh, and a timestamped startup trace
(`[startup] +123ms <phase> {...}` in `adb logcat`; after 15 s on the loading screen the
last phase name is shown). Trace fields named like token/password/key/secret are dropped.

---

# First-round analysis (session restore hardening)

Branch `fix/android-startup-render-api`, based on `main` at `4762d00`.

## How this was investigated, and its limits

The analysis below comes from reading the code. It was **not** reproduced on a device,
and no Render logs were read. The investigation environment had no network access:
`https://vocabist-api-staging.onrender.com`, the npm registry and the Android SDK
hosts all returned HTTP 403 from the sandbox proxy. So:

- The unbounded waits listed below are confirmed by reading the code.
- Which of them stalled on your phone is **not** confirmed. The evidence (it
  happens after closing and reopening, and clearing app data fixes it) fits several
  of them. See "Why clearing app data helped".
- Backend endpoint results are not part of this document. Run the commands in
  "Verifying the live backend" from a machine with internet access.

## What the spinner is

`app/_layout.tsx` renders `<Loading />` (white screen, green `ActivityIndicator`)
while `AuthContext.loading` is `true`. Before this fix, `loading` only became
`false` after this sequence finished (`src/auth/AuthContext.tsx`, old `useEffect`):

```
initServer()            AsyncStorage read of 'vocabist.serverUrl'
checkExisting()
  loadToken()           expo-secure-store read (Android Keystore), then an AsyncStorage fallback
  api('/auth/me')       fetch with a 30 s timer
setLoading(false)
```

The spinner therefore stays for as long as any one of those awaits does not settle.

## Confirmed causes (unbounded or mishandled steps)

| # | Where | Problem |
|---|---|---|
| 1 | `src/api/client.ts` `api()` | The abort timer was cleared in `finally` as soon as `fetch` returned **headers**. `await res.text()` then ran with no time limit. A response whose body stalls (proxy, Render restarting a container, flaky mobile network) never finishes, so `/auth/me` never settles and `loading` stays `true`. |
| 2 | `client.ts` `loadToken()` | `SecureStore.getItemAsync` and the AsyncStorage fallback have no time limit. A Keystore call that does not answer blocks startup indefinitely. |
| 3 | `client.ts` `initServer()` | Same for the AsyncStorage read of the saved server address. |
| 4 | `AuthContext.tsx` `checkExisting()` | On any non-401/403 failure (offline, timeout, 5xx) it left `user = null`. `RootNav` then redirected to the Welcome screen. The saved session was still on the device but the app presented itself as signed out, with no error and no Retry. After Render recovered, nothing re-checked the session until the app was restarted. |
| 5 | `app/_layout.tsx` | `useFonts` returns `[loaded, error]` and only `loaded` was read. If a font failed to load, `RootLayout` returned `null` forever and the splash screen was never hidden. |
| 6 | No Retry anywhere in startup | `/auth/me` ran once with a 30 s limit. Any hiccup surfaced as case 4. |

Causes 1 to 3 explain a spinner that lasts "more than two minutes". Cause 4 explains
"works after clearing app data" (below) and why the app looked logged out after a
slow start.

## API address configuration (separate defect)

- `eas.json` set no `EXPO_PUBLIC_BACKEND_URL`; `docs/MOBILE_RELEASE.md` told you to
  put it in EAS environment variables, with a placeholder `https://<cloud-run-url>`.
  `docs/STORE_AND_PRIVACY.md` states the preview APK "has no built-in server address".
- The Server screen saved any address you typed into AsyncStorage
  (`vocabist.serverUrl`), and `initServer()` applied it on every launch, replacing
  the build default. A previously typed or tunnel address (for example a
  `trycloudflare.com` address from `deploy/dev-tunnel.ps1`, which is temporary)
  would keep being used, then fail on later launches.
- Whether your installed APK had such an address saved is **not confirmed**.

## Why clearing app data temporarily helped

Clearing app data deletes both the AsyncStorage values and the Keystore-backed
token. After that the app starts with no token and no saved server address, so:

- steps 2 and 3 are not exercised against old values (there is nothing to read);
- no `/auth/me` call is made, so cases 1 and 4 cannot occur;
- any stale saved server address is gone.

This fits causes 1 to 4 and the stale-address defect, but it cannot tell them
apart. It is the expected behaviour for any of them, so it is not proof of one.

## Behaviour before the fix, by scenario

| Scenario | Before |
|---|---|
| Slow network | `/auth/me` waits up to 30 s for headers, then the body without limit (cause 1). |
| Session expired (401/403) | Token cleared, Welcome screen. Correct. |
| Server error (5xx) / offline | `user = null`, Welcome screen, no message, token kept (cause 4). |
| Keystore or AsyncStorage does not answer | Spinner forever (causes 2, 3). |
| Invalid saved server address | Used on every launch with no way back to the built-in address in a release build. |
| Font load failure | Blank screen forever (cause 5). |

## Startup requests

Only one network request is on the critical path: `GET /api/auth/me`, with the
bearer token. Everything else loads after navigation and does not block it:
Home runs four independent `useQuery` calls (`/home/summary`, `/mission`, topics,
exams) and shows a per-section notice with Retry when one fails
(`app/(tabs)/home.tsx`). `useEntitlement` is `enabled: !!user`. The Server screen's
check (`GET <address>/api/`) runs only when a user presses "Check and connect".

## What changed

- `src/startup/startup.ts` (new, no React Native imports so it is unit-tested):
  - `PRODUCTION_API_URL`, the single authoritative production address.
  - `resolveApiConfig`: release builds always use that address and ignore both a
    saved address and `EXPO_PUBLIC_BACKEND_URL`; development builds may use both.
  - `withTimeout`.
  - `bootstrapSession`: each storage read is limited to 5 s; `/auth/me` gets 2
    attempts of at most 17 s with a 1.5 s pause. A 401/403 clears only the token.
    Any other failure keeps the token and returns `unreachable`. Never throws.
- `src/api/client.ts`: one deadline for headers and body; storage reads limited;
  `ApiError.code = 'timeout'`; `saveServer` refused on release builds; a stale
  saved address is deleted on release builds. Same single `api()` client.
- `src/auth/AuthContext.tsx`: `status` (`booting | ready | unreachable`) replaces
  `loading`; startup runs once (concurrent calls share one run) with a 60 s
  overall ceiling; `retry`; Retry also happens automatically when the app returns
  to the foreground after a failed start; a session idle in the background for
  over 5 minutes is re-validated on return; `refresh` is de-duplicated;
  logout request limited to 8 s.
- `app/_layout.tsx`: "Still connecting…" after 6 s; connection-error screen with a
  Retry button; a font error no longer blocks rendering.
- `app/(auth)/welcome.tsx`: the Server link is shown only when overriding is allowed.
- `tests/startup.test.mjs`: 30 tests (`npm run test:startup`).

## Not changed

Authentication model (database-backed session tokens, no JWT), backend, database,
`render.yaml`, Render plan, region and URL.

## Backend observations from the code (not from live logs)

- `/auth/me` is two database reads (`get_session`, `get_user_by_id`); no AI call.
- The API's own request limit is 60 s (`REQUEST_TIMEOUT_S`), longer than the app's
  15 s per attempt, so the app gives up first and shows Retry.
- Process start runs `setup_indexes()` and `seed_content()` (`server.py` `startup`).
  A restart therefore has a start-up window; the app's retry covers it.
- `render.yaml` checks `/healthz`, which makes no database call. A container can be
  "healthy" to Render while the database is slow; `/readyz` (5 s database check)
  is the one that shows that.
- No backend change was made or found necessary from the code alone.

## Verifying the live backend

```
curl -s -w ' [%{http_code} %{time_total}s]\n' https://vocabist-api-staging.onrender.com/healthz
curl -s -w ' [%{http_code} %{time_total}s]\n' https://vocabist-api-staging.onrender.com/readyz
curl -s -w ' [%{http_code} %{time_total}s]\n' https://vocabist-api-staging.onrender.com/api/
curl -s -w ' [%{http_code} %{time_total}s]\n' https://vocabist-api-staging.onrender.com/api/auth/providers
# An invalid token must answer 401 quickly (does not touch any account):
curl -s -w ' [%{http_code} %{time_total}s]\n' -H 'Authorization: Bearer invalid' https://vocabist-api-staging.onrender.com/api/auth/me
```

If `/api/auth/me` with an invalid token takes several seconds, or `/readyz` is
slow, check Render logs for Supabase connection latency; that would add a backend
contributor that this analysis cannot see.
