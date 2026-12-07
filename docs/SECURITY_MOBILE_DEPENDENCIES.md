# Mobile dependency security

`frontend/` (Expo SDK 57.0.34, expo-router 57.0.32, React Native 0.86.3). Audits run in CI
(`npm audit`, Node 22) because the npm advisory endpoint is not reachable from the
development sandbox.

## Before and after

| Audit | Before (lockfile at `2c9934a`) | After (`fcf73c3`) |
|---|---|---|
| `npm audit --omit=dev` (shipped dependencies) | 6: 3 high, 3 moderate | **0** |
| `npm audit` (including dev tooling) | 8: 3 high, 3 moderate, 2 low | **0** |

Source: `npm lockfile refresh` workflow runs `47747089278`, `47747405623`, `47747838259`
(before/after JSON reports in their artifacts) and `Dependency audit` run `47748043336`
(passed).

## Findings and fixes

| Package (path) | Advisories | Affects | Fix |
|---|---|---|---|
| decode-uri-component 0.2.2 (expo-router -> query-string 7.1.3) | GHSA-qr28-fpjm-wq7f (high, <= 0.5.0), GHSA-vcc3-ghjq-m6fr (<= 0.4.2) | **app runtime**: expo-router decodes deep-link query strings, so a crafted link could freeze the app on the device | 0.5.1 vendored as CommonJS in `frontend/vendor/decode-uri-component` (MIT, unchanged logic; 0.5.x is ESM-only and query-string `require()`s it), installed for every dependent through a root dependency plus `overrides` |
| query-string, expo-router (the "high" parents) | same | same | resolved by the line above; no expo-router change |
| minimatch 10.2.6 (@expo/fingerprint) | GHSA-g3hv-75wg-m249 (<11.0.1), GHSA-c859-jr93-m5j4 (<=11.0.7) | build tooling (native fingerprints), not bundled | `overrides`: minimatch 11.0.10 for @expo/fingerprint; its API use (`new Minimatch`, `.match`, `.negate`, `.pattern`) is unchanged in 11 |
| @expo/fingerprint, expo (the "moderate" parents) | same | same | resolved by the line above |
| @eslint/plugin-kit 0.2.8 (eslint 9.25.0) | GHSA-xffm-g5w8-qvg7 (low) | dev only | eslint 9.39.5 (same major) |

`npm audit fix --force` was not used: it proposed expo-router 58 (Expo SDK 58) and a
downgrade of expo, both breaking.

## Expo SDK upgrade

Not done. No remaining finding requires it. When SDK 58 is adopted (separately, with its
own React Native and native-module checks), remove the vendored decode-uri-component and
both overrides, then re-run the audit.

## Verification

| Check | Result |
|---|---|
| `npm ci` with the new lockfile | CI (frontend checks, Android builds) |
| TypeScript `tsc --noEmit`, ESLint 9.39.5, `npm test` (149) | passed, `Frontend checks` run `47748043221` |
| Vendored module behaviour | local: decodes valid input like 0.2.2; 200,000 malformed `%E0` plus 100,000 `%C2%` sequences decoded in 0.4 s |
| Android release build and emulator smoke test (expo-router starts and navigates with the vendored module) | passed on `fcf73c3` (runs `47748043364`, `47748043275`); final candidate in `docs/ANDROID_RELEASE_VALIDATION.md` |
| `npx expo install --check` (installed versions match Expo SDK 57) | "Dependencies are up to date" (`Frontend checks` run `47748507213`; now a permanent CI step) |
