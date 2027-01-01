import { createAudioPlayer, setAudioModeAsync, type AudioPlayer, type AudioStatus } from 'expo-audio';
import { Directory, File, Paths } from 'expo-file-system';
import * as Speech from 'expo-speech';
import { api, mediaUrl } from '@/src/api/client';
import { storage } from '@/src/utils/storage';
import { pickRecording, recordingAccent } from '@/src/utils/pronunciation';
import { playbackRates } from '@/src/utils/speaking';
import { cacheFileName, mapLimit, type PrepState } from '@/src/utils/audioPrep';
import { createPlaybackGuard, runFallback, type PlaySource, type PlayStep } from '@/src/utils/playback';

let player: AudioPlayer | null = null;
let configured = false;
/** How long to wait for a file to actually start playing before trying the next source. */
const START_TIMEOUT_MS = 4500;
const SPEECH_START_TIMEOUT_MS = 4000;
const AUDIO_META_TIMEOUT_MS = 7000;
const NEGATIVE_META_TTL_MS = 30_000;
/** Longest a single word may take in "Listen to all words" before moving on. */
const PLAY_END_MAX_MS = 6000;
const PLAY_ALL_GAP_MS = 700;
/** Monotonic sequence guard so rapid/repeated taps never overlap playback (logic: utils/playback.ts). */
let playSeq = 0;
const guard = createPlaybackGuard(() => stopAudio(), { get: () => playSeq, set: (n) => { playSeq = n; } });

/** The token of the latest playback request (read right after starting one). */
export function currentPlaySeq(): number {
  return guard.current();
}

/**
 * A screen or control that started playback `seq` is going away: if that request is still the
 * latest, supersede it (a pending lookup or download then never starts playing on the next
 * screen) and stop whatever is playing. A newer request from another control is left alone.
 */
export function cancelPlayback(seq: number | null | undefined): void {
  guard.cancel(seq);
}

export type AudioPlaybackMetric = {
  wordId: string;
  source: PlaySource;
  cachedMeta: boolean;
  cachedFile: boolean;
  totalMs: number;
};
let lastAudioMetric: AudioPlaybackMetric | null = null;
export function getLastAudioMetric(): AudioPlaybackMetric | null {
  return lastAudioMetric;
}

async function ensureMode() {
  if (configured) return;
  try {
    await setAudioModeAsync({ playsInSilentMode: true });
  } catch {
    /* ignore */
  }
  configured = true;
}

/**
 * Play a URL and resolve only once playback has really started. Rejects on a
 * player error (dead link, unsupported file) or if nothing starts in time, so the
 * caller can fall back to the next source instead of reporting success.
 */
export async function playAudioUrl(url: string, rate = 1): Promise<void> {
  await ensureMode();
  Speech.stop();
  if (!player) player = createAudioPlayer();
  const p = player;
  await new Promise<void>((resolve, reject) => {
    let settled = false;
    const finish = (err?: Error) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      sub.remove();
      if (err) {
        try { p.pause(); } catch { /* ignore */ }
        reject(err);
      } else resolve();
    };
    const sub = p.addListener('playbackStatusUpdate', (s: AudioStatus) => {
      if (s.error) finish(new Error(s.error));
      else if (s.playing || s.currentTime > 0 || s.didJustFinish) {
        // some players drop a rate set before the file loaded: apply it again once it plays
        if (s.playing && typeof s.playbackRate === 'number' && Math.abs(s.playbackRate - rate) > 0.01) setRate(p, rate);
        finish();
      }
    });
    const timer = setTimeout(() => finish(new Error('Audio did not start')), START_TIMEOUT_MS);
    try {
      p.replace({ uri: url });
      p.seekTo(0).catch(() => {});
      setRate(p, rate);              // the player is shared: always set it, so a slow play never carries over
      p.play();
    } catch (e) {
      finish(e instanceof Error ? e : new Error('Audio failed'));
    }
  });
}

/** Slower playback keeps the voice's pitch ('high' quality pitch correction). */
function setRate(p: AudioPlayer, rate: number) {
  try {
    p.setPlaybackRate(rate, 'high');
  } catch {
    /* rate not supported here: plays at normal speed */
  }
}

// Bumped by stopAudio: multi-clip playback (playContentText) stops at the next step.
let stopCount = 0;

export function stopAudio(): void {
  stopCount += 1;
  try {
    player?.pause();
  } catch {
    /* ignore */
  }
  Speech.stop();
}

/**
 * On-device speech (iOS AVSpeechSynthesizer / Android TextToSpeech). Resolves
 * true only when the engine reports that speaking started.
 */
export async function speakOnDevice(text: string, accent: 'us' | 'uk' = 'us', slow = false, untilDone = false,
  maxMs = PLAY_END_MAX_MS): Promise<boolean> {
  try {
    await ensureMode();
    try {
      player?.pause();
    } catch {
      /* ignore */
    }
    Speech.stop();
  } catch {
    return false;
  }
  return new Promise<boolean>((resolve) => {
    let settled = false;
    const done = (ok: boolean) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      if (!ok) Speech.stop();
      resolve(ok);
    };
    let timer = setTimeout(() => done(false), SPEECH_START_TIMEOUT_MS);
    try {
      Speech.speak(text, {
        language: accent === 'uk' ? 'en-GB' : 'en-US',
        rate: playbackRates(slow).device,
        // untilDone ("Listen to all words"): resolve when the word has been said, not when it starts
        onStart: () => {
          if (!untilDone) done(true);
          else { clearTimeout(timer); timer = setTimeout(() => done(true), maxMs); }
        },
        onDone: () => done(true),
        onStopped: () => done(true),
        onError: () => done(false),
      });
    } catch {
      done(false);
    }
  });
}

export type WordAudio = {
  /** Recordings the dictionary source labels as US / UK. */
  us_url?: string | null;
  uk_url?: string | null;
  /** A recording whose accent is not known: never labelled US or UK. */
  url?: string | null;
  /** Generated speech (en-US voice). */
  tts_url?: string | null;
  available?: boolean;
};

export type { PlaySource } from '@/src/utils/playback';
export type Accent = 'us' | 'uk';

// Preferred pronunciation accent, kept on this device (used when a button does not choose one).
const ACCENT_KEY = 'vocabist.accent';
let accentPref: Accent | null = null;

export async function getPreferredAccent(): Promise<Accent> {
  if (accentPref) return accentPref;
  const v = await storage.getItem(ACCENT_KEY).catch(() => null);
  accentPref = v === 'uk' ? 'uk' : 'us';
  return accentPref;
}

export async function setPreferredAccent(a: Accent): Promise<void> {
  accentPref = a;
  await storage.setItem(ACCENT_KEY, a).catch(() => {});
}

// ---------------------------------------------------------------- audio preparation
// Metadata (which recordings / generated audio a word has) is fetched once per word per app
// run; concurrent requests share one fetch; a failed lookup is negatively cached briefly (30s)
// so rapid repeated taps don't hammer the server while still allowing retry shortly after.
const audioMeta = new Map<string, WordAudio>();
const audioMetaNeg = new Map<string, number>();
const audioInflight = new Map<string, Promise<WordAudio | null>>();

export function cachedWordAudio(wordId: string): WordAudio | null {
  return audioMeta.get(wordId) ?? null;
}

export async function getWordAudio(wordId: string, force = false): Promise<WordAudio | null> {
  if (!force) {
    if (audioMeta.has(wordId)) return audioMeta.get(wordId) ?? null;
    const negAt = audioMetaNeg.get(wordId);
    if (negAt && Date.now() - negAt < NEGATIVE_META_TTL_MS) return null;
    const running = audioInflight.get(wordId);
    if (running) return running;
  }
  const p = api<WordAudio>(`/words/${wordId}/audio`, { timeoutMs: AUDIO_META_TIMEOUT_MS })
    .then(
      (a) => {
        audioMetaNeg.delete(wordId);
        audioMeta.set(wordId, a);
        return a;
      },
      () => {
        audioMetaNeg.set(wordId, Date.now());
        return null;
      },
    )
    .catch(() => null)
    .finally(() => {
      if (audioInflight.get(wordId) === p) audioInflight.delete(wordId);
    });
  audioInflight.set(wordId, p);
  return p;
}

/** Quietly warm metadata and (when generated audio is present) local disk cache on Word Detail open. */
export async function prefetchWordAudio(wordId: string): Promise<WordAudio | null> {
  const a = await getWordAudio(wordId, false);
  if (a?.tts_url) {
    const accent = await getPreferredAccent();
    if (!pickRecording(a, accent)) void prepareWords([wordId]);
  }
  return a;
}

// Files on this phone (the app's cache folder, which Android may clear). Only Vocabist's own
// generated audio is saved: the licence of each dictionary recording is not recorded in our
// data, so dictionary recordings are streamed when played and never written to disk.
let audioDir: Directory | null = null;
function cacheDir(): Directory | null {
  try {
    if (!audioDir) {
      audioDir = new Directory(Paths.cache, 'vocabist-audio');
      if (!audioDir.exists) audioDir.create({ intermediates: true, idempotent: true });
    }
    return audioDir;
  } catch {
    return null;
  }
}

/** Local copy of generated audio when already downloaded, else null. */
export function localGeneratedAudio(url: string): string | null {
  const dir = cacheDir();
  if (!dir) return null;
  try {
    const f = new File(dir, cacheFileName(url));
    return f.exists ? f.uri : null;
  } catch {
    return null;
  }
}

const downloads = new Map<string, Promise<string | null>>();
/** Download generated audio once (shared by concurrent callers); null when offline or failed. */
export function saveGeneratedAudio(url: string): Promise<string | null> {
  const have = localGeneratedAudio(url);
  if (have) return Promise.resolve(have);
  const running = downloads.get(url);
  if (running) return running;
  const dir = cacheDir();
  if (!dir) return Promise.resolve(null);
  const p = File.downloadFileAsync(mediaUrl(url), new File(dir, cacheFileName(url)), { idempotent: true })
    .then((f) => f.uri)
    .catch(() => null)
    .finally(() => { downloads.delete(url); });
  downloads.set(url, p);
  return p;
}

/** Warm up a session's words: one metadata request per word (3 at a time), and generated audio
 *  saved locally. `onWord` reports each word as it becomes ready or fails. A word that fails can
 *  still be played later (device voice), and prepareWords can be called again to retry. */
export async function prepareWords(wordIds: string[], onWord?: (id: string, state: PrepState) => void): Promise<Record<string, PrepState>> {
  const out: Record<string, PrepState> = {};
  await mapLimit(wordIds, 3, async (id) => {
    onWord?.(id, 'loading');
    const a = await getWordAudio(id, false);
    if (!a) { out[id] = 'failed'; onWord?.(id, 'failed'); return; }
    if (!pickRecording(a, await getPreferredAccent()) && a.tts_url) await saveGeneratedAudio(a.tts_url);
    out[id] = 'ready';
    onWord?.(id, 'ready');
  });
  return out;
}

/** Resolves when the shared player finishes (or after maxMs, or when it stops playing). */
function waitForFileEnd(maxMs = PLAY_END_MAX_MS, stopped?: () => boolean): Promise<void> {
  const p = player;
  if (!p) return Promise.resolve();
  return new Promise<void>((resolve) => {
    let settled = false;
    const finish = () => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      clearInterval(poll);
      sub.remove();
      resolve();
    };
    // Stop pauses the player without reaching the end: notice it instead of waiting out maxMs
    const poll = setInterval(() => { if (stopped?.()) finish(); }, 250);
    const sub = p.addListener('playbackStatusUpdate', (st: AudioStatus) => {
      if (st.didJustFinish || st.error || (!st.playing && st.currentTime > 0 && st.duration > 0 && st.currentTime >= st.duration - 0.05)) finish();
    });
    const timer = setTimeout(finish, maxMs);
  });
}

/**
 * Pronunciation, best source first: dictionary recording → generated (NVIDIA
 * Magpie) audio → on-device speech. Each step must really start playing before it
 * counts; the returned source is the one that actually played ('none' = nothing).
 */
export async function playWordPronunciation(
  wordId: string,
  headword: string,
  accent: 'us' | 'uk' | undefined,
  cached: WordAudio | null,
  slow = false,
  untilDone = false,
): Promise<{ source: PlaySource; audio: WordAudio | null; played?: Accent | null }> {
  const startedAt = Date.now();
  const token = guard.begin();                 // stops what is playing; older requests become stale
  const stopToken = stopCount;
  // stale once a newer request starts or stopAudio() runs (Stop, or the screen that asked closed)
  const current = () => guard.isCurrent(token) && stopCount === stopToken;
  const stopped = () => !current();
  accent = accent ?? (await getPreferredAccent());
  const rate = playbackRates(slow).file;
  const cachedMeta = Boolean(cached || audioMeta.has(wordId));
  // the shared cache: one request per word; a failed lookup is negatively cached briefly
  const a = cached ?? (await getWordAudio(wordId));
  if (!current()) return { source: 'none', audio: a };
  const recorded = pickRecording(a, accent);
  let cachedFile = false;
  const steps: PlayStep[] = [];
  if (recorded) {
    steps.push({ source: 'dictionary', run: async () => { await playAudioUrl(mediaUrl(recorded), rate); return true; } });
  }
  if (a?.tts_url) {
    steps.push({
      source: 'generated',
      run: async () => {
        if (!a.tts_url) return false;
        cachedFile = Boolean(localGeneratedAudio(a.tts_url));
        // the saved copy when there is one (no second download), else the server's file
        await playAudioUrl(localGeneratedAudio(a.tts_url) ?? mediaUrl(a.tts_url), rate);
        if (!cachedFile) saveGeneratedAudio(a.tts_url).catch(() => {});
        return true;
      },
    });
  }
  steps.push({ source: 'device', run: () => speakOnDevice(headword, accent, slow, untilDone) });
  const src = await runFallback(steps, current);
  if (src === 'none') {
    if (current()) lastAudioMetric = { wordId, source: 'none', cachedMeta, cachedFile: false, totalMs: Date.now() - startedAt };
    return { source: 'none', audio: a };
  }
  lastAudioMetric = { wordId, source: src, cachedMeta, cachedFile: src === 'device' || cachedFile, totalMs: Date.now() - startedAt };
  if (untilDone && src !== 'device') await waitForFileEnd(PLAY_END_MAX_MS, stopped);
  // which accent really played: the preferred one may be missing and the other used instead
  if (src === 'dictionary' && recorded) return { source: src, audio: a, played: recordingAccent(a, recorded) };
  return { source: src, audio: a };
}

export type PlayAllItem = { word_id: string; headword: string };
export type PlayAllResult = { word_id: string; source: PlaySource; played: Accent | null };

/** "Listen to all words": each word once, in order, each to the end, with a short pause. Stops
 *  early when shouldStop() turns true (the learner tapped Stop or left the screen). */
export async function playAllWords(items: PlayAllItem[], onWord: (i: number, r: PlayAllResult | null) => void,
  shouldStop: () => boolean): Promise<PlayAllResult[]> {
  const out: PlayAllResult[] = [];
  for (let i = 0; i < items.length; i += 1) {
    if (shouldStop()) break;
    onWord(i, null);
    const it = items[i];
    const r = await playWordPronunciation(it.word_id, it.headword, undefined, null, false, true);
    const res = { word_id: it.word_id, source: r.source, played: r.played ?? null };
    out.push(res);
    onWord(i, res);
    if (shouldStop()) break;
    await new Promise((ok) => setTimeout(ok, PLAY_ALL_GAP_MS));
  }
  return out;
}

// Temporary cooldown when generated content audio returns 429/503 (never latches off permanently).
const CONTENT_AUDIO_COOLDOWN_MS = 60_000;
let contentAudioCooldownUntil = 0;

// Example-sentence metadata cache + in-flight deduplication so repeated taps stay prompt.
const exampleAudioUrl = new Map<string, string>();
const exampleAudioNeg = new Map<string, number>();
const exampleAudioInflight = new Map<string, Promise<string | null>>();

function getExampleAudioUrl(wordId: string, index: number): Promise<string | null> {
  const key = `${wordId}:${index}`;
  const hit = exampleAudioUrl.get(key);
  if (hit) return Promise.resolve(hit);
  const negAt = exampleAudioNeg.get(key);
  if (negAt && Date.now() - negAt < NEGATIVE_META_TTL_MS) return Promise.resolve(null);
  const running = exampleAudioInflight.get(key);
  if (running) return running;
  const p = api<{ url: string }>(`/words/${wordId}/example-audio?index=${index}`, { timeoutMs: 25000 })
    .then(
      (res) => {
        if (res?.url) {
          exampleAudioNeg.delete(key);
          exampleAudioUrl.set(key, res.url);
          return res.url;
        }
        exampleAudioNeg.set(key, Date.now());
        return null;
      },
      () => {
        exampleAudioNeg.set(key, Date.now());
        return null;
      },
    )
    .finally(() => {
      if (exampleAudioInflight.get(key) === p) exampleAudioInflight.delete(key);
    });
  exampleAudioInflight.set(key, p);
  return p;
}

/**
 * A fixed piece of published listening or drill text. `audioPath` is the server's per-part audio
 * route (/listening/{id}/audio?turn=N, /drills/{id}/audio?part=N), which generates speech from the
 * stored text. Falls back to device speech when generated audio is off or fails.
 */
export async function playContentText(audioPath: string, text: string, generated: boolean, slow = false, untilDone = false): Promise<PlaySource> {
  const seq = ++playSeq;
  stopAudio();
  const token = stopCount;
  const stopped = () => seq !== playSeq || stopCount !== token;
  if (generated && Date.now() >= contentAudioCooldownUntil) {
    try {
      // a long listening turn comes as several clips (`chunks`); play them in order, each to the end
      const res = await api<{ url: string; chunks?: number }>(audioPath, { timeoutMs: 25000 });
      const chunks = Math.max(1, Math.min(20, res.chunks ?? 1));
      if (stopped()) return 'none';
      await playAudioUrl(mediaUrl(res.url), playbackRates(slow).file);
      const sep = audioPath.includes('?') ? '&' : '?';
      for (let j = 1; j < chunks; j += 1) {
        await waitForFileEnd(60_000, stopped);
        if (stopped()) return 'none';
        const next = await api<{ url: string }>(`${audioPath}${sep}chunk=${j}`, { timeoutMs: 25000 });
        if (stopped()) return 'none';
        await playAudioUrl(mediaUrl(next.url), playbackRates(slow).file);
      }
      if (untilDone) await waitForFileEnd(60_000, stopped);
      return 'generated';
    } catch (e) {
      const status = (e as { status?: number } | null)?.status;
      if (status === 503 || status === 429) contentAudioCooldownUntil = Date.now() + CONTENT_AUDIO_COOLDOWN_MS;
    }
  }
  if (stopped()) return 'none';
  // a sentence can take far longer than one word: allow about 0.7 s a word (more when slow)
  const words = text.trim().split(/\s+/).length;
  const maxMs = Math.max(PLAY_END_MAX_MS, words * (slow ? 1100 : 700) + 2000);
  return (await speakOnDevice(text, await getPreferredAccent(), slow, untilDone, maxMs)) ? 'device' : 'none';
}

/**
 * One of the word's stored example sentences: generated audio when the server
 * has it, else device speech. `index` matches the `examples` list from the word
 * detail response (0 = the main example).
 */
export async function playExampleSentence(wordId: string, sentence: string, index = 0, slow = false): Promise<PlaySource> {
  // same guard as word playback: a request superseded while its audio was being fetched
  // (another tap, Stop, or the question was left) never starts playing afterwards
  const token = guard.begin();
  const stopToken = stopCount;
  const current = () => guard.isCurrent(token) && stopCount === stopToken;
  return runFallback([
    {
      source: 'generated',
      run: async () => {
        // cached per sentence, one request at a time; a failed lookup is negatively cached briefly
        const url = await getExampleAudioUrl(wordId, index);
        if (!url || !current()) return false;
        await playAudioUrl(mediaUrl(url), playbackRates(slow).file);
        return true;
      },
    },
    // generated audio is an en-US voice; the device fallback follows the learner's accent
    { source: 'device', run: async () => speakOnDevice(sentence, await getPreferredAccent(), slow) },
  ], current);
}
