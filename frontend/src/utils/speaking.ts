// Pure helpers for the Speaking studio (no React or native imports; tested with node --test).

export type SpeakingStatus = {
  available: boolean; provider: string | null; max_seconds: number; language: string; default_used: boolean;
  metrics: string[]; note: string; accepts_compressed?: boolean;
};
export type WordFeedback = { word: string; accuracy: number | null; issue: string | null };
export type SpeakingResult = {
  reference_text: string; language: string; default_used: boolean; recognized_text: string;
  scores: Partial<Record<'pronunciation' | 'accuracy' | 'fluency' | 'completeness', number>>;
  words: WordFeedback[]; note: string; duplicate?: boolean;
};

const METRIC_TEXT: Record<string, { label: string; help: string }> = {
  pronunciation: { label: 'Overall pronunciation', help: 'A combined score from the speech service' },
  accuracy: { label: 'Accuracy', help: 'How closely your sounds matched the expected pronunciation' },
  fluency: { label: 'Fluency', help: 'How smoothly you spoke, without unnatural pauses' },
  completeness: { label: 'Completeness', help: 'How much of the text you said' },
};

export type MetricRow = { key: string; label: string; help: string; value: number };

/** Only the metrics the provider returned, in a fixed order. Nothing is filled in or rescaled. */
export function metricRows(scores: SpeakingResult['scores'] | null | undefined): MetricRow[] {
  return (['pronunciation', 'accuracy', 'fluency', 'completeness'] as const)
    .filter((k) => typeof scores?.[k] === 'number')
    .map((k) => ({ key: k, ...METRIC_TEXT[k], value: scores![k] as number }));
}

const ISSUE_TEXT: Record<string, string> = {
  mispronounced: 'sounded different from the expected pronunciation',
  missed: 'was not heard',
  extra: 'was said but is not in the text',
  unexpected_pause: 'had a pause in an unexpected place',
  missing_pause: 'needed a short pause',
  monotone: 'sounded flat',
};

/** One plain sentence per word the service flagged; words without an issue are not listed. */
export function wordIssues(words: WordFeedback[] | null | undefined): string[] {
  return (words ?? []).filter((w) => w.issue && ISSUE_TEXT[w.issue]).map((w) => `“${w.word}” ${ISSUE_TEXT[w.issue!]}.`);
}

/** A short, honest summary line. Scores are 0-100 from the provider; no "native-like" claims. */
export function resultSummary(r: SpeakingResult): string {
  const p = r.scores.pronunciation ?? r.scores.accuracy;
  if (p == null) return 'The speech service checked your recording.';
  if (p >= 85) return 'Clear pronunciation. Keep practising to stay consistent.';
  if (p >= 60) return 'Mostly clear. Listen again and repeat the words marked below.';
  return 'Some sounds were hard to recognise. Listen again, then try slowly.';
}

export function languageLabel(s: Pick<SpeakingStatus, 'language' | 'default_used'>): string {
  const names: Record<string, string> = {
    'en-US': 'American English', 'en-GB': 'British English', 'en-CA': 'Canadian English', 'en-AU': 'Australian English',
  };
  const n = names[s.language] ?? s.language;
  return s.default_used ? `Checked against ${n} (International English has no separate model)` : `Checked against ${n}`;
}

/** Make sure the upload is a data:audio/... URL, whatever mime the platform reported. */
export function audioDataUrl(base64: string, uri: string): string {
  const ext = (uri.split('?')[0].split('.').pop() || '').toLowerCase();
  const mime = ext === 'wav' ? 'audio/wav' : ext === 'ogg' || ext === 'opus' ? 'audio/ogg' : 'audio/mp4';
  return `data:${mime};base64,${base64}`;
}

export type RecordState = 'idle' | 'asking' | 'denied' | 'recording' | 'recorded' | 'checking' | 'done' | 'error';

/** User-facing message for each failure the server or device can report. */
export function speakingError(status: number | null, message?: string): string {
  if (status === null) return "You're offline. Your recording was not sent; try again when connected.";
  if (status === 413) return 'That recording is too long. Keep it under 30 seconds.';
  if (status === 415) return 'The recording could not be read. Please try again.';
  if (status === 422) return message || "We couldn't hear any speech. Try again a little closer to the microphone.";
  if (status === 429) return "You've reached this hour's speaking limit. Try again later.";
  if (status === 503) return 'Speaking feedback is not available right now. You can still listen and repeat.';
  if (status === 504) return 'Checking took too long. Please try again.';
  return 'Your recording could not be checked. Please try again.';
}

export type PickWord = { id: string; headword: string; cefr?: string | null };

/** Words offered when Speaking practice is opened without one: saved words first, then other
 * published words, without duplicates. */
export function speakingChoices(saved: PickWord[] | null | undefined, others: PickWord[] | null | undefined, max = 8): PickWord[] {
  const seen = new Set<string>();
  const out: PickWord[] = [];
  for (const w of [...(saved ?? []), ...(others ?? [])]) {
    if (!w?.id || !w.headword || seen.has(w.id)) continue;
    seen.add(w.id);
    out.push({ id: w.id, headword: w.headword, cefr: w.cefr ?? null });
    if (out.length >= max) break;
  }
  return out;
}

/** "Send for pronunciation feedback" is offered only when the server reports a configured
 * pronunciation-assessment provider (`available`). Recording itself is local and always offered.
 * `compressedRecording` is true where the phone records AAC (Android): the server must then be
 * able to convert it (`accepts_compressed`); an older server without the field is trusted. */
export function canAssess(
  status: Pick<SpeakingStatus, 'available' | 'accepts_compressed'> | null | undefined,
  compressedRecording = false,
): boolean {
  if (status?.available !== true) return false;
  return !compressedRecording || status.accepts_compressed !== false;
}

/** @deprecated Older name of canAssess (whether a recording can be sent for scoring). */
export const canRecord = canAssess;

/** Where the learner is in record → play back → (optionally) send. */
export type RecordingStep = {
  canStart: boolean; canStop: boolean; canPlay: boolean; canSend: boolean; canDelete: boolean;
};

/** Which recording controls are enabled. A recording is sent at most once, only on request and
 *  only when scoring is available; nothing can be sent while recording, asking or checking. */
export function recordingStep(state: RecordState, hasRecording: boolean, assessable: boolean, sent: boolean): RecordingStep {
  const busy = state === 'asking' || state === 'recording' || state === 'checking';
  return {
    canStart: !busy,
    canStop: state === 'recording',
    canPlay: hasRecording && !busy,
    canSend: assessable && hasRecording && !busy && !sent,
    canDelete: hasRecording && !busy,
  };
}

/** "0:07" */
export function clock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

// Playback speeds. Device speech: 1.0 is the engine's normal rate; 0.92 is slightly slower and
// clearer for learners. Files are slowed with pitch correction so the voice is not deepened.
export const DEVICE_RATE = 0.92;
export const DEVICE_SLOW_RATE = 0.6;
export const FILE_SLOW_RATE = 0.7;

/** Speech rate for on-device speech and playback rate for audio files. */
export function playbackRates(slow: boolean): { device: number; file: number } {
  return slow ? { device: DEVICE_SLOW_RATE, file: FILE_SLOW_RATE } : { device: DEVICE_RATE, file: 1 };
}

/** A failed check can be sent again with the same recording (and the same request id, so the
 * server never charges it twice) when it never reached the service or the service failed:
 * offline, timeout (504), service error (502) or outage (503). Not for limits or bad audio. */
export function canRetrySend(status: number | null): boolean {
  return status === null || status === 502 || status === 503 || status === 504;
}

export type FlaggedWord = { word: string; accuracy: number | null; text: string };

/** Words the service flagged, with its accuracy for that word when it gave one (0-100). */
export function flaggedWords(words: WordFeedback[] | null | undefined): FlaggedWord[] {
  return (words ?? [])
    .filter((w) => w.word && w.issue && ISSUE_TEXT[w.issue])
    .map((w) => ({
      word: w.word,
      accuracy: typeof w.accuracy === 'number' ? Math.round(w.accuracy) : null,
      text: `“${w.word}” ${ISSUE_TEXT[w.issue!]}.`,
    }));
}

function norm(s: string | null | undefined): string {
  return (s ?? '').split(/\s+/).filter(Boolean).join(' ');
}

/** Index of the sentence the speaking screen shows (easy example first) in the word's stored
 * example list (example, easy example, then meanings; duplicates removed), so the generated
 * audio is of the same sentence. */
export function sentenceIndex(example: string | null | undefined, easyExample: string | null | undefined): number {
  const ex = norm(example);
  const easy = norm(easyExample);
  if (!easy || !ex) return 0;
  return ex.toLowerCase() === easy.toLowerCase() ? 0 : 1;
}

const CEFR = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2'];

/** Word list path for the speaking picker: words at the learner's level when it is known. */
export function pickerPath(level: string | null | undefined): string {
  const l = (level ?? '').toUpperCase();
  return CEFR.includes(l) ? `/words?limit=12&cefr=${l}` : '/words?limit=12';
}
