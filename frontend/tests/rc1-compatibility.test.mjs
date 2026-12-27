import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const read = (rel) => fs.readFileSync(path.join(root, rel), 'utf8');

test('all five core tabs use theme tokens and have loading/empty/error handling', () => {
  for (const tab of ['home.tsx', 'discover.tsx', 'practice.tsx', 'saved.tsx', 'profile.tsx']) {
    const src = read(`app/(tabs)/${tab}`);
    assert.match(src, /useTheme\(/, `${tab} must read colors from useTheme()`);
    assert.match(src, /isLoading|Skeleton/, `${tab} must handle loading states`);
  }
  for (const tab of ['home.tsx', 'discover.tsx', 'saved.tsx']) {
    const src = read(`app/(tabs)/${tab}`);
    assert.match(src, /EmptyState/, `${tab} must render EmptyState for empty/error states`);
  }
});

test('360dp phones keep two-column HomeActionBento layout', () => {
  const src = read('src/components/learning/HomeActionBento.tsx');
  const m = src.match(/SIDE_BY_SIDE_MIN_WIDTH\s*=\s*(\d+)/);
  assert.ok(m, 'SIDE_BY_SIDE_MIN_WIDTH constant must exist');
  assert.ok(Number(m[1]) <= 320, `expected <= 320 for 360dp phones, got ${m[1]}`);
});

test('animated UI components respect reduced-motion preferences', () => {
  for (const rel of [
    'app/(tabs)/home.tsx',
    'app/(tabs)/practice.tsx',
    'src/components/learning/HomeActionBento.tsx',
    'src/components/learning/CollectionTile.tsx',
    'src/components/learning/StreakPill.tsx',
    'src/components/ProgressBar.tsx',
  ]) {
    const src = read(rel);
    assert.match(src, /useReducedMotion/, `${rel} must respect useReducedMotion`);
  }
});

test('package.json preserves react-native-svg css-select security override', () => {
  const pkg = JSON.parse(read('package.json'));
  assert.equal(pkg.overrides?.['react-native-svg']?.['css-select'], '7.0.0');
});
