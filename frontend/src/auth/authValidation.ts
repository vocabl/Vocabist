/**
 * Shared validation helpers for registration and login.
 * Pure, dependency-free module so Node 22 tests, Metro, and TypeScript all load it directly.
 * Limits match backend/server.py (RegisterBody / passwords.py) and src/auth/passwordReset.ts;
 * tests/first-impression-redesign.test.mjs verifies both modules stay identical.
 */
export const MIN_PASSWORD_LENGTH = 6;
/** bcrypt reads at most 72 bytes; the server rejects longer passwords. */
export const MAX_PASSWORD_BYTES = 72;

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

export function emailError(email: string): string | null {
  const e = email.trim();
  if (!e) return 'Enter your email address.';
  if (e.length > 320 || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(e)) return 'Enter a valid email address.';
  return null;
}

export type PasswordRequirement = {
  id: 'length' | 'maxBytes';
  label: string;
  met: boolean;
};

export function nameError(name: string): string | null {
  const n = name.trim();
  if (!n) return 'Enter your name.';
  if (n.length > 100) return 'Name is too long (maximum 100 characters).';
  return null;
}

export function loginPasswordError(password: string): string | null {
  if (!password) return 'Enter your password.';
  return null;
}

export function registerPasswordError(password: string): string | null {
  if (!password) return 'Create a password.';
  if (password.length < MIN_PASSWORD_LENGTH) return `Use at least ${MIN_PASSWORD_LENGTH} characters.`;
  if (utf8Length(password) > MAX_PASSWORD_BYTES) return 'Password is too long. Use a shorter one.';
  return null;
}

export function passwordRequirements(password: string): PasswordRequirement[] {
  return [
    {
      id: 'length',
      label: `At least ${MIN_PASSWORD_LENGTH} characters`,
      met: password.length >= MIN_PASSWORD_LENGTH,
    },
    {
      id: 'maxBytes',
      label: 'Up to 72 characters (fewer with symbols or emoji)',
      met: password.length > 0 && utf8Length(password) <= MAX_PASSWORD_BYTES,
    },
  ];
}

export function loginFormValid(email: string, password: string): boolean {
  return !emailError(email) && !loginPasswordError(password);
}

export function registerFormValid(name: string, email: string, password: string): boolean {
  return !nameError(name) && !emailError(email) && !registerPasswordError(password);
}

export function isEmailAlreadyRegistered(status?: number | null, message?: string | null): boolean {
  return status === 409 || /already registered|already exists/i.test(message ?? '');
}
