// Pure safety net against questions that give their answer away (no React or native imports;
// tested with node --test). The server never builds such questions (backend/answer_leak.py); this
// catches an item stored in a session that was started before that rule, so it is withdrawn
// instead of shown. Only what the app has before answering is used: prompt, hint and options.

const HEADWORD_ANSWER = new Set(['word_recognition', 'spelling', 'fill_blank', 'sentence_completion', 'collocation',
  'confusing_words', 'listening_choice', 'listening_spelling', 'listening_sentence']);
const DEFINITION_OPTIONS = new Set(['multiple_choice', 'context_choice']);

export function tokens(text: string | null | undefined): string[] {
  return (text ?? '').toLowerCase().replace(/[\u2018\u2019]/g, "'")
    .match(/[a-z0-9]+(?:['-][a-z0-9]+)*/g)?.flatMap((t) => {
      const base = t.endsWith("'s") ? t.slice(0, -2) : t;
      return base.includes('-') ? [base, ...base.split('-').filter(Boolean)] : [base];
    }) ?? [];
}

/** The word and its regular inflections, plus -ly (enough for a safety net; the server is stricter). */
export function forms(word: string): Set<string> {
  const w = word.toLowerCase().trim();
  const out = new Set([w, `${w}s`, `${w}es`, `${w}ed`, `${w}d`, `${w}ing`, `${w}ly`, `${w}er`, `${w}est`]);
  if (w.endsWith('e')) { out.add(`${w.slice(0, -1)}ing`); out.add(`${w.slice(0, -1)}ed`); }
  if (w.endsWith('y')) { out.add(`${w.slice(0, -1)}ies`); out.add(`${w.slice(0, -1)}ied`); out.add(`${w.slice(0, -1)}ily`); }
  return out;
}

/** True when `text` contains the headword (or a simple form of it) as a whole word or phrase. */
export function mentions(text: string | null | undefined, headword: string): boolean {
  const hw = tokens(headword);
  const t = tokens(text);
  if (!hw.length || !t.length) return false;
  if (hw.length === 1) {
    const f = forms(hw[0]);
    return t.some((x) => f.has(x));
  }
  const first = forms(hw[0]);
  return t.some((x, i) => first.has(x) && hw.slice(1).every((h, j) => t[i + 1 + j] === h));
}

type Item = { mode: string; headword: string; prompt: string; hint?: string | null; options?: string[] };

/** Why this item would reveal its answer before the learner chooses, or null. */
export function answerLeak(q: Item | null | undefined): string | null {
  if (!q?.headword) return null;
  if (HEADWORD_ANSWER.has(q.mode)) {
    const visible = [q.prompt, q.mode === 'spelling' ? '' : q.hint ?? ''].join('\n');
    if (mentions(visible, q.headword)) return 'target_in_stem';
  }
  if (DEFINITION_OPTIONS.has(q.mode) && q.options?.length) {
    const naming = q.options.filter((o) => mentions(o, q.headword));
    if (naming.length === 1) return 'only_one_option_names_target';
  }
  if (q.mode === 'word_usage' && q.options?.length) {
    if (q.options.filter((o) => mentions(o, q.headword)).length === 1) return 'only_one_option_names_target';
  }
  return null;
}
