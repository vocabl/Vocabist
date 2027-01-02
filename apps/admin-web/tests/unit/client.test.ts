// Client-side logic: API layer (CSRF header, errors, session end), content helpers, formatting.
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { ApiError, adminGet, adminSend, csrfToken, gateCodes, qs, request, setSessionEndHandler } from '../../lib/client/api.ts';
import { countByStatus, editableJson, filterRows, page, parseEdit, wordChanges } from '../../lib/client/content.ts';
import { num, pct, qualityText, statusLabel } from '../../lib/client/format.ts';
import { toSeries } from '../../lib/client/charts.ts';
import { NAV, isActive, visibleNav } from '../../components/shell/nav.ts';

type Seen = { url: string; init: RequestInit };

function mockFetch(status: number, body: unknown): Seen[] {
  const seen: Seen[] = [];
  globalThis.fetch = (async (url: string, init: RequestInit) => {
    seen.push({ url, init });
    return new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
  }) as typeof fetch;
  return seen;
}

test('requests go to this site only, with the CSRF token on state changes', async () => {
  (globalThis as { document?: unknown }).document = { cookie: 'x=1; __Host-vx_csrf=abc_DEF-123; y=2' };
  const seen = mockFetch(200, { ok: true });
  await adminGet('vocabulary/review', { search: 'run', cefr: '', limit: 25 });
  assert.equal(seen[0]!.url, '/api/proxy/admin/vocabulary/review?search=run&limit=25');
  assert.equal(new Headers(seen[0]!.init.headers).get('x-vocabist-csrf'), null);
  assert.equal(seen[0]!.init.credentials, 'same-origin');
  await adminSend('POST', 'vocabulary/w1/publish', { reviewed: true });
  assert.equal(new Headers(seen[1]!.init.headers).get('x-vocabist-csrf'), 'abc_DEF-123');
  assert.equal(seen[1]!.init.body, '{"reviewed":true}');
  delete (globalThis as { document?: unknown }).document;
});

test('errors carry status, code and a readable message; session end is signalled once', async () => {
  const ends: string[] = [];
  setSessionEndHandler((r) => ends.push(r));
  mockFetch(401, { error: 'session_expired', message: 'Sign in again.' });
  await assert.rejects(request('/api/x'), (e: unknown) => e instanceof ApiError && e.status === 401 && e.message === 'Sign in again.');
  mockFetch(403, { error: 'forbidden', message: 'Administrator access required.' });
  await assert.rejects(request('/api/x'));
  mockFetch(400, { detail: { message: 'This word is not ready to publish', readiness: { blocking: [{ code: 'MISSING_EXAMPLE' }] } } });
  await assert.rejects(request('/api/x', { method: 'POST', body: {} }), (e: unknown) =>
    e instanceof ApiError && e.message === 'This word is not ready to publish' && gateCodes(e.detail).join() === 'MISSING_EXAMPLE');
  mockFetch(422, { detail: 'days must be 1-366' });
  await assert.rejects(request('/api/x'), (e: unknown) => e instanceof ApiError && e.message === 'days must be 1-366');
  assert.deepEqual(ends, ['expired', 'forbidden']);
  globalThis.fetch = (async () => { throw new TypeError('offline'); }) as typeof fetch;
  await assert.rejects(request('/api/x'), (e: unknown) => e instanceof ApiError && e.code === 'network');
});

test('csrf cookie parsing and query strings', () => {
  assert.equal(csrfToken('a=1; vx_csrf=tok'), 'tok');
  assert.equal(csrfToken('a=1'), '');
  assert.equal(qs({ a: 'x y', b: '', c: null, d: 0, e: false }), '?a=x+y&d=0&e=false');
  assert.equal(qs({}), '');
});

test('content filtering, counting, paging', () => {
  const rows = [
    { id: '1', title: 'At the doctor’s', status: 'REVIEW', level: 'B1', category: 'health', objective: 'Describe symptoms' },
    { id: '2', title: 'Ordering food', status: 'PUBLISHED', level: 'A2', category: 'dining', objective: 'Order a meal' },
    { id: '3', title: 'Café small talk', status: 'REVIEW', level: 'A2', category: 'dining', objective: 'Chat' },
  ];
  const f = (q: Partial<{ q: string; status: string; level: string; category: string }>) =>
    filterRows(rows, { q: '', status: '', level: '', ...q }, (r) => r.objective, (r) => r.category).map((r) => r.id);
  assert.deepEqual(f({}), ['1', '2', '3']);
  assert.deepEqual(f({ status: 'REVIEW' }), ['1', '3']);
  assert.deepEqual(f({ level: 'A2', category: 'dining' }), ['2', '3']);
  assert.deepEqual(f({ q: 'cafe' }), ['3']);                         // accents folded
  assert.deepEqual(f({ q: 'order meal' }), ['2']);
  assert.deepEqual(countByStatus(rows), { REVIEW: 2, PUBLISHED: 1 });
  assert.deepEqual(page([1, 2, 3, 4, 5], 2, 2), [3, 4]);
});

test('JSON edits: editable fields only, real changes only', () => {
  const stored = { id: 'x', status: 'REVIEW', title: 'T', summary: 'S long enough', items: [1] };
  const json = editableJson('comparisons', stored);
  assert.deepEqual(Object.keys(JSON.parse(json)), ['title', 'summary', 'items']);
  assert.deepEqual(parseEdit('comparisons', 'nope', stored), { ok: false, error: 'This is not valid JSON.' });
  assert.match((parseEdit('comparisons', '{"status":"PUBLISHED"}', stored) as { error: string }).error, /cannot be edited: status/);
  assert.deepEqual(parseEdit('comparisons', json, stored), { ok: false, error: 'Nothing changed.' });
  assert.deepEqual(parseEdit('comparisons', '{"title":"New","items":[1]}', stored), { ok: true, changes: { title: 'New' } });
  assert.deepEqual(wordChanges({ simple_definition: 'old', example: 'e' }, { simple_definition: ' old ', example: '', cefr: 'B1' }),
    { example: null, cefr: 'B1' });
});

test('formatting and labels never invent values', () => {
  assert.equal(num(undefined), '—');
  assert.equal(num(12345), '12,345');
  assert.equal(pct(null), '—');
  assert.equal(statusLabel('REVIEW'), 'Pending review');
  assert.equal(qualityText('AI_NOT_REVIEWED'), 'AI-written: a person must check it');
  assert.equal(qualityText('SOMETHING_NEW'), 'Something new');
  const s = toSeries({ a: 1, b: 5, c: 3 });
  assert.deepEqual(s.map((x) => x.name), ['b', 'c', 'a']);
  assert.equal(toSeries(Object.fromEntries(Array.from({ length: 15 }, (_, i) => [`k${i}`, 1])), undefined, 10).at(-1)!.value, 6);
});

test('navigation covers every module and marks the active page', () => {
  assert.deepEqual(NAV.map((n) => n.href), ['/', '/analytics', '/users', '/support', '/subscriptions', '/vocabulary', '/content/words',
    '/comparisons', '/situations', '/content/listening', '/content/drills', '/exams', '/syllabus', '/jobs', '/games', '/announcements', '/ai', '/flags',
    '/health', '/settings', '/audit', '/admins']);
  // every item needs a permission; an administrator without permissions sees nothing
  assert.ok(NAV.every((n) => /^[a-z]+\.[a-z_.]+$/.test(n.perm)));
  assert.deepEqual(visibleNav([]), []);
  assert.deepEqual(visibleNav(['support.cases', 'users.read']).map((n) => n.href), ['/users', '/support']);
  assert.equal(isActive('/vocabulary/w1', '/vocabulary'), true);
  assert.equal(isActive('/vocabulary', '/'), false);
  assert.equal(isActive('/', '/'), true);
});
