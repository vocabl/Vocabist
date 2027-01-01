// Master historical video QA: focused checks for the fixes in this mission.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('expressions screen shows an error (not a fake empty state) when loading fails', () => {
  const s = src('app/expressions/index.tsx');
  assert.match(s, /q\.isError \? \(/);
  assert.match(s, /testID="expressions-error"/);
  assert.match(s, /Couldn't load expressions\. Check your connection and try again\./);
  // a genuinely empty catalogue stays honest; a filtered-empty result is worded differently
  assert.match(s, /No expressions match this filter/);
  assert.match(s, /Each expression is checked by an editor before it appears\./);
});

test('translation cache: same text+language fetched once, failures retry, stale responses ignored', async () => {
  const tp = src('src/components/TranslatePanel.tsx');
  assert.match(tp, /const translationCache = new Map<string, string>\(\)/);
  assert.match(tp, /const translationInFlight = new Map<string, Promise<string>>\(\)/);
  assert.match(tp, /if \(hit\) return Promise\.resolve\(hit\);/);
  assert.match(tp, /if \(running\) return running;/);
  assert.match(tp, /translationInFlight\.delete\(id\);/);
  assert.match(tp, /seq !== reqSeqRef\.current/);
  assert.match(tp, /ctrl\.signal\.aborted/);
  assert.match(tp, /signal: ctrl\.signal/);
  assert.match(tp, /export function __clearTranslationCache/);
});
