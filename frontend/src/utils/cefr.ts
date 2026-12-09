/**
 * CEFR levels: the one list the app uses (the backend accepts exactly these: server.py source=level,
 * onboarding level). Names and one-line descriptions follow the Council of Europe's CEFR global
 * scale, shortened. Pure module, tested in tests/onboarding.test.mjs.
 */
export const CEFR_LEVELS = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2'] as const;
export type CefrLevel = (typeof CEFR_LEVELS)[number];

export const LEVEL_NAMES: Record<CefrLevel, string> = {
  A1: 'Beginner', A2: 'Elementary', B1: 'Intermediate', B2: 'Upper intermediate', C1: 'Advanced', C2: 'Proficient',
};

export const LEVEL_DESCRIPTIONS: Record<CefrLevel, string> = {
  A1: 'You understand and use familiar everyday words and very simple phrases.',
  A2: 'You handle simple, routine exchanges about familiar topics.',
  B1: 'You get by in most everyday situations and talk about familiar subjects.',
  B2: 'You talk with fluent speakers fairly easily and follow detailed texts.',
  C1: 'You use English flexibly for work and study and understand longer, demanding texts.',
  C2: 'You understand almost everything you hear or read, and express yourself precisely.',
};

/** "Not sure" starts at B1, as the app always has (the level adapts as the learner practises). */
export const DEFAULT_LEVEL: CefrLevel = 'B1';

export function isCefrLevel(x: unknown): x is CefrLevel {
  return typeof x === 'string' && (CEFR_LEVELS as readonly string[]).includes(x);
}
