// Display helpers (pure).
const nf = new Intl.NumberFormat('en-GB');

export function num(n: number | null | undefined): string {
  return typeof n === 'number' && Number.isFinite(n) ? nf.format(n) : '—';
}

export function pct(n: number | null | undefined, digits = 1): string {
  return typeof n === 'number' && Number.isFinite(n) ? `${n.toFixed(digits)}%` : '—';
}

export function dateTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  return d.toLocaleString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
}

export function dateOnly(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? '—' : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
}

/** Milliseconds as "1,234 ms"; a dash for a missing or non-finite value. */
export function ms(n: number | null | undefined): string {
  return typeof n === 'number' && Number.isFinite(n) ? `${nf.format(Math.round(n))} ms` : '—';
}

/** A benchmark metric id (vocabulary_generation_score) as words. */
export function metricLabel(metric: string): string {
  return titleCase(metric.replace(/_/g, ' '));
}

export function titleCase(s: string | null | undefined): string {
  if (!s) return '—';
  return s.toLowerCase().replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase());
}

/** Content status as editors see it: REVIEW is "Pending review"; ARCHIVED covers rejected. */
export const STATUS_LABEL: Record<string, string> = {
  PUBLISHED: 'Published', REVIEW: 'Pending review', DRAFT: 'Draft', ARCHIVED: 'Archived / rejected', NOT_IMPORTED: 'Not imported',
};

export function statusLabel(s: string | null | undefined): string {
  return s ? (STATUS_LABEL[s] ?? titleCase(s)) : '—';
}

/** Plain-language names for publish-gate codes (backend content_quality.py, scenarios.py, expressions.py). */
export const QUALITY_TEXT: Record<string, string> = {
  AI_NOT_REVIEWED: 'AI-written: a person must check it',
  MISSING_DEFINITION: 'No definition',
  MISSING_EXAMPLE: 'No example sentence',
  EXAMPLE_LACKS_WORD: 'An example does not use the word',
  MISSING_COLLOCATIONS: 'No collocations',
  SELF_SYNONYM: 'Lists itself as a synonym',
  NON_ENGLISH_TEXT: 'Contains non-English text',
  VOCABULARY_NOT_IN_TEXT: 'A vocabulary word is not in the dialogue',
  EXPRESSION_NOT_IN_TEXT: 'A key expression is not in the dialogue',
  FEW_QUESTION_TYPES: 'Too few question types',
  MALFORMED_RESPONSE_TASK: 'A reply task is malformed',
  MALFORMED_ITEMS: 'Items do not match the headwords',
  NO_TYPICAL_ERRORS: 'No typical mistakes listed',
};

export function qualityText(code: string): string {
  return QUALITY_TEXT[code] ?? titleCase(code);
}
