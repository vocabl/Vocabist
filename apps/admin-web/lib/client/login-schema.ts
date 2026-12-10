import { z } from 'zod';

export const loginSchema = z.object({
  email: z.string().trim().min(1, 'Enter your email address.').max(254).email('Enter a valid email address.'),
  password: z.string().min(1, 'Enter your password.').max(1024),
});

export type LoginValues = z.infer<typeof loginSchema>;

/** Text for /login?reason=… (fixed messages only; the parameter is never echoed). */
export function reasonText(reason: string | undefined): string | null {
  if (reason === 'expired') return 'Your session has ended. Sign in again.';
  if (reason === 'signed_out') return 'You have signed out.';
  return null;
}
