# DEP-01 — Scoped 90-Day Dependency Risk Assessment & Proposed Exception

- **Status:** Proposed narrowly scoped exception (owner review required; not self-approved)
- **Effective Date:** 2026-12-28
- **Proposed Expiry Date:** **2027-03-28** (enforced in `.github/workflows/dependency-audit.yml`)
- **Target Stack:** `expo@~57.0.34`, `react-native@0.86.3`, `react-native-svg@15.15.4`

## 1. Covered Advisories (Exact Scope Only)
| Package | Installed | Severity | Path | Advisories |
|---|---|---|---|---|
| `react-native-svg` | `15.15.4` | Moderate | Direct (`frontend/package.json`) | Transitive via `css-select` |
| `css-select` | `5.2.2` | High | `react-native-svg -> css-select` | Transitive via `css-what`, `domutils` |
| `css-what` | `6.2.2` | Moderate | `react-native-svg -> css-select -> css-what` | `GHSA-4x64-245j-54h4`, `GHSA-2xp8-p559-r942`, `GHSA-9j36-46c5-8qff` |
| `domutils` | `3.2.2` | High | `react-native-svg -> css-select -> domutils` | `GHSA-42h4-gpjh-8xhf`, `GHSA-67qx-9g9r-35qr`, `GHSA-qx47-vpjg-465w`, `GHSA-f3vc-4w2g-4762`, `GHSA-5pwf-qwq7-cwxj`, `GHSA-pvqx-4ghw-x6gp` |

## 2. Why Every Candidate Technical Remediation Fails Compatibility Today
1. **Upgrade `react-native-svg`:** Latest `react-native-svg@15.16.2` still declares `"css-select": "^5.1.0"`.
2. **Override `css-select` to `7.0.0` (only version `>6.0.0`):** `css-select@7.0.0` is **ESM-only** (`"type": "module"`, `"main": "./dist/index.js"`, no CommonJS export) and requires `"node": ">=20.19.0"`. `react-native-svg/lib/commonjs/css/css.js` uses `require("css-select")`, which is incompatible with CommonJS/Metro/Jest, and `css-select@7.0.0` itself still declares `css-what@^8.0.0` and `domutils@^4.0.2`.
3. **Override `css-what@8.1.0` / `domutils@4.1.2` under `css-select@5.2.2`:** `css-select@5.2.2` declares `css-what@^6.1.0` and `domutils@^3.0.1`; `domutils@4.1.2` pulls `domhandler@^6.0.0` / `dom-serializer@^3.2.0` / `domelementtype@^3.0.0` (`"type": "module"`), and `npm audit` still flags `css-select <= 6.0.0` and `react-native-svg >= 10.1.0`.
4. **`npm audit fix --force`:** Proposes downgrading to `react-native-svg@10.0.0` (5 major versions behind), incompatible with React Native `0.86.3` / Expo SDK `57`.

## 3. Reachability & Compensating Controls
- Only static JSX SVG primitives (`Svg`, `Circle`, `Defs`, `G`, `Line`, `LinearGradient`, `Path`, `Rect`, `Stop`, `SvgText`) are imported in:
  - `frontend/src/components/welcome/WelcomeArt.tsx`
  - `frontend/src/components/learning/IntroIllustration.tsx`
  - `frontend/src/components/ProgressRing.tsx`
- **Zero** imports of `SvgXml`, `SvgCss`, or `SvgUri` (the CSS/XML selector-parsing entry points in `react-native-svg/src/css/css.tsx` that invoke `css-select`). CI fails immediately if any of these are introduced.

## 4. Reassessment Triggers
Reassess immediately if any of the following occurs before **2027-03-28**:
1. A new `react-native-svg` release pins `css-select` with `css-what >= 8.1.0` and `domutils >= 4.1.2`.
2. Any code introduces `SvgXml`, `SvgCss`, or `SvgUri` or parses untrusted SVG/CSS at runtime.
3. Any new high/critical advisory appears in any package (still fails CI immediately).
