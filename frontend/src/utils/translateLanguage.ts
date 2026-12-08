// Which language "Show in your language" uses. Pure (tested with node --test).

/** The account's explanation language when the translation panel supports it; otherwise the
 * old device-only choice (before Phase 7.2) if it is supported; otherwise none (ask). English
 * means "explain in English", so there is nothing to translate into. */
export function panelLanguage(explanation: string | null | undefined, legacy: string | null | undefined,
  supported: string[]): string | null {
  if (explanation && explanation !== 'en' && supported.includes(explanation)) return explanation;
  if (legacy && legacy !== 'en' && supported.includes(legacy)) return legacy;
  return null;
}
