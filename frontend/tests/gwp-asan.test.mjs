// The Hermes / GWP-ASan crash workaround stays in place (frontend/plugins/withGwpAsanDisabled.js).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const app = JSON.parse(readFileSync(new URL('../app.json', import.meta.url), 'utf8'));

test('the GWP-ASan plugin is registered in app.json', () => {
  assert.ok(app.expo.plugins.includes('./plugins/withGwpAsanDisabled'));
});

test('the plugin sets android:gwpAsanMode="never" on <application> and keeps other attributes', async () => {
  // Run the plugin's manifest step on a minimal manifest, without Expo's mod pipeline.
  const Module = require('node:module');
  const orig = Module._load;
  Module._load = function (req, ...rest) {
    if (req === 'expo/config-plugins') return { withAndroidManifest: (cfg, fn) => fn(cfg) };
    return orig.call(this, req, ...rest);
  };
  try {
    const plugin = require('../plugins/withGwpAsanDisabled.js');
    const cfg = { modResults: { manifest: { application: [{ $: { 'android:name': '.MainApplication' } }] } } };
    const out = plugin(cfg);
    assert.equal(out.modResults.manifest.application[0].$['android:gwpAsanMode'], 'never');
    assert.equal(out.modResults.manifest.application[0].$['android:name'], '.MainApplication');
  } finally {
    Module._load = orig;
  }
});

test('the release APK check fails if the attribute is missing', () => {
  const v = readFileSync(new URL('../../.github/scripts/verify-apk.sh', import.meta.url), 'utf8');
  assert.match(v, /gwpAsanMode missing from the manifest/);
});
