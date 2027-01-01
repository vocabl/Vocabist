// Behaviour of the shared playback control (src/utils/playback.ts) with simulated players:
// rapid repeated taps, leaving a screen during loading, player errors, and loading that
// always ends. Plain Node, no device, no network.
import test from 'node:test';
import assert from 'node:assert/strict';
import { PLAY_DEADLINE_MS, createPlaybackGuard, runFallback, withDeadline } from '../src/utils/playback.ts';
import { notCountedLine } from '../src/utils/practiceSession.ts';

const tick = (ms = 0) => new Promise((r) => setTimeout(r, ms));

/** A fake device: records what started playing and every stop. */
function device() {
  const log = [];
  const guard = createPlaybackGuard(() => log.push('stop'));
  return { log, guard };
}

/** A request like playWordPronunciation: slow metadata lookup, then the source chain. */
async function request(d, name, { metaMs = 20, steps }) {
  const token = d.guard.begin();
  const current = () => d.guard.isCurrent(token);
  await tick(metaMs);                                   // metadata lookup in flight
  if (!current()) return { token, source: 'none' };
  const source = await runFallback(steps.map(([src, behaviour]) => ({
    source: src,
    run: async () => {
      await tick(5);
      if (behaviour === 'throw') throw new Error('player error');
      if (behaviour === 'fail') return false;
      d.log.push(`play:${name}:${src}`);
      return true;
    },
  })), current);
  return { token, source };
}

test('rapid repeated taps: only the last request plays, earlier ones never start', async () => {
  const d = device();
  const reqs = [request(d, 'a', { steps: [['dictionary', 'ok']] }),
    request(d, 'b', { steps: [['dictionary', 'ok']] }),
    request(d, 'c', { steps: [['dictionary', 'ok']] })];
  const out = await Promise.all(reqs);
  assert.deepEqual(out.map((r) => r.source), ['none', 'none', 'dictionary']);
  assert.deepEqual(d.log.filter((x) => x.startsWith('play')), ['play:c:dictionary']);
  assert.equal(d.log.filter((x) => x === 'stop').length, 3);    // each tap stops the previous one first
});

test('leaving the screen during loading: the pending request never starts playing', async () => {
  const d = device();
  const pending = request(d, 'word', { metaMs: 30, steps: [['dictionary', 'ok']] });
  const token = d.guard.current();
  await tick(5);
  assert.equal(d.guard.cancel(token), true);             // unmount cleanup (cancelPlayback)
  const r = await pending;
  assert.equal(r.source, 'none');
  assert.deepEqual(d.log, ['stop', 'stop']);             // begin + cancel; nothing played
});

test('a control going away does not stop a newer request from another control', async () => {
  const d = device();
  const old = d.guard.begin();
  const next = request(d, 'next-question', { steps: [['generated', 'ok']] });
  assert.equal(d.guard.cancel(old), false);              // stale token: no stop, nothing cancelled
  assert.equal((await next).source, 'generated');
});

test('listening-question transition: question 1 audio cancelled, question 2 plays', async () => {
  const d = device();
  const q1 = request(d, 'q1', { metaMs: 40, steps: [['generated', 'ok']] });
  const t1 = d.guard.current();
  await tick(5);
  d.guard.cancel(t1);                                    // answered / skipped: ListenPrompt unmounts
  const q2 = request(d, 'q2', { steps: [['generated', 'ok']] });
  assert.deepEqual([(await q1).source, (await q2).source], ['none', 'generated']);
  assert.deepEqual(d.log.filter((x) => x.startsWith('play')), ['play:q2:generated']);
});

test('player errors fall back to the next source; all failing gives "none"', async () => {
  const d = device();
  const r = await request(d, 'w', { steps: [['dictionary', 'throw'], ['generated', 'fail'], ['device', 'ok']] });
  assert.equal(r.source, 'device');
  const none = await request(d, 'w2', { steps: [['dictionary', 'throw'], ['device', 'fail']] });
  assert.equal(none.source, 'none');
});

test('example sentence and word playback share one guard: no overlap', async () => {
  const d = device();
  const sentence = request(d, 'sentence', { metaMs: 30, steps: [['generated', 'ok']] });
  const word = request(d, 'word', { metaMs: 5, steps: [['dictionary', 'ok']] });
  assert.deepEqual([(await sentence).source, (await word).source], ['none', 'dictionary']);
  assert.deepEqual(d.log.filter((x) => x.startsWith('play')), ['play:word:dictionary']);
});

test('an external counter (audio.ts playSeq) is the one the guard advances', () => {
  let seq = 0;
  const g = createPlaybackGuard(() => {}, { get: () => seq, set: (n) => { seq = n; } });
  const t = g.begin();
  assert.equal(seq, 1);
  assert.equal(g.cancel(t), true);
  assert.equal(seq, 2);
  assert.equal(g.isCurrent(t), false);
});

test('loading always ends: a request that never settles resolves to the fallback', async () => {
  const never = new Promise(() => {});
  const t0 = Date.now();
  assert.equal(await withDeadline(never, 30, 'none'), 'none');
  assert.ok(Date.now() - t0 < 1000);
  assert.equal(await withDeadline(Promise.reject(new Error('x')), 1000, 'none'), 'none');
  assert.equal(await withDeadline(Promise.resolve('device'), 1000, 'none'), 'device');
  assert.ok(PLAY_DEADLINE_MS >= 7000 + 25000 + 4500);   // longer than every step's own timeout
});

test('session summary says when questions were skipped and not counted', () => {
  assert.equal(notCountedLine(0), null);
  assert.equal(notCountedLine(1), '1 question was skipped and is not counted in these results.');
  assert.equal(notCountedLine(2), '2 questions were skipped and are not counted in these results.');
  assert.equal(notCountedLine(Number.NaN), null);
});
