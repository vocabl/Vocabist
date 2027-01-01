// Pure helpers for learning screens (sentence feedback, memory insights, progress skills).
// No React or network imports, so they run under plain `node --test`.

export type FeedbackSource = 'verified' | 'ai';
export type FeedbackPart = { text: string; source: FeedbackSource } | null;
/** How serious a suggested change is (backend sentence_feedback.ISSUE_TYPES), most serious first. */
export type IssueType = 'grammar_error' | 'word_usage' | 'unnatural' | 'style' | 'acceptable';

export type StructuredFeedback = {
  your_sentence: string;
  did_well: FeedbackPart;
  improvement: FeedbackPart;
  natural_version: FeedbackPart;
  why: FeedbackPart;
  try_again: { prompt: string };
  /** Newer servers: what kind of change the improvement is. */
  improvement_type?: IssueType | null;
  /** Up to two other natural ways to say the same idea. */
  alternatives?: { text: string; source: FeedbackSource }[];
  /** Capital letters / end punctuation when a more important change is the improvement. */
  polish?: FeedbackPart;
  /** Not a correction: informal English (ain't, gonna) or two accepted forms (the data is/are). */
  note?: FeedbackPart;
  verdict?: { type: IssueType; label: string; required: boolean; message: string } | null;
};

export type FeedbackSection = { key: string; title: string; text: string; source: FeedbackSource | 'you' };

const TITLES: Record<string, string> = {
  your_sentence: 'Your sentence',
  did_well: 'What you did well',
  improvement: 'One improvement',
  natural_version: 'A more natural version',
  why: 'Why',
  alternatives: 'Other ways to say it',
  polish: 'Optional polish',
  note: 'Good to know',
};

/** The improvement's title says whether it is a required correction, a recommendation or optional. */
const IMPROVEMENT_TITLES: Partial<Record<IssueType, string>> = {
  grammar_error: 'Grammar to fix',
  word_usage: 'Word choice to fix',
  unnatural: 'Recommended change',
  style: 'Optional polish',
};

export function improvementTitle(type: IssueType | null | undefined): string {
  return (type && IMPROVEMENT_TITLES[type]) || TITLES.improvement;
}

/** Ordered sections to show; empty parts are left out rather than filled with filler text. */
export function feedbackSections(fb: StructuredFeedback | null | undefined): FeedbackSection[] {
  if (!fb) return [];
  const out: FeedbackSection[] = [];
  if (fb.your_sentence) out.push({ key: 'your_sentence', title: TITLES.your_sentence, text: fb.your_sentence, source: 'you' });
  for (const key of ['did_well', 'improvement', 'natural_version', 'why'] as const) {
    const p = fb[key];
    const title = key === 'improvement' ? improvementTitle(fb.improvement_type) : TITLES[key];
    if (p && p.text) out.push({ key, title, text: p.text, source: p.source });
  }
  const alts = (fb.alternatives ?? []).filter((a) => a && a.text).slice(0, 2);
  if (alts.length) {
    out.push({ key: 'alternatives', title: TITLES.alternatives, text: alts.map((a) => a.text).join('\n'), source: alts[0].source });
  }
  if (fb.polish && fb.polish.text) out.push({ key: 'polish', title: TITLES.polish, text: fb.polish.text, source: fb.polish.source });
  if (fb.note && fb.note.text) out.push({ key: 'note', title: TITLES.note, text: fb.note.text, source: fb.note.source });
  return out;
}

/** One honest opening line: required correction, recommended change, optional polish, or fine. */
export function verdictLine(fb: StructuredFeedback | null | undefined): string | null {
  return fb?.verdict?.message || null;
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

// ---------------------------------------------------------------- Smart Review card
export type ReviewCounts = {
  due: number; overdue: number; learning_due?: number; maintenance_due?: number; maintenance_today?: number;
  /** Model estimates (newer APIs only). */
  estimated_minutes?: number; needs_attention?: number; forget_soon?: number;
};

/** One line for the Smart Review card: what is due, roughly how long it takes, what is overdue. */
export function reviewMeta(r: ReviewCounts): string {
  if (!r.due) {
    return r.forget_soon ? `Nothing due now · ${r.forget_soon} coming up in the next few days` : 'Nothing due right now';
  }
  const parts = [`${r.due} due`];
  if (r.estimated_minutes) parts.push(`about ${r.estimated_minutes} min`);
  if (r.overdue) parts.push(`${r.overdue} overdue`);
  if (r.maintenance_today) parts.push(`${r.maintenance_today} mastered ${r.maintenance_today === 1 ? 'check' : 'checks'}`);
  return parts.join(' · ');
}

// ---------------------------------------------------------------- Progress: memory insights
type WordRef = { word_id: string; headword: string };
export type MemoryInsights = {
  is_estimate: true; note: string; due: number; estimated_minutes: number;
  needs_attention: { count: number; words: WordRef[] };
  recently_mastered: { count: number; words: WordRef[] };
  maintained: { count: number };
  forget_soon: { count: number; words: WordRef[]; days: number };
};
export type InsightLine = { key: string; text: string; words: WordRef[] };

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** Lines with a count of zero are left out, so nothing is shown that did not happen. */
export function memoryInsightLines(mi: MemoryInsights | null | undefined): InsightLine[] {
  if (!mi) return [];
  const out: InsightLine[] = [];
  if (mi.needs_attention.count) {
    out.push({ key: 'attention', words: mi.needs_attention.words,
      text: `${plural(mi.needs_attention.count, 'word needs', 'words need')} attention: missed last time or fading` });
  }
  if (mi.forget_soon.count) {
    out.push({ key: 'forget_soon', words: mi.forget_soon.words,
      text: `${plural(mi.forget_soon.count, 'word is', 'words are')} likely to need a review in the next ${mi.forget_soon.days} days` });
  }
  if (mi.recently_mastered.count) {
    out.push({ key: 'mastered', words: mi.recently_mastered.words,
      text: `${plural(mi.recently_mastered.count, 'word', 'words')} mastered in the last 14 days` });
  }
  if (mi.maintained.count) {
    out.push({ key: 'maintained', words: [],
      text: `${plural(mi.maintained.count, 'mastered word', 'mastered words')} kept up with a correct review in the last 30 days` });
  }
  return out;
}

// ---------------------------------------------------------------- Progress: skills and reading
export type SkillRate = { answered: number; correct: number; accuracy: number | null };
export type Skills = Record<'recognition' | 'recall' | 'context' | 'listening', SkillRate>;
export type SkillRow = { key: string; label: string; help: string } & SkillRate;

const SKILL_TEXT: [keyof Skills, string, string][] = [
  ['recognition', 'Recognising', 'Choosing the right word or meaning'],
  ['recall', 'Recalling', 'Typing the word or its meaning from memory'],
  ['context', 'Using in context', 'Completing sentences and word partners'],
  ['listening', 'Listening', 'Answers to questions you heard'],
];

/** Listening is shown only once the learner has answered a listening question. */
export function skillRows(s: Skills | null | undefined): SkillRow[] {
  if (!s) return [];
  return SKILL_TEXT
    .filter(([k]) => s[k] && (k !== 'listening' || s[k].answered > 0))
    .map(([key, label, help]) => ({ key, label, help, ...s[key] }));
}

export type Reading = { articles: number; checks: number; comprehension: number | null };

export function readingLine(r: Reading | null | undefined): string | null {
  if (!r || !r.articles) return null;
  const parts = [`${plural(r.articles, 'article', 'articles')} read in the last 30 days`];
  if (r.comprehension != null) parts.push(`${r.comprehension}% of comprehension questions right`);
  return parts.join(' · ');
}

// ---------------------------------------------------------------- Word detail: use it naturally
export type NaturalUseInput = {
  headword: string;
  collocations?: unknown; grammar_patterns?: unknown; register?: unknown;
};
export type NaturalUse = {
  collocations: string[]; patterns: string[]; register: { label: string; text: string } | null;
  canPractiseCollocation: boolean;
};

const REGISTER_TEXT: Record<string, { label: string; text: string }> = {
  formal: { label: 'Formal', text: 'Used in writing, at work and in official situations.' },
  informal: { label: 'Informal', text: 'Used with friends and in relaxed conversation; avoid it in formal writing.' },
  technical: { label: 'Technical', text: 'Used mainly by specialists in a subject.' },
  neutral: { label: 'Neutral', text: 'Fine in most situations, spoken or written.' },
};

const strings = (v: unknown, max: number): string[] =>
  Array.isArray(v) ? [...new Set(v.filter((x): x is string => typeof x === 'string' && x.trim() !== '').map((x) => x.trim()))].slice(0, max) : [];

/** Only stored fields are shown (usage notes stay in Meaning); nothing is generated on the device. Returns null when
 *  the word has none of them, so the section is hidden instead of showing placeholders. */
export function naturalUse(w: NaturalUseInput): NaturalUse | null {
  const collocations = strings(w.collocations, 6);
  const patterns = strings(w.grammar_patterns, 4);
  const register = typeof w.register === 'string' ? REGISTER_TEXT[w.register] ?? null : null;
  if (!collocations.length && !patterns.length && !register) return null;
  const hw = w.headword.toLowerCase();
  // Same rule as the backend collocation question: the exact headword appears once.
  const canPractiseCollocation = !hw.includes(' ') && collocations.some((c) =>
    c.split(/\s+/).filter((t) => t.toLowerCase().replace(/[.,;:!?]/g, '') === hw).length === 1 && c.split(/\s+/).length >= 2);
  return { collocations, patterns, register, canPractiseCollocation };
}

// ---------------------------------------------------------------- Reading: comprehension check
export type ArticleQuestion = { question: string; options: string[] };
export type CheckResult = { results: { correct: boolean; answer: number; explanation?: string | null }[]; correct: number; total: number };

/** Answers in question order, or null until every question has one (the server needs all). */
export function answersReady(questions: readonly { options: string[] }[], picked: Record<number, number>): number[] | null {
  if (!questions.length) return null;
  const out = questions.map((_, i) => picked[i]);
  return out.every((x) => Number.isInteger(x) && x >= 0) ? out : null;
}

export function checkSummary(r: CheckResult): string {
  if (r.correct === r.total) return `All ${r.total} right. You understood the text well.`;
  return `${r.correct} of ${r.total} right. Read the explanations, then look at the text again.`;
}

// ---------------------------------------------------------------- Discover: picked for you
export type Suggestion = {
  id: string; headword: string; cefr?: string | null; part_of_speech?: string | null;
  simple_definition?: string | null; source: 'connected' | 'reading' | 'level'; reason: string;
};

/** Personal picks (connected to their words or from what they read). Level-only picks are
 *  already covered by "Recommended for you", so they are not repeated here. */
export function pickedForYou(s: Suggestion[] | null | undefined): Suggestion[] {
  return (s ?? []).filter((x) => x.source !== 'level' && x.reason);
}

export function withoutIds<T extends { id: string }>(items: T[], shown: { id: string }[]): T[] {
  const ids = new Set(shown.map((x) => x.id));
  return items.filter((x) => !ids.has(x.id));
}
