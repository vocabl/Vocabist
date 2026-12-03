/**
 * Split a sentence into plain / highlighted parts for the target word, matching
 * the same simple inflections the server accepts when checking a learner's
 * sentence (achieve → achieved, achieves, achieving…).
 */
export type Segment = { text: string; match: boolean };

export function wordForms(headword: string): string[] {
  const h = headword.toLowerCase().trim();
  const forms = new Set([h, `${h}s`, `${h}es`, `${h}ed`, `${h}d`, `${h}ing`, `${h}ly`, `${h}er`, `${h}est`]);
  if (h.endsWith('e')) { forms.add(`${h.slice(0, -1)}ing`); forms.add(`${h.slice(0, -1)}ed`); }
  if (h.endsWith('y')) { forms.add(`${h.slice(0, -1)}ies`); forms.add(`${h.slice(0, -1)}ied`); forms.add(`${h.slice(0, -1)}ily`); }
  if (h.length > 2 && !'aeiouwy'.includes(h[h.length - 1]) && 'aeiou'.includes(h[h.length - 2])) {
    forms.add(`${h}${h[h.length - 1]}ed`); forms.add(`${h}${h[h.length - 1]}ing`);
  }
  return [...forms];
}

const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

export function highlightWord(sentence: string, headword: string): Segment[] {
  if (!sentence || !headword.trim()) return [{ text: sentence, match: false }];
  const forms = headword.includes(' ') ? [headword.toLowerCase()] : wordForms(headword);
  forms.sort((a, b) => b.length - a.length);
  const re = new RegExp(`\\b(${forms.map(escape).join('|')})\\b`, 'gi');
  const out: Segment[] = [];
  let last = 0;
  for (const m of sentence.matchAll(re)) {
    const i = m.index ?? 0;
    if (i > last) out.push({ text: sentence.slice(last, i), match: false });
    out.push({ text: m[0], match: true });
    last = i + m[0].length;
  }
  if (last < sentence.length) out.push({ text: sentence.slice(last), match: false });
  return out.length ? out : [{ text: sentence, match: false }];
}
