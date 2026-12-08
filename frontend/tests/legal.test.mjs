// Legal pages: no placeholder values; one draft notice until the owner supplies every detail;
// owner values are validated, never invented.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { legalStatus, listText, readLegal } from '../src/legal.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');
const FULL = {
  EXPO_PUBLIC_OPERATOR_NAME: 'Example Learning Ltd',
  EXPO_PUBLIC_OPERATOR_ADDRESS: '1 Example Street, Exampletown',
  EXPO_PUBLIC_SUPPORT_EMAIL: 'help@example.com',
  EXPO_PUBLIC_LEGAL_UPDATED: '2027-01-15',
  EXPO_PUBLIC_MINIMUM_AGE: '16',
  EXPO_PUBLIC_GOVERNING_LAW: 'the laws of Ireland',
};

test('nothing set: both pages are drafts and name every missing detail', () => {
  const l = readLegal({});
  const p = legalStatus(l, 'privacy');
  const t = legalStatus(l, 'terms');
  assert.equal(p.final, false);
  assert.deepEqual(p.missing, ['who operates Vocabist', 'a postal address', 'a contact email', 'the minimum age',
    'the date of the operator’s legal review']);
  assert.ok(t.missing.includes('the governing law') && !t.missing.includes('the minimum age'));
});

test('every detail set: final, with the review date', () => {
  const l = readLegal(FULL);
  assert.equal(legalStatus(l, 'privacy').final, true);
  assert.equal(legalStatus(l, 'terms').final, true);
  assert.equal(l.minimumAge, 16);
});

test('owner values are validated, not trusted blindly', () => {
  for (const bad of ['', ' ', '12', '22', 'sixteen', '16.5', '-16']) {
    assert.equal(readLegal({ EXPO_PUBLIC_MINIMUM_AGE: bad }).minimumAge, null, bad);
  }
  assert.equal(readLegal({ EXPO_PUBLIC_LEGAL_UPDATED: 'January 2027' }).updated, null);
  assert.equal(readLegal({ EXPO_PUBLIC_OPERATOR_NAME: '   ' }).operator, null);
  assert.equal(legalStatus(readLegal({ ...FULL, EXPO_PUBLIC_LEGAL_UPDATED: 'soon' }), 'privacy').final, false);
});

test('listText reads naturally', () => {
  assert.equal(listText(['a']), 'a');
  assert.equal(listText(['a', 'b']), 'a and b');
  assert.equal(listText(['a', 'b', 'c']), 'a, b and c');
});

test('no placeholder text is shown anywhere in the app', () => {
  for (const f of ['src/components/LegalPage.tsx', 'app/legal/privacy.tsx', 'app/legal/terms.tsx', 'app/(tabs)/profile.tsx']) {
    const s = src(f);
    assert.doesNotMatch(s, /Not provided yet|NOT_PROVIDED|has not been (specified|set) by the operator/, f);
  }
  const page = src('src/components/LegalPage.tsx');
  assert.match(page, /testID="legal-draft-notice"/);
  assert.match(page, /legalStatus\(legal, kind\)/);
  assert.match(src('app/legal/privacy.tsx'), /kind="privacy"/);
  assert.match(src('app/legal/terms.tsx'), /kind="terms"/);
});

test('the age and governing-law sections appear only when the owner set them', () => {
  assert.match(src('app/legal/privacy.tsx'), /\.\.\.\(legal\.minimumAge\s*\?/);
  assert.match(src('app/legal/terms.tsx'), /\.\.\.\(legal\.governingLaw \?/);
});

test('privacy and deletion texts match what the backend deletes and keeps', () => {
  const privacy = src('app/legal/privacy.tsx');
  const del = src('app/account-delete.tsx');
  // learning_paths and learning_sessions are removed through the users foreign key (ON DELETE CASCADE)
  assert.match(privacy, /learning paths/);
  assert.match(del, /learning paths/);
  // entitlement_audit_log and billing_events have no foreign key to users: they are kept
  assert.match(privacy, /records of changes to Pro access/);
  assert.match(del, /Records of Pro access changes and payment\s+notifications/);
  const base = readFileSync(new URL('../../backend/db/base.py', import.meta.url), 'utf8');
  for (const t of ['user_sessions', 'analytics_events', 'saved_words', 'user_word_progress', 'profiles']) {
    assert.match(base, new RegExp(`"${t}"`), `${t} is deleted with the account`);
  }
});
