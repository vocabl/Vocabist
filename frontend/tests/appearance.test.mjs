// Phase 9 addendum: Light, Dark and System appearance. Plain Node: the pure rules, the dark
// palette (every token present, readable text, no pure black, no violet), the unchanged light
// palette, and the wiring (theme context, live system changes, persistence, status bar, logo).
// Screens themselves are checked on the emulator and phones (docs/PHYSICAL_DEVICE_TEST_CHECKLIST.md).
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { appearanceLabel, APPEARANCE_OPTIONS, resolveScheme, statusBarStyle } from '../src/utils/appearance.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');
const theme = src('src/theme.ts');

function block(name) {
  const palStart = theme.indexOf('export const palette');
  const palBody = theme.slice(palStart, theme.indexOf('} as const', palStart));
  const palette = {};
  for (const m of palBody.matchAll(/^\s+(\w+):\s+'(#[0-9A-Fa-f]{6})'/gm)) palette[m[1]] = m[2];
  const start = theme.indexOf(`export const ${name}`);
  const body = theme.slice(start, theme.indexOf('\n}', start));
  const out = {};
  for (const m of body.matchAll(/^\s+(\w+): (?:'(#[0-9A-Fa-f]{6})'|palette\.(\w+)),/gm)) out[m[1]] = m[2] ?? palette[m[3]];
  return out;
}
const light = block('colors');
const dark = block('darkColors');

function lum(hex) {
  const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((x) => (x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}
const contrast = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };

test('appearance choice: light and dark are fixed, system follows the phone', () => {
  assert.deepEqual(APPEARANCE_OPTIONS, ['system', 'light', 'dark']);
  assert.equal(resolveScheme('light', 'dark'), 'light');
  assert.equal(resolveScheme('dark', 'light'), 'dark');
  assert.equal(resolveScheme('system', 'dark'), 'dark');
  assert.equal(resolveScheme('system', 'light'), 'light');
  assert.equal(resolveScheme('system', null), 'light');               // unknown: the original look
  assert.equal(resolveScheme('system', 'unspecified'), 'light');
  assert.equal(resolveScheme(undefined, 'dark'), 'dark');
  assert.equal(statusBarStyle('dark'), 'light');
  assert.equal(statusBarStyle('light'), 'dark');
  assert.deepEqual(['system', 'light', 'dark', null].map(appearanceLabel), ['System', 'Light', 'Dark', 'System']);
});

test('the dark palette defines every token', () => {
  assert.equal(Object.keys(light).length, 37);
  assert.deepEqual(Object.keys(dark).sort(), Object.keys(light).sort());
});

test('the Playful Intelligence light palette matches the design system tokens', () => {
  assert.deepEqual(
    { surface: light.surface, onSurface: light.onSurface, brand: light.brand, accent: light.accent, muted: light.muted, border: light.border, surfaceSecondary: light.surfaceSecondary },
    { surface: '#FAF8F4', onSurface: '#121923', brand: '#0E6B6E', accent: '#C4410A', muted: '#4D596B', border: '#E4DFD4', surfaceSecondary: '#FFFFFF' });
});

test('light and dark text is readable (WCAG AA 4.5:1) on every surface it is used on', () => {
  const pairs = [
    ['onSurface', 'surface'], ['onSurface', 'surfaceSecondary'], ['onSurface', 'surfaceTertiary'],
    ['onSurfaceSecondary', 'surfaceSecondary'], ['onSurfaceTertiary', 'surfaceSecondary'],
    ['muted', 'surface'], ['muted', 'surfaceSecondary'], ['muted', 'surfaceTertiary'],
    ['brand', 'surface'], ['brand', 'surfaceSecondary'], ['onBrand', 'brand'], ['onBrandPrimary', 'brandPrimary'],
    ['onBrandSecondary', 'brandSecondary'], ['onBrandTertiary', 'brandTertiary'], ['onSurfaceInverse', 'surfaceInverse'],
    ['onAccent', 'accent'], ['accent', 'surface'], ['onSuccess', 'success'], ['onWarning', 'warning'], ['onError', 'error'],
    ['onInfo', 'info'], ['success', 'surface'], ['error', 'surface'], ['onWarningSoft', 'warningSoft'], ['onErrorSoft', 'errorSoft'],
  ];
  for (const [schemeName, p] of [['light', light], ['dark', dark]]) {
    for (const [fg, bg] of pairs) {
      const r = contrast(p[fg], p[bg]);
      assert.ok(r >= 4.5, `${schemeName} ${fg} on ${bg}: ${r.toFixed(2)}`);
    }
  }
});

test('dark is midnight slate, not pure black, and nothing is violet or the old green', () => {
  assert.ok(lum(dark.surface) > 0.005, 'surface is near black');
  for (const [k, hex] of Object.entries(dark)) {
    assert.notEqual(hex.toUpperCase(), '#000000', k);
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
    const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min;
    if (d < 0.08) continue;                                               // greys
    let h = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
    h = (h * 60 + 360) % 360;
    assert.ok(!(h >= 255 && h <= 320), `${k} ${hex} is violet (${h.toFixed(0)}°)`);
  }
  assert.doesNotMatch(theme, /#4A7C59|#7C3AED|#8B5CF6/i);
  // the surface reads as deep slate-navy: blue is its strongest channel
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(dark.surface.slice(i, i + 2), 16));
  assert.ok(b > g && g > r);
});

test('every screen reads colours from the theme context', () => {
  assert.match(theme, /const ThemeContext = createContext<Theme>\(lightTheme\)/);
  assert.match(theme, /export function useTheme\(\): Theme \{\s*return useContext\(ThemeContext\);/);
  assert.match(theme, /const theme = useTheme\(\);\s*return useMemo\(\(\) => \{\s*let s = cache\.get\(theme\.scheme\);/);
  // no screen or component imports the static light colours (only the error boundary, by design)
  const files = [];
  const walk = (d) => { for (const f of readdirSync(new URL(`../${d}`, import.meta.url))) {
    const p = `${d}/${f}`; if (statSync(new URL(`../${p}`, import.meta.url)).isDirectory()) walk(p); else if (/\.tsx?$/.test(f)) files.push(p);
  } };
  walk('app'); walk('src');
  const offenders = files.filter((f) => f !== 'src/theme.ts' && f !== 'app/_layout.tsx' && /import \{[^}]*\bcolors\b[^}]*\} from '@\/src\/theme'/.test(src(f)));
  assert.deepEqual(offenders, [], offenders.join(', '));
  assert.match(src('app/_layout.tsx'), /import \{ colors as lightColors, darkColors, FONT_FILES, ThemeProvider, useTheme \} from '@\/src\/theme'/);
});

test('System follows the phone live; status bar and window follow the scheme', () => {
  const l = src('app/_layout.tsx');
  assert.match(l, /const device = useColorScheme\(\);\s*const scheme = resolveScheme\(prefs\.appearance, device\);/);
  assert.match(l, /<ThemeProvider scheme=\{scheme\}>\s*<StatusBar style=\{statusBarStyle\(scheme\)\} \/>/);
  assert.match(l, /SystemUI\.setBackgroundColorAsync\(scheme === 'dark' \? darkColors\.surface : lightColors\.surface\)/);
  assert.match(l, /<AppearanceRoot>\s*<ToastProvider>/);                 // toasts are themed too
  assert.doesNotMatch(l, /<StatusBar style="dark" \/>/);
  const app = JSON.parse(src('app.json'));
  assert.equal(app.expo.userInterfaceStyle, 'automatic');               // the OS reports dark/light
});

test('the choice is saved and survives restart and sign-out', () => {
  const p = src('app/preferences.tsx');
  assert.match(p, /onPress=\{\(\) => \{ if \(prefs\.appearance !== a\) void save\(\{ appearance: a \}\); \}\}/);
  const pp = src('src/i18n/PreferencesProvider.tsx');
  // stored on the device (read at start) and in the account; kept for the device on sign-out
  assert.match(pp, /storage\.getJSON<Partial<Preferences>>\(PREFERENCES_KEY\)/);
  assert.match(pp, /const keep = \{ appearance: shown\.current\.appearance \};/);
  assert.match(pp, /storage\.removeItem\(PREFERENCES_KEY\)\.then\(\(\) => storage\.setJSON\(PREFERENCES_KEY, keep\)\)/);
  for (const l of ['en', 'es', 'fr', 'de']) assert.match(src(`src/i18n/messages/${l}.ts`), /'prefs\.appearanceChoice':/, l);
});

test('the logo artwork is unchanged inside its light housing on the themed welcome screen', () => {
  const w = src('app/(auth)/welcome.tsx');
  assert.match(w, /<StatusBar style=\{statusBarStyle\(scheme\)\} \/>/);
  assert.match(w, /backgroundColor: colors\.surface/);
  assert.match(w, /backgroundColor: '#FFFFFF'/);
  assert.match(src('src/components/BrandLogo.tsx'), /require\('\.\.\/\.\.\/assets\/brand\/vocabist-logo\.png'\)/);
});
