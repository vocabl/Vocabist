// Pure helpers for learning screens (sentence feedback, memory insights, progress skills).
// No React or network imports, so they run under plain `node --test`.

export type FeedbackSource = 'verified' | 'ai';
export type FeedbackPart = { text: string; source: FeedbackSource } | null;
export type StructuredFeedback = {
  your_sentence: string;
  did_well: FeedbackPart;
  improvement: FeedbackPart;
  natural_version: FeedbackPart;
  why: FeedbackPart;
  try_again: { prompt: string };
};

export type FeedbackSection = { key: string; title: string; text: string; source: FeedbackSource | 'you' };

const TITLES: Record<string, string> = {
  your_sentence: 'Your sentence',
  did_well: 'What you did well',
  improvement: 'One improvement',
  natural_version: 'A more natural version',
  why: 'Why',
};

/** Ordered sections to show; empty parts are left out rather than filled with filler text. */
export function feedbackSections(fb: StructuredFeedback | null | undefined): FeedbackSection[] {
  if (!fb) return [];
  const out: FeedbackSection[] = [];
  if (fb.your_sentence) out.push({ key: 'your_sentence', title: TITLES.your_sentence, text: fb.your_sentence, source: 'you' });
  for (const key of ['did_well', 'improvement', 'natural_version', 'why'] as const) {
    const p = fb[key];
    if (p && p.text) out.push({ key, title: TITLES[key], text: p.text, source: p.source });
  }
  return out;
}

/** Label under each part so a model's opinion is never shown as a checked fact. */
export function sourceLabel(source: FeedbackSection['source']): string | null {
  if (source === 'verified') return 'Checked by Vocabist';
  if (source === 'ai') return 'AI suggestion, may be wrong';
  return null;
}

/** "Try again" keeps the sentence for a rewrite when there is something to fix, otherwise starts fresh. */
export function tryAgainKeepsText(fb: StructuredFeedback | null | undefined): boolean {
  return Boolean(fb && (fb.improvement || fb.natural_version));
}
