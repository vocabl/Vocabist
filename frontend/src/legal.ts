/**
 * Owner-supplied legal and support details. Nothing here is invented: every
 * value comes from a build-time variable and is null when not set, in which
 * case the app shows a clearly marked "not provided yet" line instead.
 *
 *   EXPO_PUBLIC_OPERATOR_NAME     legal name of the person/company operating Vocabist
 *   EXPO_PUBLIC_OPERATOR_ADDRESS  postal address for legal notices
 *   EXPO_PUBLIC_SUPPORT_EMAIL     support / privacy contact email
 *   EXPO_PUBLIC_PRIVACY_URL       public web copy of the privacy policy (stores require one)
 *   EXPO_PUBLIC_TERMS_URL         public web copy of the terms
 *   EXPO_PUBLIC_LEGAL_UPDATED     date the owner last reviewed these texts (YYYY-MM-DD)
 */
const v = (s: string | undefined) => (s && s.trim() ? s.trim() : null);

export const legal = {
  operator: v(process.env.EXPO_PUBLIC_OPERATOR_NAME),
  address: v(process.env.EXPO_PUBLIC_OPERATOR_ADDRESS),
  supportEmail: v(process.env.EXPO_PUBLIC_SUPPORT_EMAIL),
  privacyUrl: v(process.env.EXPO_PUBLIC_PRIVACY_URL),
  termsUrl: v(process.env.EXPO_PUBLIC_TERMS_URL),
  updated: v(process.env.EXPO_PUBLIC_LEGAL_UPDATED),
};

export const NOT_PROVIDED = 'Not provided yet';
