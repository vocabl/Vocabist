import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const root = path.resolve(import.meta.dirname, '..');

test('Social Hub screen exists, integrates Profile entry without crowding 5-tab bar, and uses real API', () => {
  const hub = fs.readFileSync(path.join(root, 'app/social/index.tsx'), 'utf8');
  const api = fs.readFileSync(path.join(root, 'src/api/social.ts'), 'utf8');
  const profile = fs.readFileSync(path.join(root, 'app/(tabs)/profile.tsx'), 'utf8');

  assert.match(hub, /social-hub-screen/);
  for (const tab of ['feed', 'discover', 'communities', 'shared', 'challenges', 'alerts', 'profile']) {
    assert.match(hub, new RegExp(`key: '${tab}'`));
  }
  assert.match(hub, /socialApi\.getFeed/);
  assert.match(hub, /socialApi\.createCommunity/);
  assert.match(hub, /socialApi\.copySharedCollection/);
  assert.match(hub, /socialApi\.joinChallenge/);
  assert.match(hub, /Private notes, review history, email, and FSRS-6 data are never shown publicly/);
  assert.match(api, /\/social\/leaderboards/);
  assert.match(profile, /go\('\/social'\)/);
});

test('5-tab bottom navigation stays five tabs (Social never gets one)', () => {
  const nav = fs.readFileSync(path.join(root, 'src/navigation.ts'), 'utf8');
  const tabs = nav.slice(nav.indexOf('export const TABS'), nav.indexOf('export const CENTER_TAB_INDEX'));
  const names = tabs.match(/name:\s*'(home|discover|raman|practice|profile)'/g) ?? [];
  assert.equal(names.length, 5);
  assert.ok(!/name:\s*'social'/.test(nav));
});
