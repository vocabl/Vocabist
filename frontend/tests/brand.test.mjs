// The approved Vocabist logo (final and locked) and the locked daily-goal definitions.
// Plain Node, no network.
import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { dayMetricRows, goalLabel, METRIC_LABELS } from '../src/utils/dailyGoal.ts';

const ROOT = fileURLToPath(new URL('../', import.meta.url));
const read = (p) => readFileSync(join(ROOT, p));
const src = (p) => read(p).toString('utf8');
const sha = (p) => createHash('sha256').update(read(p)).digest('hex');
const manifest = JSON.parse(src('assets/brand/manifest.json'));

/** Width and height from a PNG header (IHDR). */
function pngSize(p) {
  const b = read(p);
  assert.equal(b.subarray(0, 8).toString('hex'), '89504e470d0a1a0a', `${p} is not a PNG`);
  return [b.readUInt32BE(16), b.readUInt32BE(20)];
}
/** Width and height of a baseline/progressive JPEG (SOF marker). */
function jpegSize(p) {
  const b = read(p);
  assert.equal(b.readUInt16BE(0), 0xffd8, `${p} is not a JPEG`);
  let i = 2;
  while (i < b.length) {
    const m = b[i + 1];
    if (m >= 0xc0 && m <= 0xc3) return [b.readUInt16BE(i + 7), b.readUInt16BE(i + 5)];
    i += 2 + b.readUInt16BE(i + 2);
  }
  throw new Error('no SOF');
}

const ORIGINAL = 'assets/brand/source/vocabist-logo-original.jpg';
const ORIGINAL_SHA256 = '19624da906dd9985eb09838e62264fefb8cad4643cfa1b770735dbff59c751e0';

test('the owner-supplied logo is kept byte for byte, with a lossless master', () => {
  assert.ok(existsSync(join(ROOT, ORIGINAL)));
  assert.equal(sha(ORIGINAL), ORIGINAL_SHA256);
  assert.deepEqual(jpegSize(ORIGINAL), [1536, 512]);
  assert.equal(manifest.original.sha256, ORIGINAL_SHA256);
  assert.deepEqual(pngSize('assets/brand/vocabist-logo-master.png'), [1536, 512]);
  assert.equal(manifest.checks.master_pixels_identical, true);
  assert.match(manifest.approved, /Locked: only the owner can change it/);
});

test('every derived asset is the one the build recorded, and only background was removed', () => {
  for (const [rel, info] of Object.entries(manifest.outputs)) {
    assert.equal(sha(`assets/${rel}`), info.sha256, `${rel} differs from the build`);
    assert.deepEqual(pngSize(`assets/${rel}`), info.size, rel);
  }
  assert.equal(manifest.checks.non_background_pixels_changed, 0);
  assert.ok(manifest.checks.background_pixels_removed > 0);
  const build = src('../scripts/brand/make_brand_assets.py');
  assert.match(build, new RegExp(`ORIGINAL_SHA256 = "${ORIGINAL_SHA256}"`));
  assert.match(build, /def scaled\(img: Image\.Image, width: int\)[\s\S]{0,120}round\(img\.height \* width \/ img\.width\)/);
  assert.ok(!/ImageFont|draw\.text|\.text\(/.test(build), 'the build must not draw text');
});

test('aspect ratio is kept: the logo is the original crop, scaled uniformly', () => {
  const [x0, y0, x1, y1] = manifest.trim_box;
  const [w, h] = pngSize('assets/brand/vocabist-logo.png');
  assert.deepEqual([w, h], [x1 - x0, y1 - y0]);
  assert.match(src('src/components/BrandLogo.tsx'), new RegExp(`LOGO_ASPECT = ${w} / ${h};`));
  assert.match(src('src/components/BrandLogo.tsx'), /height: width \/ LOGO_ASPECT/);
  assert.match(src('src/components/BrandLogo.tsx'), /resizeMode="contain"/);
  for (const f of ['icon.png', 'adaptive-icon.png', 'favicon.png']) {
    const [a, b] = pngSize(`assets/${f}`);
    assert.equal(a, b, `${f} is square (the logo is fitted inside, not stretched)`);
  }
  assert.deepEqual(pngSize('assets/splash-icon.png'), [w, h]);
});

test('Android icon, splash and web favicon use the approved logo; no old green branding', () => {
  const app = JSON.parse(src('app.json')).expo;
  const bg = manifest.background_hex;
  assert.equal(app.icon, './assets/icon.png');
  assert.equal(app.android.adaptiveIcon.foregroundImage, './assets/adaptive-icon.png');
  assert.equal(app.android.adaptiveIcon.backgroundColor, bg);
  assert.equal(app.web.favicon, './assets/favicon.png');
  const splash = app.plugins.find((p) => Array.isArray(p) && p[0] === 'expo-splash-screen')[1];
  assert.equal(splash.image, './assets/splash-icon.png');
  assert.equal(splash.backgroundColor, bg);
  assert.equal(app.backgroundColor, bg);
  assert.ok(!/4A7C59/i.test(src('app.json')), 'old green left in app.json');
  for (const f of ['icon.png', 'adaptive-icon.png', 'splash-icon.png', 'favicon.png']) {
    assert.ok(manifest.outputs[f], `${f} is not built from the approved logo`);
  }
});

test('the app shows the logo only through BrandLogo; no font-rendered or alternative wordmark', () => {
  assert.match(src('app/(auth)/welcome.tsx'), /<BrandLogo width=\{sz\.logo\} testID="welcome-logo" \/>/);
  assert.match(src('src/components/BrandLogo.tsx'), /require\('\.\.\/\.\.\/assets\/brand\/vocabist-logo\.png'\)/);
  const files = [];
  const walk = (d) => readdirSync(join(ROOT, d)).forEach((n) => {
    const p = `${d}/${n}`;
    if (statSync(join(ROOT, p)).isDirectory()) walk(p);
    else if (/\.tsx?$/.test(n)) files.push(p);
  });
  walk('app');
  walk('src');
  for (const f of files) {
    const s = src(f);
    assert.ok(!/VocabistMark/.test(s), `${f}: old mark`);
    // "Vocabist" set on its own as text is a typed wordmark (sentences that mention it are fine)
    assert.ok(!/>\s*Vocabist\s*</.test(s), `${f}: typed wordmark`);
    if (f !== 'src/components/BrandLogo.tsx') assert.ok(!/vocabist-logo/.test(s), `${f}: use BrandLogo`);
  }
});

test('the daily goal definitions approved in 97f6c62 are unchanged', () => {
  assert.deepEqual(METRIC_LABELS, {
    wordsPractised: 'Words practised today',
    wordsLearned: 'New words learned today',
    reviewsCompleted: 'Reviews completed today',
  });
  assert.equal(goalLabel({ done: 4, target: 12 }), '4 of 12 words practised today');
  const today = { words_practiced: 7, new_words: 3, reviews: 4, answered: 20, correct: 15 };
  assert.deepEqual(dayMetricRows({ today }).map((r) => r.value), [7, 3, 4]);
  const py = src('../backend/home_summary.py');
  assert.match(py, /"done": min\(target, len\(practiced_today\)\)/);
  assert.match(py, /reviews_today = len\(practiced_today\) - new_today/);
});
