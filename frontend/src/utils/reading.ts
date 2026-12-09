/**
 * Reading helpers (app/read/*). Pure: no React or network imports, tested with node --test.
 *
 *  - articleParagraphs: article text as paragraphs of tokens. Only the word itself is tappable;
 *    punctuation, quotes and dashes around it are not, so a tap never looks up "word," and
 *    never selects the neighbour. Apostrophes and hyphens inside a word stay part of it.
 *  - Reading progress and word contexts kept on this device (per user), with honest limits.
 */

/** Letters of English text, including accented Latin letters (café, naïve, Zoë). */
const L = "A-Za-z\u00C0-\u00D6\u00D8-\u00F6\u00F8-\u024F";
const WORD_RE = new RegExp(`[${L}]+(?:['’\\-][${L}]+)*`, 'g');
const SENTENCE_END = /[.!?…]["'”’)\]]*$/;

export type Token =
  | { kind: 'word'; text: string; key: string; sentence: number; index: number }
  | { kind: 'text'; text: string };
export type Paragraph = { tokens: Token[]; sentences: string[] };

/** "Café," -> "café"; "Don’t" -> "don't"; null when there is no word worth looking up. */
export function wordKey(raw: string): string | null {
  const m = (raw || '').replace(/[’‘ʼ`´]/g, "'").match(new RegExp(`[${L}]+(?:['\\-][${L}]+)*`));
  if (!m) return null;
  const w = m[0].toLowerCase();
  return w.replace(/[^a-z\u00C0-\u024F]/g, '').length >= 3 && w.length <= 40 ? w : null;
}

function splitSentences(p: string): string[] {
  const out: string[] = [];
  let cur = '';
  for (const part of p.split(/(\s+)/)) {
    cur += part;
    if (/\S/.test(part) && SENTENCE_END.test(part)) { out.push(cur.trim()); cur = ''; }
  }
  if (cur.trim()) out.push(cur.trim());
  return out;
}

/** Paragraphs (blank lines; a single line break is kept inside a paragraph) of tokens. */
export function articleParagraphs(body: string): Paragraph[] {
  let index = 0;
  return (body || '').split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean).map((p) => {
    const sentences = splitSentences(p);
    const tokens: Token[] = [];
    sentences.forEach((s, si) => {
      if (si > 0) tokens.push({ kind: 'text', text: ' ' });
      let last = 0;
      for (const m of s.matchAll(WORD_RE)) {
        const start = m.index ?? 0;
        if (start > last) tokens.push({ kind: 'text', text: s.slice(last, start) });
        const key = wordKey(m[0]);
        tokens.push(key ? { kind: 'word', text: m[0], key, sentence: si, index: index++ } : { kind: 'text', text: m[0] });
        last = start + m[0].length;
      }
      if (last < s.length) tokens.push({ kind: 'text', text: s.slice(last) });
    });
    return { tokens, sentences };
  });
}

// ---- reading progress on this device ------------------------------------------------

export type ReadingEntry = {
  id: string; title: string; level: string; minutes: number;
  /** 0..1, how far down the article the reader scrolled. */
  progress: number;
  /** Scroll offset in px, used to return to the same place on this device. */
  offset: number;
  updatedAt: number;
  completed: boolean;
};
export type ReadingLog = Record<string, ReadingEntry>;
export const READING_KEEP = 20;
export const readingKey = (uid: string | null | undefined) => `vocabist.reading.v1.${uid || 'anon'}`;

/** Fraction read from a scroll event, clamped to 0..1. */
export function scrollProgress(offsetY: number, contentHeight: number, viewHeight: number): number {
  const max = contentHeight - viewHeight;
  if (!(max > 0)) return contentHeight > 0 ? 1 : 0;
  return Math.max(0, Math.min(1, offsetY / max));
}

/** Merge an update; progress only moves forward unless the article is restarted; keeps the newest 20. */
export function recordReading(log: ReadingLog | null | undefined, e: Partial<ReadingEntry> & { id: string }, now = Date.now()): ReadingLog {
  const prev = (log ?? {})[e.id];
  const entry: ReadingEntry = {
    id: e.id, title: e.title ?? prev?.title ?? '', level: e.level ?? prev?.level ?? '', minutes: e.minutes ?? prev?.minutes ?? 0,
    progress: Math.max(0, Math.min(1, e.progress ?? prev?.progress ?? 0)),
    offset: Math.max(0, e.offset ?? prev?.offset ?? 0),
    updatedAt: now,
    completed: !!(e.completed ?? prev?.completed),
  };
  const all = { ...(log ?? {}), [e.id]: entry };
  const keep = Object.values(all).sort((a, b) => b.updatedAt - a.updatedAt).slice(0, READING_KEEP);
  return Object.fromEntries(keep.map((x) => [x.id, x]));
}

/** The article to offer under "Continue reading": the latest one started and not finished. */
export function continueReading(log: ReadingLog | null | undefined): ReadingEntry | null {
  return Object.values(log ?? {})
    .filter((e) => !e.completed && e.progress >= 0.05 && e.progress < 0.95)
    .sort((a, b) => b.updatedAt - a.updatedAt)[0] ?? null;
}

/** Recently opened articles, newest first (the continue-reading one excluded). */
export function recentlyRead(log: ReadingLog | null | undefined, n = 3): ReadingEntry[] {
  const cont = continueReading(log);
  return Object.values(log ?? {}).filter((e) => e.id !== cont?.id).sort((a, b) => b.updatedAt - a.updatedAt).slice(0, n);
}

/** "Halfway through", "3 min left" style label from real progress only. */
export function progressLabel(e: Pick<ReadingEntry, 'progress' | 'minutes' | 'completed'>): string {
  if (e.completed) return 'Finished';
  const pct = Math.round(e.progress * 100);
  const left = e.minutes ? Math.max(1, Math.round(e.minutes * (1 - e.progress))) : 0;
  return left ? `${pct}% read · about ${left} min left` : `${pct}% read`;
}

// ---- where a word was met (this device) ---------------------------------------------

export type WordContext = { sentence: string; source: 'reading' | 'text'; title?: string; articleId?: string; at: number };
export type ContextLog = Record<string, WordContext[]>;
export const CONTEXTS_PER_WORD = 3;
export const contextsKey = (uid: string | null | undefined) => `vocabist.wordContexts.v1.${uid || 'anon'}`;

/** Add where a word was met. The same sentence is kept once; at most three, newest first. */
export function addContext(log: ContextLog | null | undefined, wordId: string, c: Omit<WordContext, 'at'>, now = Date.now()): ContextLog {
  const sentence = (c.sentence || '').replace(/\s+/g, ' ').trim().slice(0, 300);
  if (!wordId || !sentence) return { ...(log ?? {}) };
  const prev = ((log ?? {})[wordId] ?? []).filter((x) => x.sentence.toLowerCase() !== sentence.toLowerCase());
  return { ...(log ?? {}), [wordId]: [{ ...c, sentence, at: now }, ...prev].slice(0, CONTEXTS_PER_WORD) };
}

// ---- article list ------------------------------------------------------------------

export type ListedArticle = { id: string; title: string; level: string; topic: string; excerpt?: string };

/** Topics that have at least one published article, largest first (empty topics are not offered). */
export function topicsWithArticles(list: readonly ListedArticle[]): { slug: string; count: number }[] {
  const n = new Map<string, number>();
  for (const a of list) if (a.topic) n.set(a.topic, (n.get(a.topic) ?? 0) + 1);
  return [...n.entries()].map(([slug, count]) => ({ slug, count })).sort((a, b) => b.count - a.count || a.slug.localeCompare(b.slug));
}

const fold = (s: string) => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();

/** Level, topic and a search over title and summary (accents and case ignored). */
export function filterArticles<T extends ListedArticle>(list: readonly T[], f: { level?: string | null; topic?: string | null; search?: string }): T[] {
  const terms = fold(f.search ?? '').split(/\s+/).filter(Boolean);
  return list.filter((a) => (!f.level || a.level === f.level) && (!f.topic || a.topic === f.topic)
    && terms.every((t) => fold(`${a.title} ${a.excerpt ?? ''}`).includes(t)));
}
