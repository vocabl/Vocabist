// Listening exercises, Listen and Repeat drills and word collections (Track B). Plain Node.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  allAnswered, audioSourceNote, drillSpeakHref, facets, listeningMeta, partLabels, repeatLine, scoreLine, soundLabel,
} from '../src/utils/contentV2.ts';
import { emptyCopy, listPath } from '../src/utils/library.ts';
import { collectionChips, expressionsPath } from '../src/utils/expressions.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('list paths use the server filter names: genre for listening, focus for drills', () => {
  assert.equal(listPath('/listening', { category: 'interview', level: 'B1' }, 0, 20, 'genre'),
    '/listening?limit=20&offset=0&genre=interview&level=B1');
  assert.equal(listPath('/drills', { category: 'linking' }, 20, 20, 'focus'), '/drills?limit=20&offset=20&focus=linking');
  assert.equal(listPath('/scenarios', { category: 'hotels' }, 0, 20), '/scenarios?limit=20&offset=0&category=hotels');
  assert.equal(emptyCopy('listening', { available: true, total: 0 }, {}).title, 'No listening exercises published yet');
  assert.match(emptyCopy('drills', { available: false }, {}).title, /not available yet/);
  assert.deepEqual(facets([{ slug: 'a', name: 'A' }, { slug: '', name: 'x' }, null]), [{ slug: 'a', name: 'A' }]);
});

test('listening meta, answers and score lines', () => {
  assert.equal(listeningMeta({ estimated_duration_s: 95, speakers: 2, questions: 4 }), 'About 2 min · 2 speakers · 4 questions');
  assert.equal(listeningMeta({ estimated_duration_s: 32, speakers: [{}], questions: [{}] }), 'About 30 s · 1 speaker · 1 question');
  assert.equal(listeningMeta({ estimated_duration_s: null, speakers: 0, questions: 0 }), '');
  assert.equal(allAnswered([0, 2, 1], 3), true);
  assert.equal(allAnswered([0, null, 1], 3), false);
  assert.equal(allAnswered([0, 1], 3), false);
  assert.equal(allAnswered([], 0), false);
  assert.equal(scoreLine({ correct: 3, total: 3 }), 'All 3 correct');
  assert.equal(scoreLine({ correct: 1, total: 4 }), '1 of 4 correct');
});

test('audio is described honestly: generated US voice or the phone voice, never a recording or another accent', () => {
  assert.match(audioSourceNote({ available: true, source: 'generated_on_demand' }), /generated speech \(a US English voice\)/);
  assert.match(audioSourceNote({ available: false, source: 'device_speech' }), /phone reads the text aloud/);
  assert.doesNotMatch(audioSourceNote({ available: true }) + audioSourceNote(undefined), /British|UK|Indian|recorded by/i);
});

test('IPA is labelled as an unchecked guide unless verified; drill parts match the server order', () => {
  assert.equal(soundLabel(undefined), null);
  assert.equal(soundLabel({ ipa: '/θ/', verified: false }), '/θ/ (guide, not checked by a phonetician)');
  assert.equal(soundLabel({ ipa: '/θ/', verified: true }), '/θ/');
  assert.deepEqual(partLabels({ text: 'ship', pair: ['ship', 'sheep'], examples: ['The ship left.'] }),
    ['Say this', 'Compare', 'Compare', 'Example']);
  assert.deepEqual(partLabels({ text: 'Hello', examples: [] }), ['Say this']);
  assert.deepEqual(partLabels({ text: 'Hi', pair: ['', 'b'], examples: ['  '] }), ['Say this', 'Compare']);
  assert.equal(repeatLine(0), 'Not repeated yet');
  assert.equal(repeatLine(1), 'Repeated once');
  assert.equal(repeatLine(4), 'Repeated 4 times');
});

test('a drill part opens the speaking screen by id and index; the text is display only', () => {
  const href = drillSpeakHref('drill-th-01', 2, 'Think about it.');
  assert.equal(href, '/speaking?kind=drill&drill=drill-th-01&part=2&text=Think+about+it.');
  assert.ok(drillSpeakHref('d', 0, 'x'.repeat(400)).length < 360);
  const speak = src('app/speaking/index.tsx');
  assert.match(speak, /kind: 'drill'|kind === 'drill'/);
  assert.match(speak, /drill_id: drillId, part: drillPart/);
  // recording still goes out only from Send, and only when assessment is available
  assert.match(speak, /if \(busy\.current \|\| !uri \|\| !assessable \|\| sentRef\.current\) return;/);
});

test('listening screen hides the transcript until revealed or checked, and plays by turn index', () => {
  const s = src('app/listening/[id].tsx');
  assert.match(s, /useState\(false\)[\s\S]*showTranscript/);
  assert.match(s, /!showTranscript \? \(/);
  assert.match(s, /\/listening\/\$\{id\}\/audio\?turn=\$\{i\}/);
  assert.match(s, /\/listening\/\$\{id\}\/check/);
  // the correct option and explanation come only from the check result
  assert.match(s, /const right = r && r\.answer === oi;/);
  assert.doesNotMatch(s, /qq\.answer|qq\.explanation/);
  // no XP or progress claims on this screen
  assert.doesNotMatch(s, /\+\s*\d+\s*XP|xp_awarded/);
});

test('drill screen: listen per part, repeat counter, practised event, no recording on this screen', () => {
  const s = src('app/drills/[id].tsx');
  assert.match(s, /\/drills\/\$\{id\}\/audio\?part=\$\{part\}/);
  assert.match(s, /\/drills\/\$\{id\}\/practised/);
  assert.match(s, /soundLabel\(d\.sound\)/);
  assert.doesNotMatch(s, /useAudioRecorder|requestRecordingPermissionsAsync/);
});

test('generated content audio falls back to device speech and stops asking after 503 or 429', () => {
  const a = src('src/utils/audio.ts');
  assert.match(a, /export async function playContentText/);
  assert.match(a, /status === 503 \|\| status === 429\) contentAudioCooldownUntil = Date\.now\(\) \+ CONTENT_AUDIO_COOLDOWN_MS/);
  assert.match(a, /speakOnDevice\(text, await getPreferredAccent\(\), slow, untilDone, maxMs\)/);
  // long listening turns come as several clips, played in order; Stop ends the sequence
  assert.match(a, /\$\{audioPath\}\$\{sep\}chunk=\$\{j\}/);
  assert.match(a, /waitForFileEnd\(60_000, stopped\)/);
  assert.match(a, /stopCount \+= 1;/);
});

test('practice tab links to listening exercises and drills in Skills; expressions filter by collection', () => {
  const p = src('app/(tabs)/practice.tsx');
  const skills = p.slice(p.indexOf('testID="practice-group-skills"'), p.indexOf('testID="practice-group-structured"'));
  assert.match(skills, /testID="mode-listening"[\s\S]*go\('\/listening'\)/);
  assert.match(skills, /testID="mode-drills"[\s\S]*go\('\/drills'\)/);
  assert.equal(expressionsPath('', ''), '/expressions');
  assert.equal(expressionsPath('idiom', 'idioms_expressions'), '/expressions?type=idiom&collection=idioms_expressions');
  assert.deepEqual(collectionChips([{ slug: 'phrasal_verbs', name: 'Phrasal verbs', count: 0 },
    { slug: 'idioms_expressions', name: 'Idioms and expressions', count: 3 }]).map((c) => c.slug), ['idioms_expressions']);
  assert.deepEqual(collectionChips(undefined), []);
});

test('admin: bulk needs a typed count, a reason to reject and a review to publish; only REVIEW rows are selectable', async () => {
  const { bulkReady, bulkSummary, facetChips, metaLines, selectable } = await import('../src/utils/adminContentV2.ts');
  const { contentV2Query } = await import('../src/utils/adminContentV2.ts');
  assert.equal(bulkReady(3, '3', 'reject', 'wrong answer key', false), true);
  assert.equal(bulkReady(3, '2', 'reject', 'wrong answer key', false), false);
  assert.equal(bulkReady(3, '3.0', 'reject', 'wrong answer key', false), false);
  assert.equal(bulkReady(3, '3', 'reject', 'no', false), false);
  assert.equal(bulkReady(3, '3', 'publish', '', false), false);
  assert.equal(bulkReady(3, '3', 'publish', '', true), true);
  assert.equal(bulkReady(0, '0', 'publish', '', true), false);
  assert.equal(selectable('REVIEW'), true);
  for (const s of ['NOT_IMPORTED', 'PUBLISHED', 'ARCHIVED', 'DRAFT']) assert.equal(selectable(s), false);
  assert.equal(bulkSummary({ changed: ['a'], skipped: [{}], blocked: [], conflict: [], not_found: ['z'] }),
    '1 changed, 1 skipped (not awaiting review), 1 not found');
  assert.deepEqual(metaLines({ model: 'm', run_id: '42', content_hash: 'x' }), ['Model: m', 'Run: 42']);
  assert.deepEqual(facetChips({ linking: 3, word_stress: 0, null: 2 }, { linking: 'Linking' }), [{ slug: 'linking', name: 'Linking', count: 3 }]);
  {
    assert.equal(contentV2Query('drills', { status: 'REVIEW', group: 'linking' }), '/admin/content/drills?offset=0&limit=20&status=REVIEW&group=linking');
    assert.equal(contentV2Query('listening', { collection: 'phrasal_verbs' }), '/admin/content/listening?offset=0&limit=20');
  }
});

test('admin content screen: publish needs the review tick, reject needs a reason, no import or audio job', () => {
  const s = src('app/admin/content.tsx');
  assert.match(s, /disabled=\{busy \|\| !reviewed\[x\.id\]\}/);
  assert.match(s, /\(reason\[x\.id\] \?\? ''\)\.trim\(\)\.length < 3/);
  assert.doesNotMatch(s, /import-curated|bulk-generate|\/audio\b/);
  assert.match(src('app/admin/index.tsx'), /href: '\/admin\/content'/);
});
