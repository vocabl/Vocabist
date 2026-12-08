/**
 * Owner-supplied legal and support details. Nothing here is invented: every value comes from a
 * build-time variable and is null when not set. Pure module (no React Native import), so
 * tests/legal.test.mjs checks it in Node.
 *
 *   EXPO_PUBLIC_OPERATOR_NAME     legal name of the person/company operating Vocabist
 *   EXPO_PUBLIC_OPERATOR_ADDRESS  postal address for legal notices
 *   EXPO_PUBLIC_SUPPORT_EMAIL     support / privacy contact email
 *   EXPO_PUBLIC_PRIVACY_URL       public web copy of the privacy policy (stores require one)
 *   EXPO_PUBLIC_TERMS_URL         public web copy of the terms
 *   EXPO_PUBLIC_LEGAL_UPDATED     date the owner (with legal review) approved these texts, YYYY-MM-DD
 *   EXPO_PUBLIC_MINIMUM_AGE       minimum age to use Vocabist, a whole number from 13 to 21
 *   EXPO_PUBLIC_GOVERNING_LAW     governing law and courts, e.g. "the laws of Ireland; courts of Dublin"
 *
 * Until every required value is set, the legal pages say once, at the top, that they are a
 * draft and which details are missing (see legalStatus). They never show placeholder lines.
 */
const v = (s: string | undefined) => (s && s.trim() ? s.trim() : null);

function age(s: string | undefined): number | null {
  const t = v(s);
  if (!t || !/^\d{2}$/.test(t)) return null;
  const n = Number(t);
  return n >= 13 && n <= 21 ? n : null;
}

function date(s: string | undefined): string | null {
  const t = v(s);
  return t && /^\d{4}-\d{2}-\d{2}$/.test(t) ? t : null;
}

export type LegalConfig = {
  operator: string | null;
  address: string | null;
  supportEmail: string | null;
  privacyUrl: string | null;
  termsUrl: string | null;
  updated: string | null;
  minimumAge: number | null;
  governingLaw: string | null;
};

export function readLegal(env: Record<string, string | undefined>): LegalConfig {
  return {
    operator: v(env.EXPO_PUBLIC_OPERATOR_NAME),
    address: v(env.EXPO_PUBLIC_OPERATOR_ADDRESS),
    supportEmail: v(env.EXPO_PUBLIC_SUPPORT_EMAIL),
    privacyUrl: v(env.EXPO_PUBLIC_PRIVACY_URL),
    termsUrl: v(env.EXPO_PUBLIC_TERMS_URL),
    updated: date(env.EXPO_PUBLIC_LEGAL_UPDATED),
    minimumAge: age(env.EXPO_PUBLIC_MINIMUM_AGE),
    governingLaw: v(env.EXPO_PUBLIC_GOVERNING_LAW),
  };
}

// process.env.EXPO_PUBLIC_* must be read by name: Expo inlines them at build time.
export const legal: LegalConfig = readLegal({
  EXPO_PUBLIC_OPERATOR_NAME: process.env.EXPO_PUBLIC_OPERATOR_NAME,
  EXPO_PUBLIC_OPERATOR_ADDRESS: process.env.EXPO_PUBLIC_OPERATOR_ADDRESS,
  EXPO_PUBLIC_SUPPORT_EMAIL: process.env.EXPO_PUBLIC_SUPPORT_EMAIL,
  EXPO_PUBLIC_PRIVACY_URL: process.env.EXPO_PUBLIC_PRIVACY_URL,
  EXPO_PUBLIC_TERMS_URL: process.env.EXPO_PUBLIC_TERMS_URL,
  EXPO_PUBLIC_LEGAL_UPDATED: process.env.EXPO_PUBLIC_LEGAL_UPDATED,
  EXPO_PUBLIC_MINIMUM_AGE: process.env.EXPO_PUBLIC_MINIMUM_AGE,
  EXPO_PUBLIC_GOVERNING_LAW: process.env.EXPO_PUBLIC_GOVERNING_LAW,
});

export type LegalPageKind = 'privacy' | 'terms';

/** What the owner still has to supply before a page can be published as final. */
export function legalStatus(l: LegalConfig, page: LegalPageKind): { final: boolean; missing: string[] } {
  const missing: string[] = [];
  if (!l.operator) missing.push('who operates Vocabist');
  if (!l.address) missing.push('a postal address');
  if (!l.supportEmail) missing.push('a contact email');
  if (page === 'privacy' && !l.minimumAge) missing.push('the minimum age');
  if (page === 'terms' && !l.governingLaw) missing.push('the governing law');
  if (!l.updated) missing.push('the date of the operator’s legal review');
  return { final: missing.length === 0, missing };
}

/** "a, b and c" */
export function listText(items: string[]): string {
  if (items.length <= 1) return items.join('');
  return `${items.slice(0, -1).join(', ')} and ${items[items.length - 1]}`;
}
