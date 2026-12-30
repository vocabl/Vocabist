// Global typography: DM Sans for interface and learning text, Outfit for geometric display
// headings and wordmarks; one place defines families, files, sizes and line heights.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';

const root = new URL('../', import.meta.url).pathname;
const src = (p) => readFileSync(join(root, p), 'utf8');
const theme = src('src/theme.ts');
const files = (dir) => readdirSync(join(root, dir), { withFileTypes: true }).flatMap((e) =>
  e.isDirectory() ? files(join(dir, e.name)) : /\.tsx?$/.test(e.name) ? [join(dir, e.name)] : []);

const FONTS = ['DMSans-Regular', 'DMSans-Medium', 'DMSans-SemiBold', 'Outfit-SemiBold', 'Outfit-Bold'];

test('exactly the five static font files are bundled, each with its OFL licence', () => {
  const ttf = readdirSync(join(root, 'assets/fonts')).filter((f) => f.endsWith('.ttf')).sort();
  assert.deepEqual(ttf, FONTS.map((f) => `${f}.ttf`).sort());
  for (const f of FONTS) assert.ok(statSync(join(root, 'assets/fonts', `${f}.ttf`)).size > 20000, f);
  for (const l of ['DMSans-OFL.txt', 'Outfit-OFL.txt']) assert.match(src(`assets/fonts/${l}`), /SIL Open Font License/);
  assert.ok(!existsSync(join(root, 'assets/fonts/CormorantGaramond-Regular.ttf')));
  assert.ok(!existsSync(join(root, 'assets/fonts/Lora-Regular.ttf')));
});

test('the theme defines the families, the files and the type scale in one place', () => {
  for (const f of FONTS) assert.match(theme, new RegExp(`'${f}': require\\('\\.\\./assets/fonts/${f}\\.ttf'\\)`));
  assert.match(theme, /regular: 'DMSans-Regular'/);
  assert.match(theme, /displayBold: 'Outfit-Bold'/);
  for (const v of ['brand', 'display', 'editorial', 'title', 'heading']) {
    assert.match(theme, new RegExp(`${v}: \\{[^}]*family: 'display' \\}`), v);
  }
  for (const v of ['bodyStrong', 'body', 'label', 'caption', 'overline']) {
    assert.match(theme, new RegExp(`${v}: \\{[^}]*family: 'sans' \\}`), v);
  }
  assert.match(src('app/_layout.tsx'), /useFonts\(FONT_FILES\)/);
});

test('font files are referenced only by the theme; no screen names a font directly', () => {
  const offenders = [];
  for (const f of [...files('app'), ...files('src')]) {
    const s = src(f);
    if (f !== 'src/theme.ts' && /assets\/fonts\//.test(s)) offenders.push(`${f}: font file`);
    if (/Lora|PlusJakarta|CormorantGaramond/.test(s)) offenders.push(`${f}: old font`);
    // a fontFamily must come from the tokens (StartupDiagnostics uses monospace deliberately)
    for (const m of s.matchAll(/fontFamily:\s*['"`]([^'"`]+)['"`]/g)) if (m[1] !== 'monospace') offenders.push(`${f}: ${m[1]}`);
  }
  assert.deepEqual(offenders, []);
});

test('AppText picks the family from the preset and maps weights to bundled files', async () => {
  const s = src('src/components/AppText.tsx');
  assert.match(s, /const f: Family = family \?\? \(preset\?\.family as Family \| undefined\) \?\? 'sans';/);
  assert.match(s, /if \(family === 'display' \|\| family === 'serif'\)/);
  assert.match(s, /maxFontSizeMultiplier=\{1\.6\}/);          // large system text still scales, within limits
});

test('brand palette: Playful Intelligence Lagoon Teal brand, no old muted green or violet anywhere in the app', () => {
  assert.match(theme, /brand: palette\.teal/);
  assert.match(theme, /teal: '#0E6B6E'/);
  for (const f of [...files('app'), ...files('src')]) {
    assert.doesNotMatch(src(f), /#4A7C59|#E7F0E9|#7C3AED|#8B5CF6|violet|purple/i, f);
  }
});
