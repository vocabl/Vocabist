// Pure helpers for GET /capabilities. No React or network imports (tested with node --test).

export type CapabilityKey =
  | 'ai_coach' | 'ai_feedback' | 'translation' | 'generated_audio' | 'speaking_assessment'
  | 'semantic_search' | 'visual_capture_ai' | 'purchases' | 'google_sign_in' | 'password_reset_email';

export type Capabilities = Partial<Record<CapabilityKey, boolean>>;

/** True only when the server said the feature is off. Unknown (loading, offline, older server)
 * is not "unavailable": the feature stays usable and reports its own errors. */
export function isUnavailable(caps: Capabilities | null | undefined, key: CapabilityKey): boolean {
  return caps?.[key] === false;
}

/** What the learner sees instead of an AI feature that is not configured. */
export const UNAVAILABLE_TEXT: Partial<Record<CapabilityKey, string>> = {
  ai_coach: 'AI explanations are not available right now. The definition, examples and tips above are all checked content.',
  ai_feedback: 'AI feedback is not available right now, so you see the checks we can verify.',
  translation: 'Translation is not available right now.',
  visual_capture_ai: 'Reading words from photos is not available right now. You can paste text instead.',
  speaking_assessment: 'Automatic pronunciation scoring is not available yet. You can record yourself and play it back on this phone; no score is shown and nothing is sent.',
};
