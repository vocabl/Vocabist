// Track B review readiness: the admin Review Queue and the listening / drills / collections screen. Plain Node.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  COLLECTIONS, COLLECTION_LABELS, REVIEW_PAGE, auditLine, reasonReady, reviewErrorText, reviewQuery,
} from '../src/utils/adminReview.ts';
import { FLAG_NAMES, contentV2Query, wordReviewLines } from '../src/utils/adminContentV2.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('the review queue query sends the collection filter and the page offset', () => {
  assert.equal(reviewQuery({}), `limit=${REVIEW_PAGE}`);
  assert.equal(reviewQuery({ collection: 'phrasal_verbs', search: "i-m-afraid" }, 50, 100),
    'limit=50&offset=100&search=i-m-afraid&collection=phrasal_verbs');
  assert.equal(reviewQuery({ collection: '' }, 50, 0), 'limit=50');
  assert.deepEqual(COLLECTIONS, ['', 'real_world_english', 'idioms_expressions', 'phrasal_verbs']);
  assert.equal(COLLECTION_LABELS.idioms_expressions, 'Idioms and expressions');
});

test('a reject or reopen reason needs 3 characters, as the server requires', () => {
  assert.equal(reasonReady(''), false);
  assert.equal(reasonReady('  ab '), false);
  assert.equal(reasonReady(undefined), false);
  assert.equal(reasonReady('wrong sense'), true);
});

test('a 409 tells the reviewer someone else changed the item', () => {
  assert.match(reviewErrorText(409, 'The word changed status meanwhile. Reload and try again.'), /reloaded/);
  assert.equal(reviewErrorText(400, 'Not ready'), 'Not ready');
  assert.equal(reviewErrorText(undefined, '', 'Failed'), 'Failed');
});

test('audit lines show when, what, the status move, who and why', () => {
  assert.equal(auditLine({ created_at: '2026-12-15T13:40:17.123Z', action: 'status_change', from_status: 'REVIEW',
    to_status: 'ARCHIVED', actor: 'admin-1', reason: 'definition is wrong' }),
  '2026-12-15 13:40 status_change REVIEW → ARCHIVED by admin-1 · definition is wrong');
  assert.equal(auditLine({ action: 'import', actor: 'workflow' }), 'import by workflow');
});

test('the word preview lists every field a reviewer checks, with unresolved related words marked', () => {
  const lines = wordReviewLines({
    headword: 'join in', entry_type: 'phrasal_verb', part_of_speech: 'verb', cefr: 'A2', content_collection: 'phrasal_verbs',
    simple_definition: 'to take part', example: 'Everyone joined in the song.', synonyms: ['participate'], antonyms: [],
    phrasal: { verb: 'join', particle: 'in', separable: false, transitive: false },
    pronunciation: { us: { ipa: '/dʒɔɪn ɪn/' } }, relations: { synonyms: [{ headword: 'participate', ref: null }] },
  });
  assert.deepEqual(lines, [
    'Headword: join in', 'Type: phrasal_verb · verb', 'Level: A2', 'Collection: Phrasal verbs', 'Definition: to take part',
    'Example: Everyone joined in the song.', 'IPA: US /dʒɔɪn ɪn/', 'Synonyms: participate',
    'Phrasal verb: join in inseparable intransitive', 'Related: synonyms participate (not in the library)',
  ]);
  assert.deepEqual(wordReviewLines({}), []);
  assert.equal(FLAG_NAMES.same_id_existing_word, 'Same id: an earlier word is stored');
});

test('the content screen can filter by level and flag', () => {
  assert.equal(contentV2Query('drills', { level: 'B1', flag: 'ipa_needs_expert_check' }),
    '/admin/content/drills?offset=0&limit=20&level=B1&flag=ipa_needs_expert_check');
});

test('review screens: collection filter, paging, reject reason, confirmation, history, reopen', () => {
  const review = src('app/admin/review.tsx');
  for (const needle of ['review-collection', 'review-next', 'review-prev', 'reject-reason-', 'reasonReady(reason[w.id])',
    'confirm-publish-yes-', 'adminApi.wordAudit', 'Show review history', 'reviewErrorText']) {
    assert.ok(review.includes(needle), needle);
  }
  assert.ok(!review.includes('adminApi.reject(w.id)'), 'reject must send the reason');
  const content = src('app/admin/content.tsx');
  for (const needle of ['v2-level-', 'v2-flag-', 'v2-confirm-yes-', 'v2-reopen-', 'wordReviewLines(d.stored ?? d.draft',
    'v2-same-id-', "x.status === 'REVIEW'", 'auditLine(a)']) {
    assert.ok(content.includes(needle), needle);
  }
  const api = src('src/api/admin.ts');
  assert.match(api, /reopen: \(id: string, reason: string\)/);
  assert.match(api, /contentV2Reopen: \(kind: ContentV2Kind, id: string, reason: string\)/);
});
