// Answer leakage: the app's safety net withdraws a stored item that shows its own answer
// (sessions started before the server rule); otherwise the question is shown unchanged.
// The server rule itself is tested in backend/tests/test_answer_leak.py.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { answerLeak, mentions } from '../src/utils/answerLeak.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');
const SOCIAL = 'Social describes people meeting, living, or working together.';

test('the exact questions from the screenshot are withdrawn', () => {
  assert.equal(answerLeak({ mode: 'word_recognition', headword: 'social', prompt: `Which word means: ${SOCIAL}`,
    options: ['equal', 'exclusive', 'federal', 'social'] }), 'target_in_stem');
  assert.equal(answerLeak({ mode: 'multiple_choice', headword: 'social', prompt: 'What does “social” mean?',
    options: ['limited to one group', SOCIAL, 'relating to the central government', 'the same in size'] }), 'only_one_option_names_target');
});

test('fixed questions are shown', () => {
  assert.equal(answerLeak({ mode: 'word_recognition', headword: 'social',
    prompt: 'Which word means: used to describe people meeting, living, or working together.', options: ['equal', 'social'] }), null);
  assert.equal(answerLeak({ mode: 'multiple_choice', headword: 'social', prompt: 'What does “social” mean?',
    options: ['used to describe people meeting', 'limited to one group'] }), null);
  assert.equal(answerLeak({ mode: 'spelling', headword: 'social', prompt: 'Spell the word that means: relating to people', hint: 's•••••' }), null);
  assert.equal(answerLeak(null), null);
});

test('forms, case, punctuation and phrases are matched; unrelated words are not', () => {
  assert.ok(mentions('SOCIALLY active', 'social'));
  assert.ok(mentions('she studies', 'study'));
  assert.ok(mentions('a well-social-minded group', 'social'));
  assert.ok(mentions('She looks after him', 'look after'));
  assert.ok(!mentions('an article', 'art'));
  assert.ok(!mentions('a canal', 'can'));
  assert.ok(!mentions('the society', 'social'));
  assert.ok(!mentions('look at it', 'look after'));
});

test('the session withdraws a leaked item without recording an answer', () => {
  const s = src('app/session.tsx');
  assert.match(s, /const leaked = phase === 'question' && scored && !q\.result \? answerLeak\(q\) : null;/);
  assert.match(s, /testID="question-withdrawn"/);
  assert.match(s, /leaked \? \(\s*<Button label=\{index \+ 1 >= questions\.length \? 'Finish' : 'Next question'\} onPress=\{advance\} testID="withdrawn-continue" \/>/);
  // after answering, the feedback still shows the right answer and the meaning
  const f = src('src/components/practice/AnswerFeedback.tsx');
  assert.match(f, /The answer is/);
  assert.match(f, /q\.explanation/);
});
