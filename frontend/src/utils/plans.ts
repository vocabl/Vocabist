/**
 * What Vocabist Pro actually adds, and whether it can be bought. Pure (no React Native), tested in
 * tests/plans.test.mjs against the backend's own limits (backend/server.py ENTITLEMENTS and the
 * hourly *_LIMIT tables).
 *
 * Rules:
 *   - Benefits name only differences the server enforces today. Nothing is promised that the
 *     backend does not do.
 *   - A plan can be bought only when the server reports a connected payment provider AND gives a
 *     price for it. Prices come only from the server, never from a fallback in the app.
 */

export type PlanLimits = {
  daily_new_words: number;
  ai_coach_per_day: number;
  locked_exams: string[];
  unlimited: boolean;
};

/** The Free plan's limits (backend/server.py, ENTITLEMENTS["free"]); used when describing Pro to a Pro user. */
export const FREE_LIMITS: PlanLimits = { daily_new_words: 8, ai_coach_per_day: 3, locked_exams: ['gre', 'gmat'], unlimited: false };

export type Benefit = { icon: string; title: string; detail: string };

const examList = (slugs: string[]) => slugs.map((s) => s.toUpperCase()).join(' and ');

export function proBenefits(free: PlanLimits = FREE_LIMITS): Benefit[] {
  const out: Benefit[] = [
    { icon: 'infinity', title: 'No daily limit on new words', detail: `Free: up to ${free.daily_new_words} new words a day.` },
    { icon: 'robot-happy-outline', title: 'No daily limit on AI Coach', detail: `Free: up to ${free.ai_coach_per_day} explanations a day.` },
  ];
  if (free.locked_exams.length) {
    out.push({ icon: 'trophy-outline', title: `${examList(free.locked_exams)} word lists`,
      detail: 'Not included in Free.' });
  }
  out.push({ icon: 'speedometer', title: 'Higher hourly limits for AI-checked practice',
    detail: 'Sentence feedback, translation, scenario replies and pronunciation checks.' });
  return out;
}

export type OfferPlan = { key: string; label: string; price: string; period: string };

const PLAN_LABEL: Record<string, string> = { annual: 'Yearly', monthly: 'Monthly' };

/** Purchasable plans, in display order; none (available: false) unless billing is really set up. */
export function purchaseOffer(ent: {
  provider_connected?: boolean;
  pricing?: Record<string, { price_display?: string | null; period?: string | null } | undefined>;
} | null | undefined): { available: boolean; plans: OfferPlan[] } {
  if (!ent?.provider_connected) return { available: false, plans: [] };
  const plans: OfferPlan[] = [];
  for (const key of ['annual', 'monthly']) {
    const p = ent.pricing?.[key];
    const price = typeof p?.price_display === 'string' ? p.price_display.trim() : '';
    if (price) plans.push({ key, label: PLAN_LABEL[key], price, period: p?.period || (key === 'annual' ? 'year' : 'month') });
  }
  return { available: plans.length > 0, plans };
}

/** One honest line for the Free plan, from the limits the server reports. */
export function freePlanLine(l: PlanLimits | null | undefined): string | null {
  if (!l) return null;
  if (l.unlimited) return 'No daily limits.';
  const exams = l.locked_exams.length ? ` ${examList(l.locked_exams)} word lists are not included.` : '';
  return `Up to ${l.daily_new_words} new words and ${l.ai_coach_per_day} AI Coach explanations a day.${exams}`;
}
