# DEP-01 — Scoped 90-Day Dependency Risk Exception

- **Status:** Owner-approved scoped exception (90 days)
- **Effective Date:** 2026-12-28
- **Expiry Date:** **2027-03-28** (enforced automatically in `.github/workflows/dependency-audit.yml`)
- **Target Stack:** `expo@~57.0.34`, `react-native@0.86.3`, `react-native-svg@15.15.4`

## 1. Covered Advisories (Exact Scope Only)
| Package | Installed | Severity | Path | Advisories |
|---|---|---|---|---|
| `react-native-svg` | `15.15.4` | Moderate | Direct (`frontend/package.json`) | Transitive via `css-select` |
| `css-select` | `5.2.2` | High | `react-native-svg -> css-select` | Transitive via `css-what`, `domutils` |
| `css-what` | `6.2.2` | Moderate | `react-native-svg -> css-select -> css-what` | `GHSA-4x64-245j-54h4`, `GHSA-2xp8-p559-r942`, `GHSA-9j36-46c5-8qff` |
| `domutils` | `3.2.2` | High | `react-native-svg -> css-select -> domutils` | `GHSA-42h4-gpjh-8xhf`, `GHSA-67qx-9g9r-35qr`, `GHSA-qx47-vpjg-465w`, `GHSA-f3vc-4w2g-4762`, `GHSA-5pwf-qwq7-cwxj`, `GHSA-pvqx-4ghw-x6gp` |

## 2. Why No Compatible Fix Exists Today
- Latest `react-native-svg@15.16.2` still depends on `css-select@^5.1.0`.
- Latest `css-select@7.0.0` still depends on `css-what@^8.0.0` and `domutils@^4.0.2`.
- `npm audit fix --force` proposes downgrading to `react-native-svg@10.0.0` (5 major versions), which is incompatible with React Native `0.86.3` / Expo SDK `57`.

## 3. Reachability & Mitigations
- Only static JSX SVG primitives (`Svg`, `Circle`, `Defs`, `G`, `Line`, `LinearGradient`, `Path`, `Rect`, `Stop`, `SvgText`) are imported in:
  - `frontend/src/components/welcome/WelcomeArt.tsx`
  - `frontend/src/components/learning/IntroIllustration.tsx`
  - `frontend/src/components/ProgressRing.tsx`
- **Zero** imports of `SvgXml`, `SvgCss`, or `SvgUri` (the CSS/XML selector-parsing entry points that invoke `css-select`). CI fails immediately if any of these are introduced.

## 4. Reassessment Triggers
Reassess immediately if any of the following occurs before **2027-03-28**:
1. A new `react-native-svg` release pins `css-select` with `css-what >= 8.1.0` and `domutils >= 4.1.2`.
2. Any code introduces `SvgXml`, `SvgCss`, or `SvgUri` or parses untrusted SVG/CSS at runtime.
3. Any new high/critical advisory appears in any package (still fails CI immediately).
