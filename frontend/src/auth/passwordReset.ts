/**
 * Password-reset rules shared by the Forgot password and Reset password screens.
 * No React Native imports, so tests/password-reset.test.mjs can load it in Node.
 * The server enforces the same rules (backend/password_reset.py).
 */

export const MIN_PASSWORD_LENGTH = 6;
/** bcrypt reads at most 72 bytes; the server rejects longer passwords. */
export const MAX_PASSWORD_BYTES = 72;
/** Wait this long before offering "Resend" (the server also limits to 3 per 30 minutes). */
export const RESEND_COOLDOWN_S = 60;
/** How long an emailed link stays valid (server default PASSWORD_RESET_TTL_MINUTES). */
export const LINK_LIFETIME_MINUTES = 30;

export function utf8Length(s: string): number {
  let n = 0;
  for (const ch of s) {
    const c = ch.codePointAt(0) ?? 0;
    n += c < 0x80 ? 1 : c < 0x800 ? 2 : c < 0x10000 ? 3 : 4;
  }
  return n;
}

export function normalizeEmail(email: string): string {
  return email.trim().toLowerCase();
}

/** Returns an error message, or null when the address looks usable. */
export function emailError(email: string): string | null {
  const e = email.trim();
  if (!e) return 'Enter your email address.';
  if (e.length > 320 || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(e)) return 'Enter a valid email address.';
  return null;
}

export type PasswordErrors = { password: string | null; confirm: string | null };

export function newPasswordErrors(password: string, confirm: string): PasswordErrors {
  let p: string | null = null;
  if (!password) p = 'Enter a new password.';
  else if (password.length < MIN_PASSWORD_LENGTH) p = `Use at least ${MIN_PASSWORD_LENGTH} characters.`;
  else if (utf8Length(password) > MAX_PASSWORD_BYTES) p = 'That password is too long. Use a shorter one.';
  let c: string | null = null;
  if (!confirm) c = 'Type the new password again.';
  else if (confirm !== password) c = 'The passwords do not match.';
  return { password: p, confirm: c };
}

export function passwordFormValid(password: string, confirm: string): boolean {
  const e = newPasswordErrors(password, confirm);
  return !e.password && !e.confirm;
}

/**
 * The token from the route parameter. Expo Router can give a string or an array;
 * anything that is not a plausible URL-safe token is treated as missing.
 */
export function parseResetToken(param: string | string[] | undefined | null): string | null {
  const raw = Array.isArray(param) ? param[0] : param;
  if (!raw) return null;
  const t = raw.trim();
  return /^[A-Za-z0-9_-]{20,512}$/.test(t) ? t : null;
}

/** Seconds left before Resend is allowed (0 = allowed now). */
export function resendWait(sentAtMs: number | null, nowMs: number, cooldownS = RESEND_COOLDOWN_S): number {
  if (sentAtMs === null) return 0;
  return Math.max(0, Math.ceil((sentAtMs + cooldownS * 1000 - nowMs) / 1000));
}
