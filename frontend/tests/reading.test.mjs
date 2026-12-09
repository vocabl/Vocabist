// Phase 6: reading, tap-to-learn, saving from context and Learn from Text. Plain Node, no network.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  addContext, articleParagraphs, continueReading, contextsKey, filterArticles, progressLabel, readingKey,
  recentlyRead, recordReading, scrollProgress, topicsWithArticles, wordKey, CONTEXTS_PER_WORD, READING_KEEP,
} from '../src/utils/reading.ts';
import { contextNote, lookupPath, lookupToken, viewFromResult } from '../src/utils/wordLookup.ts';
import {
  MAX_CHARS, SESSION_MAX, extractErrorMessage, itemLabel, preselect, sessionHref, textProblem, toggleWord,
} from '../src/utils/learnFromText.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');
const words = (ps) => ps.flatMap((p) => p.tokens.filter((t) => t.kind === 'word'));

// --------------------------------------------------------------------------- word selection
test('only the word is tappable: punctuation, quotes and dashes stay outside it', () => {
  const ps = articleParagraphs('“Hello,” said Zoë. It’s a well-known café — open at 9!\n\nA new paragraph.');
  assert.equal(ps.length, 2);
  assert.deepEqual(words(ps).map((t) => t.text), ['Hello', 'said', 'Zoë', 'It’s', 'well-known', 'café', 'open', 'new', 'paragraph']);
  assert.deepEqual(words(ps).map((t) => t.key), ['hello', 'said', 'zoë', "it's", 'well-known', 'café', 'open', 'new', 'paragraph']);
  // the full text is still rendered, character for character (except paragraph breaks)
  assert.equal(ps[0].tokens.map((t) => t.text).join(''), '“Hello,” said Zoë. It’s a well-known café — open at 9!');
  // the sentence each word belongs to is the context sent with a lookup
  const well = words(ps).find((t) => t.key === 'well-known');
  assert.equal(ps[0].sentences[well.sentence], 'It’s a well-known café — open at 9!');
  // indexes are unique, so a tap highlights one word only
  const idx = words(ps).map((t) => t.index);
  assert.equal(new Set(idx).size, idx.length);
});

test('long articles are split without losing text, and empty bodies are safe', () => {
  const body = Array.from({ length: 400 }, (_, i) => `Sentence number ${i} talks about reading.`).join(' ');
  const ps = articleParagraphs(body);
  assert.equal(ps[0].sentences.length, 400);
  assert.equal(ps[0].tokens.map((t) => t.text).join(''), body);
  assert.deepEqual(articleParagraphs(''), []);
  assert.deepEqual(articleParagraphs(undefined), []);
});

test('the lookup key keeps apostrophes, hyphens and accents and matches the server rule', () => {
  for (const [raw, key] of [['Habits,', 'habits'], ['an', null], ['Don’t', "don't"], ['“well-known”', 'well-known'],
    ['Café!', 'café'], ['42', null], ['—', null], ['naïve', 'naïve']]) {
    assert.equal(wordKey(raw), key, raw);
    assert.equal(lookupToken(raw), key, `${raw} (wordLookup copy)`);
  }
  assert.equal(lookupPath('bright', 'She is   a bright student.'), '/lookup?word=bright&context=She+is+a+bright+student.');
  assert.equal(lookupPath('bright', ''), '/lookup?word=bright');
  assert.ok(lookupPath('x', 'y'.repeat(900)).length < 600);                 // the sentence is bounded
});

test('the sheet says when a meaning was chosen for the sentence, and never invents one', () => {
  assert.match(contextNote({ context_sense: { definition: 'clever' } }), /chosen automatically/);
  assert.equal(contextNote({ in_context: true, source: 'dictionary' }), 'Meaning chosen to fit this sentence');
  assert.equal(contextNote({ in_context: false, source: 'dictionary' }), null);
  assert.equal(contextNote(null), null);
  assert.equal(viewFromResult('x', { found: true, simple_definition: '', in_bank: false, headword: 'x' }).kind, 'not_found');
});

// --------------------------------------------------------------------------- reading progress
test('reading progress: real scroll position only, forward-moving, newest 20 kept', () => {
  assert.equal(scrollProgress(0, 2000, 800), 0);
  assert.equal(scrollProgress(600, 2000, 800), 0.5);
  assert.equal(scrollProgress(5000, 2000, 800), 1);
  assert.equal(scrollProgress(0, 500, 800), 1);                               // fits on one screen
  assert.equal(scrollProgress(0, 0, 800), 0);
  let log = recordReading(null, { id: 'a', title: 'A', level: 'B1', minutes: 4, progress: 0.4, offset: 900 }, 1000);
  // opening again only touches it: the stored position is kept
  log = recordReading(log, { id: 'a', title: 'A', level: 'B1', minutes: 4 }, 2000);
  assert.equal(log.a.offset, 900);
  assert.equal(log.a.progress, 0.4);
  assert.equal(log.a.updatedAt, 2000);
  assert.equal(continueReading(log).id, 'a');
  assert.equal(progressLabel(log.a), '40% read · about 2 min left');
  log = recordReading(log, { id: 'a', completed: true, progress: 1 }, 3000);
  assert.equal(continueReading(log), null);
  assert.equal(progressLabel(log.a), 'Finished');
  for (let i = 0; i < 30; i++) log = recordReading(log, { id: `x${i}`, title: `X${i}`, progress: 0.5 }, 4000 + i);
  assert.equal(Object.keys(log).length, READING_KEEP);
  assert.equal(continueReading(log).id, 'x29');
  assert.deepEqual(recentlyRead(log).map((e) => e.id), ['x28', 'x27', 'x26']);
  assert.notEqual(readingKey('u1'), readingKey('u2'));                       // per learner
});

test('word contexts: the same sentence once, newest first, three at most, per learner', () => {
  let log = addContext(null, 'w1', { sentence: 'A bright  student.', source: 'reading', title: 'T', articleId: 'a' }, 1);
  log = addContext(log, 'w1', { sentence: 'a bright student.', source: 'reading' }, 2);
  assert.equal(log.w1.length, 1);
  assert.equal(log.w1[0].sentence, 'a bright student.');
  for (let i = 0; i < 5; i++) log = addContext(log, 'w1', { sentence: `Sentence ${i}.`, source: 'text' }, 10 + i);
  assert.equal(log.w1.length, CONTEXTS_PER_WORD);
  assert.equal(log.w1[0].sentence, 'Sentence 4.');
  assert.deepEqual(addContext(log, '', { sentence: 'x', source: 'text' }), log);
  assert.deepEqual(addContext(log, 'w2', { sentence: '  ', source: 'text' }), log);
  assert.notEqual(contextsKey('u1'), contextsKey('u2'));
});

test('article list: topics with articles only, filters and accent-insensitive search', () => {
  const list = [
    { id: '1', title: 'A café morning', level: 'A1', topic: 'everyday', excerpt: 'Coffee and bread.' },
    { id: '2', title: 'Sleep science', level: 'A2', topic: 'science', excerpt: 'Why we sleep.' },
    { id: '3', title: 'Routines', level: 'B1', topic: 'everyday', excerpt: 'Good habits.' },
  ];
  assert.deepEqual(topicsWithArticles(list), [{ slug: 'everyday', count: 2 }, { slug: 'science', count: 1 }]);
  assert.deepEqual(filterArticles(list, { search: 'cafe' }).map((a) => a.id), ['1']);
  assert.deepEqual(filterArticles(list, { search: 'HABITS' }).map((a) => a.id), ['3']);
  assert.deepEqual(filterArticles(list, { topic: 'everyday', level: 'B1' }).map((a) => a.id), ['3']);
  assert.deepEqual(filterArticles(list, {}).length, 3);
  assert.deepEqual(filterArticles(list, { search: 'nothing here' }), []);
});

// --------------------------------------------------------------------------- Learn from Text
const R = {
  new: [{ headword: 'zest', in_bank: false, id: null }, ...Array.from({ length: 20 }, (_, i) => ({ headword: `w${i}`, in_bank: true, id: `id${i}` }))],
  learning: [], known: [], counts: { new: 21, learning: 0, known: 0 },
};

test('Learn from Text: at most 15 words, dictionary words first, the limit is enforced and explained', () => {
  const sel = preselect(R);
  assert.equal(sel.size, SESSION_MAX);
  assert.ok(!sel.has('zest'));                                                // dictionary words first
  const r = toggleWord(sel, 'w19');
  assert.equal(r.refused, true);
  assert.equal(r.next.size, SESSION_MAX);
  const off = toggleWord(sel, 'w0');
  assert.equal(off.refused, false);
  assert.ok(!off.next.has('w0'));
  assert.equal(toggleWord(off.next, 'zest').next.has('zest'), true);
  // the session uses ids for dictionary words, in text order, never more than 15
  const href = sessionHref(new Set(['w1', 'zest', 'w0']), R.new);
  assert.equal(href, `/session?source=list&ref=${encodeURIComponent('zest,id0,id1')}`);
  assert.equal(sessionHref(new Set(), R.new), null);
  assert.equal(itemLabel({ headword: 'borrow', form: 'borrowed' }), 'borrow (borrowed)');
});

test('Learn from Text: input limits and failures keep the text and say what to do', () => {
  assert.match(textProblem('short'), /more text/);
  assert.equal(textProblem('This is long enough to send.'), null);
  assert.match(textProblem('x'.repeat(MAX_CHARS + 1)), /too long/);
  assert.match(extractErrorMessage({ network: true }), /text is still here/);
  assert.match(extractErrorMessage({ code: 'timeout' }), /too long/);
  assert.match(extractErrorMessage({ status: 413 }, true), /under 8 MB/);
  assert.match(extractErrorMessage({ status: 422 }, true), /Scanned pages/);
  assert.match(extractErrorMessage({ status: 500 }), /try again/);
});

// --------------------------------------------------------------------------- screens
test('reader: error and not-found states, sentence context, saved state, position and completion', () => {
  const r = src('app/read/[id].tsx');
  for (const id of ['reader-error', 'reader-retry-load', 'reader-progress', 'reader-complete', 'reader-resumed', 'reader-open-word',
    'reader-lookup-context', 'reader-lookup-synonyms', 'reader-body']) assert.match(r, new RegExp(`testID[=:]? ?[{"']*[^"'\\n]*["']${id}["']`), id);
  assert.match(r, /api<Lookup>\(lookupPath\(word, sentence\)/);                       // the sentence goes with the lookup
  assert.match(r, /if \(!lookup \|\| saving \|\| lookup\.saved\) return;/);           // no double or repeated save
  // saved state changes only after the server confirmed the save
  const save = r.slice(r.indexOf('const save = async'), r.indexOf('const header ='));
  assert.ok(save.indexOf("await api(`/words/${wid}/save`") < save.indexOf('saved: true'));
  assert.ok(save.indexOf("await api(`/words/${wid}/save`") < save.indexOf("toast.show('Saved to your words'"));
  assert.match(save, /addContext\(log, wid, \{ sentence: selected\.sentence, source: 'reading'/);
  assert.match(r, /label=\{lookup\.saved \? 'Saved' : 'Save word'\}/);
  // the reader keeps its own position; opening never overwrites it
  assert.match(r, /<ScrollView ref=\{scrollRef\} resetOnFocus=\{false\}/);
  assert.match(r, /persist\(\{\}, true\);/);
  assert.match(r, /'articles', 'articles-recommended', 'progress-overview'/);
  // the header text and body the emulator driver uses
  assert.match(r, />Tap a word</);
});

test('only the reader opts out of the global scroll reset', () => {
  const files = ['app/read/index.tsx', 'app/import.tsx', 'app/visual-capture.tsx', 'app/word/[id].tsx', 'app/(tabs)/saved.tsx'];
  for (const f of files) assert.ok(!/resetOnFocus=\{false\}/.test(src(f)), f);
});

test('article list: continue reading, recent, topics, search, error and empty states', () => {
  const s = src('app/read/index.tsx');
  for (const id of ['read-continue', 'read-recent', 'read-topics', 'read-search', 'read-error', 'read-retry', 'read-empty', 'read-clear'])
    assert.match(s, new RegExp(`testID[=:] ?["']${id}["']`), id);
  assert.match(s, /'A1', 'A2', 'B1', 'B2', 'C1', 'C2'/);
  assert.match(s, /published\.has\(cont\.id\)/);                                       // never offer a removed article
  assert.match(s, /saved on this device/);
});

test('Learn from Text screen: limit, context, names, outside-dictionary note, retry and guards', () => {
  const s = src('app/import.tsx');
  for (const id of ['import-count', 'import-error', 'import-retry', 'import-context', 'import-outside-note', 'import-names', 'import-truncated'])
    assert.match(s, new RegExp(`testID(="|: ')${id}`), id);
  assert.match(s, /if \(busy\.current\) return;/);                                     // one extraction at a time
  assert.match(s, /signal: ctl\.signal/);                                              // the PDF upload has a timeout
  assert.match(s, /const reset = \(\) => \{ setResult\(null\);[^}]*\};   \/\/ the text stays/);
  assert.ok(!/slice\(0, 15\)/.test(s), 'the cap lives in learnFromText.ts');
});

test('Capture Words: review queue explained; existing words can be learned now', () => {
  const s = src('app/visual-capture.tsx');
  assert.match(s, /testID="visual-review-note"/);
  assert.match(s, /testID="visual-learn-existing"/);
  assert.match(s, /c\.already_exists && c\.existing_id/);
  assert.match(s, /sent to the editors\. They appear in Vocabist after review\./);
});

test('word page shows where the learner met the word (this device only)', () => {
  const s = src('app/word/[id].tsx');
  assert.match(s, /testID="section-met-in"/);
  assert.match(s, /storage\.getJSON<ContextLog>\(contextsKey\(user\?\.user_id\)\)/);
});

test('reading, lookups, saving and extraction never write progress (daily goal unchanged)', () => {
  for (const f of ['app/read/[id].tsx', 'app/read/index.tsx', 'app/import.tsx', 'app/visual-capture.tsx']) {
    const s = src(f);
    assert.ok(!/\/practice\/answer|\/answer'|answer_submitted|\/practice\/complete/.test(s), f);
  }
  const py = readFileSync(new URL('../../backend/server.py', import.meta.url), 'utf8');
  for (const route of ['@api.get("/lookup")', '@api.post("/extract")', '@api.post("/articles/{article_id}/check")',
    '@api.post("/visual-capture/import")']) {
    const i = py.indexOf(route);
    const body = py.slice(i, py.indexOf('\n@api.', i + 10));
    assert.ok(i > 0 && !/upsert_word_progress|answer_submitted/.test(body), route);
  }
});
