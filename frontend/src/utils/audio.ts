import { createAudioPlayer, setAudioModeAsync, type AudioPlayer, type AudioStatus } from 'expo-audio';
import * as Speech from 'expo-speech';
import { api, mediaUrl } from '@/src/api/client';
import { storage } from '@/src/utils/storage';
import { pickRecording, recordingAccent } from '@/src/utils/pronunciation';
import { playbackRates } from '@/src/utils/speaking';

let player: AudioPlayer | null = null;
let configured = false;
/** How long to wait for a file to actually start playing before trying the next source. */
const START_TIMEOUT_MS = 8000;
const SPEECH_START_TIMEOUT_MS = 5000;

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

export function stopAudio(): void {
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
export async function speakOnDevice(text: string, accent: 'us' | 'uk' = 'us', slow = false): Promise<boolean> {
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
    const timer = setTimeout(() => done(false), SPEECH_START_TIMEOUT_MS);
    try {
      Speech.speak(text, {
        language: accent === 'uk' ? 'en-GB' : 'en-US',
        rate: playbackRates(slow).device,
        onStart: () => done(true),
        onDone: () => done(true),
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

export type PlaySource = 'dictionary' | 'generated' | 'device' | 'none';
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
): Promise<{ source: PlaySource; audio: WordAudio | null; played?: Accent | null }> {
  accent = accent ?? (await getPreferredAccent());
  const rate = playbackRates(slow).file;
  let a = cached;
  if (!a) {
    try {
      a = await api<WordAudio>(`/words/${wordId}/audio`);
    } catch {
      a = null;
    }
  }
  const recorded = pickRecording(a, accent);
  if (recorded) {
    try {
      await playAudioUrl(mediaUrl(recorded), rate);
      // which accent really played: the preferred one may be missing and the other used instead
      return { source: 'dictionary', audio: a, played: recordingAccent(a, recorded) };
    } catch {
      /* try generated audio next */
    }
  }
  if (a?.tts_url) {
    try {
      await playAudioUrl(mediaUrl(a.tts_url), rate);
      return { source: 'generated', audio: a };
    } catch {
      /* fall through to device speech */
    }
  }
  const ok = await speakOnDevice(headword, accent, slow);
  return { source: ok ? 'device' : 'none', audio: a };
}

/**
 * One of the word's stored example sentences: generated audio when the server
 * has it, else device speech. `index` matches the `examples` list from the word
 * detail response (0 = the main example).
 */
export async function playExampleSentence(wordId: string, sentence: string, index = 0, slow = false): Promise<PlaySource> {
  try {
    const res = await api<{ url: string }>(`/words/${wordId}/example-audio?index=${index}`, { timeoutMs: 25000 });
    await playAudioUrl(mediaUrl(res.url), playbackRates(slow).file);
    return 'generated';
  } catch {
    // generated audio is an en-US voice; the device fallback follows the learner's accent
    return (await speakOnDevice(sentence, await getPreferredAccent(), slow)) ? 'device' : 'none';
  }
}
