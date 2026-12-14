// Real-world English / Easily Confused Words lists and the admin library screen. Plain Node.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  LIBRARY_PAGE, countLine, emptyCopy, filtersActive, levelChips, listPath, mergeById, nextOffset,
} from '../src/utils/library.ts';
import { EDITABLE, editableJson, importSummary, parseEdit } from '../src/utils/adminLibrary.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('list paths carry search, category, level and the page', () => {
  assert.equal(listPath('/comparisons', {}, 0), `/comparisons?limit=${LIBRARY_PAGE}&offset=0`);
  assert.equal(listPath('/scenarios', { q: '  check in ', category: 'hotels', level: 'B1' }, 40, 20),
    '/scenarios?limit=20&offset=40&q=check+in&category=hotels&level=B1');
  assert.equal(listPath('/comparisons', { q: 'x'.repeat(200) }, 0).length < 140, true);   // query capped at 80
});

test('paging stops when every match is loaded or a page comes back empty', () => {
  const p = (n) => Array.from({ length: n }, (_, i) => ({ id: String(i) }));
  assert.equal(nextOffset({ total: 45 }, [p(20)]), 20);
  assert.equal(nextOffset({ total: 45 }, [p(20), p(20)]), 40);
  assert.equal(nextOffset({ total: 45 }, [p(20), p(20), p(5)]), undefined);
  assert.equal(nextOffset({ total: 45 }, [p(20), []]), undefined);
  assert.equal(nextOffset({}, [p(20)]), undefined);                     // older server without total
  assert.deepEqual(mergeById([[{ id: 'a' }, { id: 'b' }], [{ id: 'b' }, { id: 'c' }]]).map((x) => x.id), ['a', 'b', 'c']);
});

test('empty states say why the list is empty', () => {
  assert.match(emptyCopy('scenarios', { available: false }, {}).title, /not available yet/);
  const none = emptyCopy('comparisons', { available: true, total: 0 }, {});
  assert.equal(none.title, 'No comparisons published yet');
  assert.match(none.description, /after an editor has reviewed them/);
  const filtered = emptyCopy('scenarios', { available: true, total: 0 }, { q: 'zzz' });
  assert.equal(filtered.title, 'No matches');
  assert.match(filtered.description, /clear the filters/);
  assert.equal(filtersActive({ q: '  ' }), false);
  assert.equal(filtersActive({ level: 'B2' }), true);
});

test('level chips only for levels that have items, in CEFR order; count line', () => {
  assert.deepEqual(levelChips({ C1: 2, A2: 5, B1: 0 }), ['A2', 'C1']);
  assert.deepEqual(levelChips(undefined), []);
  assert.equal(countLine(20, 155), 'Showing 20 of 155');
  assert.equal(countLine(5, 5), '5 items');
  assert.equal(countLine(0, 0), '');
});

test('learner lists search, filter and load more; no unexplained empty screen', () => {
  for (const [file, base] of [['app/scenarios/index.tsx', 'scenarios'], ['app/comparisons/index.tsx', 'comparisons']]) {
    const s = src(file);
    assert.match(s, new RegExp(`useLibraryList<[A-Za-z]+, '${base}'>\\('/${base}', '${base}'\\)`));
    assert.match(s, /<LibraryFilters /);
    assert.match(s, new RegExp(`testID="${base}-more"`));
    assert.match(s, /q\.fetchNextPage\(\)/);
    assert.match(s, new RegExp(`emptyCopy\\('${base}'`));
    assert.match(s, new RegExp(`testID: '${base}-retry'`));          // a failed load can be retried
    assert.doesNotMatch(s, /Nothing here yet|No situations yet/);
  }
  const f = src('src/components/LibraryFilters.tsx');
  assert.match(f, /from '\.\/Scrollable'/);
  assert.match(src('src/hooks/useLibraryList.ts'), /useInfiniteQuery/);
});

test('comparison pages show part of speech, when to use it and every example', () => {
  const s = src('app/comparisons/[id].tsx');
  assert.match(s, /it\.part_of_speech/);
  assert.match(s, /When to use it: /);
  assert.match(s, /\(it\.examples\?\.length \? it\.examples : \[it\.example\]\)\.map/);
});

test('admin edit box: only editable fields, only real changes', () => {
  const stored = { id: 'x', status: 'REVIEW', title: 'T', summary: 'S long enough', items: [1] };
  const json = editableJson('comparisons', stored);
  assert.deepEqual(Object.keys(JSON.parse(json)), ['title', 'summary', 'items']);
  assert.deepEqual(parseEdit('comparisons', 'nope', stored), { ok: false, error: 'This is not valid JSON.' });
  assert.deepEqual(parseEdit('comparisons', '[1]', stored), { ok: false, error: 'Enter one JSON object.' });
  assert.match(parseEdit('comparisons', '{"status":"PUBLISHED"}', stored).error, /cannot be edited: status/);
  assert.deepEqual(parseEdit('comparisons', json, stored), { ok: false, error: 'Nothing changed.' });
  assert.deepEqual(parseEdit('comparisons', '{"title":"New","items":[1]}', stored), { ok: true, changes: { title: 'New' } });
  assert.ok(EDITABLE.scenarios.includes('response_tasks') && !EDITABLE.scenarios.includes('status'));
  assert.equal(importSummary({ added: ['a'], exists: ['b', 'c'], needs_migration: ['d'], not_ready: [], failed: [] }),
    '1 added as pending review · 2 already imported · 1 need migration 026');
});

test('admin library: preview, import as review, publish only after "I reviewed this", reject needs a reason', () => {
  const s = src('app/admin/library.tsx');
  assert.match(s, /adminApi\.library\(kind, \{ q: term, status, category, level, edition, flag, offset: pageParam, limit: PAGE \}\)/);
  assert.match(s, /adminApi\.importLibrary\(kind\)/);
  assert.match(s, /disabled=\{busy \|\| !reviewed\[x\.id\]\}/);
  assert.match(s, /adminApi\.publishScenario\(x\.id, !!reviewed\[x\.id\]\) : adminApi\.publishComparison\(x\.id, !!reviewed\[x\.id\]\)/);
  assert.match(s, /disabled=\{busy \|\| !\(reason\[x\.id\] \?\? ''\)\.trim\(\)\}/);
  assert.match(s, /Not imported yet: this is the repository draft/);
  assert.match(s, /testID="library-more"/);
  assert.match(s, /from '@\/src\/components\/Scrollable'/);
  assert.match(src('app/admin/index.tsx'), /href: '\/admin\/library'/);
  const api = src('src/api/admin.ts');
  assert.match(api, /'\/admin\/library\/import', \{ method: 'POST', body: batch \? \{ kind, batch \} : \{ kind \}/);
  assert.match(api, /archiveScenarioWithReason/);
});

test('bulk review needs a pending selection, a reason or an explicit review, and repeats the count', async () => {
  const { bulkBody, bulkSelectable, bulkSummary, flagText, BULK_MAX } = await import('../src/utils/adminLibrary.ts');
  assert.deepEqual(bulkSelectable([{ id: 'a', status: 'REVIEW' }, { id: 'b', status: 'PUBLISHED' }, { id: 'c', status: 'NOT_IMPORTED' }]), ['a']);
  assert.equal(bulkBody('scenarios', [], 'reject', { reason: 'bad' }).ok, false);
  assert.equal(bulkBody('scenarios', ['a'], 'reject', { reason: ' x ' }).ok, false);
  assert.equal(bulkBody('scenarios', ['a'], 'publish', {}).ok, false);
  assert.equal(bulkBody('scenarios', Array.from({ length: BULK_MAX + 1 }, (_, i) => `x${i}`), 'reject', { reason: 'too many' }).ok, false);
  assert.deepEqual(bulkBody('comparisons', ['a', 'b', 'a'], 'reject', { reason: ' needs rewrite ' }),
    { ok: true, body: { kind: 'comparisons', ids: ['a', 'b'], action: 'reject', reason: 'needs rewrite', confirm: 2 } });
  assert.deepEqual(bulkBody('scenarios', ['a'], 'publish', { reviewed: true }),
    { ok: true, body: { kind: 'scenarios', ids: ['a'], action: 'publish', reviewed: true, confirm: 1 } });
  assert.equal(bulkSummary({ action: 'publish', changed: ['a'], skipped: [{}], blocked: [{}], conflict: [], not_found: [] }),
    '1 published · 1 failed the publish checks · 1 no longer pending');
  assert.equal(flagText('regional_usage_claim'), 'Check the British / American usage note');
  assert.equal(flagText('sensitive_topic:drug dealer'), 'Sensitive topic: drug dealer');
});

test('the library screen offers edition and flag filters, metadata and a bulk bar; v2 is not imported from the app', () => {
  const s = src('app/admin/library.tsx');
  for (const id of ['library-edition-', 'library-flag-', 'library-meta-', 'library-bulk-reject', 'library-bulk-publish', 'library-bulk-reviewed']) {
    assert.ok(s.includes(id), id);
  }
  assert.ok(s.includes('Import first-edition') && s.includes('imported by the production import workflow'));
  assert.ok(s.includes("disabled={busy || !selected.length || !bulkReviewed}"));
});
