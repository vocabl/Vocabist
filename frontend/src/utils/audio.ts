import { createAudioPlayer, setAudioModeAsync, type AudioPlayer } from 'expo-audio';
import * as Speech from 'expo-speech';
import { api, mediaUrl } from '@/src/api/client';

let player: AudioPlayer | null = null;
let configured = false;

async function ensureMode() {
  if (configured) return;
  try {
    await setAudioModeAsync({ playsInSilentMode: true });
  } catch {
    /* ignore */
  }
  configured = true;
}

export async function playAudioUrl(url: string): Promise<void> {
  await ensureMode();
  Speech.stop();
  if (!player) player = createAudioPlayer();
  player.replace({ uri: url });
  try {
    await player.seekTo(0);
  } catch {
    /* ignore */
  }
  player.play();
}

export function stopAudio(): void {
  try {
    player?.pause();
  } catch {
    /* ignore */
  }
  Speech.stop();
}

/** On-device speech (iOS AVSpeechSynthesizer / Android TextToSpeech). */
export async function speakOnDevice(text: string, accent: 'us' | 'uk' = 'us'): Promise<boolean> {
  try {
    await ensureMode();
    try {
      player?.pause();
    } catch {
      /* ignore */
    }
    Speech.stop();
    Speech.speak(text, { language: accent === 'uk' ? 'en-GB' : 'en-US', rate: 0.92 });
    return true;
  } catch {
    return false;
  }
}

export type WordAudio = {
  us_url?: string | null;
  uk_url?: string | null;
  tts_url?: string | null;
  available?: boolean;
};

export type PlaySource = 'dictionary' | 'generated' | 'device' | 'none';

/**
 * Pronunciation, best source first: dictionary recording → generated (NVIDIA
 * Magpie) audio → on-device speech. Returns which source actually played, so the
 * UI can say so instead of pretending a recording exists.
 */
export async function playWordPronunciation(
  wordId: string,
  headword: string,
  accent: 'us' | 'uk' | undefined,
  cached: WordAudio | null,
): Promise<{ source: PlaySource; audio: WordAudio | null }> {
  let a = cached;
  if (!a) {
    try {
      a = await api<WordAudio>(`/words/${wordId}/audio`);
    } catch {
      a = null;
    }
  }
  const recorded = accent === 'uk' ? a?.uk_url || a?.us_url : a?.us_url || a?.uk_url;
  try {
    if (recorded) {
      await playAudioUrl(mediaUrl(recorded));
      return { source: 'dictionary', audio: a };
    }
    if (a?.tts_url) {
      await playAudioUrl(mediaUrl(a.tts_url));
      return { source: 'generated', audio: a };
    }
  } catch {
    /* fall through to device speech */
  }
  const ok = await speakOnDevice(headword, accent);
  return { source: ok ? 'device' : 'none', audio: a };
}

/** Example sentence: generated audio when the server has it, else device speech. */
export async function playExampleSentence(wordId: string, sentence: string): Promise<PlaySource> {
  try {
    const res = await api<{ url: string }>(`/words/${wordId}/example-audio`, { timeoutMs: 25000 });
    await playAudioUrl(mediaUrl(res.url));
    return 'generated';
  } catch {
    return (await speakOnDevice(sentence)) ? 'device' : 'none';
  }
}
