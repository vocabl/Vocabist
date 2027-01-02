// Admin 2.0 on the Expo admin: permission-aware navigation, refusal messages, and no learner sign-out
// when only the 12-hour admin session limit is reached. The backend enforces every rule; these tests make sure
// the mobile admin follows it and never offers a way around step-up.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { isSessionExpiry } from '../src/utils/requestPolicy.ts';
import { adminRefusalMessage, canSee } from '../src/utils/adminAccess.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('an admin-route 401 never starts the learner sign-out flow', () => {
  assert.equal(isSessionExpiry(401, '/admin/ai/models', true), false);
  assert.equal(isSessionExpiry(401, '/admin/dashboard?x=1', true), false);
  assert.equal(isSessionExpiry(401, '/home/summary', true), true);
});

test('refusals are explained, and step-up is sent to the admin web', () => {
  assert.match(adminRefusalMessage('step_up_required', 'x'), /admin web/);
  assert.match(adminRefusalMessage('permission_required', 'x'), /role/);
  assert.match(adminRefusalMessage('admin_session_expired', 'x'), /12-hour/);
  assert.equal(adminRefusalMessage('something_else', 'fallback'), 'fallback');
});

test('menu items need a reported permission', () => {
  assert.equal(canSee(['content.read'], 'content.read'), true);
  assert.equal(canSee(['content.read'], 'ai.read'), false);
  assert.equal(canSee(undefined, 'content.read'), false);
});

test('every admin home item declares a permission and the list is filtered by it', () => {
  const home = src('app/admin/index.tsx');
  const items = home.match(/\{ href: '\/admin\/[^']+'/g) ?? [];
  const withPerm = home.match(/\{ href: '\/admin\/[^']+', perm: '[a-z.]+'/g) ?? [];
  assert.ok(items.length >= 16);
  assert.equal(withPerm.length, items.length);
  assert.match(home, /NAV\.filter\(\(n\) => can\(n\.perm\)\)/);
});

test('the mobile admin has no step-up screen and no entitlement, support or flag calls', () => {
  const api = src('src/api/admin.ts');
  for (const path of ['/admin/step-up', '/admin/entitlements', '/admin/users/', '/admin/flags', '/admin/announcements']) {
    assert.equal(api.includes(path), false, path);
  }
});

test('bulk actions send the typed count and "all" embeddings send the confirmation', () => {
  const api = src('src/api/admin.ts');
  assert.match(api, /bulk-approve', \{ method: 'POST', body: \{ \.\.\.body, confirm: \(body\?\.word_ids \?\? \[\]\)\.length \} \}/);
  assert.match(src('app/admin/embeddings.tsx'), /mode === 'all' \? \{ mode, confirm: 'all' \}/);
});
