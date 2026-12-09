// Pure helpers for preparing a session's audio and for the Learn New Words intro
// (no React, network or native imports; tests/learning-intro.test.mjs).

/** A stable local file name for a generated-audio URL: a hash plus its extension. */
export function cacheFileName(url: string): string {
  let h1 = 0x811c9dc5;
  let h2 = 5381;
  for (let i = 0; i < url.length; i += 1) {
    const c = url.charCodeAt(i);
    h1 = Math.imul(h1 ^ c, 16777619) >>> 0;
    h2 = (Math.imul(h2, 33) + c) >>> 0;
  }
  const ext = (url.split('?')[0].match(/\.(mp3|wav|m4a|aac|ogg|opus)$/i)?.[1] ?? 'mp3').toLowerCase();
  return `tts-${h1.toString(16).padStart(8, '0')}${h2.toString(16).padStart(8, '0')}.${ext}`;
}

/** Runs fn over items with at most `limit` at a time; never rejects (errors are fn's job). */
export async function mapLimit<T>(items: T[], limit: number, fn: (item: T) => Promise<void>): Promise<void> {
  let next = 0;
  const worker = async () => {
    while (next < items.length) {
      const i = next;
      next += 1;
      try { await fn(items[i]); } catch { /* reported by fn */ }
    }
  };
  await Promise.all(Array.from({ length: Math.max(1, Math.min(limit, items.length)) }, worker));
}

export type IntroCard = {
  headword?: string; phonetic?: string | null; simple_definition?: string | null; easy_meaning?: string | null; definition?: string | null;
  example?: string | null; cefr?: string | null; part_of_speech?: string | null;
};
export type IntroQuestion = {
  word_id: string; headword?: string; teach?: boolean; reinforce?: boolean; card?: IntroCard | null;
};
export type IntroWord = {
  word_id: string; headword: string; meaning: string | null; phonetic: string | null; example: string | null;
  cefr: string | null; part_of_speech: string | null; isNew: boolean;
};

/** The session's words in order, once each, with what the intro preview can show. Only what the
 *  questions already carry is used: nothing is invented, missing parts stay null. */
export function introWords(questions: IntroQuestion[]): IntroWord[] {
  const seen = new Map<string, IntroWord>();
  for (const q of questions) {
    if (!q.word_id) continue;
    const c = q.card ?? {};
    const hw = (c.headword ?? q.headword ?? '').trim();
    const prev = seen.get(q.word_id);
    const isNew = !!(q.teach && !q.reinforce);
    if (prev) {
      prev.isNew = prev.isNew || isNew;
      prev.meaning = prev.meaning ?? clean(c.simple_definition ?? c.easy_meaning ?? c.definition);
      prev.phonetic = prev.phonetic ?? clean(c.phonetic);
      prev.example = prev.example ?? clean(c.example);
      continue;
    }
    if (!hw) continue;
    seen.set(q.word_id, {
      word_id: q.word_id, headword: hw, meaning: clean(c.simple_definition ?? c.easy_meaning ?? c.definition), phonetic: clean(c.phonetic),
      example: clean(c.example), cefr: clean(c.cefr)?.toUpperCase() ?? null, part_of_speech: clean(c.part_of_speech), isNew,
    });
  }
  return [...seen.values()];
}

/**
 * What the intro may show before the questions. New words are taught on a card before they are
 * tested, so their headword, meaning, pronunciation and audio can be previewed. Review words are
 * tested without a card first: listing or playing them would give answers away (the answer-leak
 * rule), so they are only counted.
 */
export function introPreview(questions: IntroQuestion[]): { preview: IntroWord[]; reviewCount: number } {
  const all = introWords(questions);
  const preview = all.filter((w) => w.isNew);
  return { preview, reviewCount: all.length - preview.length };
}

function clean(v: string | null | undefined): string | null {
  const t = (v ?? '').trim();
  return t ? t : null;
}

/** What the intro's small indicators say: how many preview words have a meaning, a
 *  pronunciation (IPA) and an example. Counts only what is really there. */
export function introCoverage(words: IntroWord[]): { meanings: number; pronunciations: number; examples: number } {
  return {
    meanings: words.filter((w) => w.meaning).length,
    pronunciations: words.filter((w) => w.phonetic).length,
    examples: words.filter((w) => w.example).length,
  };
}

/** Rough session length for the intro: about 20 seconds a question, 40 for a new-word card. */
export function sessionMinutes(scored: number, newCards: number): number {
  return Math.max(1, Math.round((scored * 20 + newCards * 40) / 60));
}

export type PrepState = 'loading' | 'ready' | 'failed';

/** One line under "Listen to all words". */
export function prepLine(states: Record<string, PrepState>, total: number): string {
  const v = Object.values(states);
  const ready = v.filter((s) => s === 'ready').length;
  const failed = v.filter((s) => s === 'failed').length;
  if (!total) return '';
  if (failed && ready + failed >= total) {
    return failed === total ? "Audio couldn't be prepared. You can still listen to each word with your device's voice."
      : `${ready} of ${total} words ready. ${failed} couldn't load; they will use your device's voice.`;
  }
  if (ready >= total) return 'Audio ready for every word.';
  return `Preparing audio… ${ready} of ${total}`;
}

/** Short source label for the word now playing; UK / US only when the dictionary labelled the
 *  recording; generated audio is an American English voice. */
export function playingLabel(source: 'dictionary' | 'generated' | 'device' | 'none', accent: 'us' | 'uk' | null): string {
  if (source === 'dictionary') return accent === 'uk' ? 'UK recording' : accent === 'us' ? 'US recording' : 'Recording (accent not stated)';
  if (source === 'generated') return 'Generated voice (American English)';
  if (source === 'device') return "Your device's voice";
  return 'No audio';
}
