// Server-only configuration, validated once. Never imported by client components: no value here
// is sent to the browser (nothing is NEXT_PUBLIC_).

export type AdminConfig = {
  /** Backend origin, e.g. https://vocabist-api-staging.onrender.com (no trailing slash). */
  apiBase: string;
  /** Origins accepted for state-changing requests (this site's own origins). */
  allowedOrigins: ReadonlySet<string>;
  /** Secure + __Host- cookies (false only when every allowed origin is http://localhost). */
  secureCookies: boolean;
  sessionMaxAgeSeconds: number;
  timeoutMs: number;
  /** Google web OAuth client id for Google-only administrators (sign-in and step-up). null: Google is off.
   *  A public identifier, not a secret; it is also listed in the backend's GOOGLE_OAUTH_CLIENT_IDS. */
  googleClientId: string | null;
  cookies: { session: string; csrf: string; googleNonce: string };
};

export class ConfigError extends Error {}

type Env = Record<string, string | undefined>;

function isLocalHost(host: string): boolean {
  return host === 'localhost' || host === '127.0.0.1' || host === '[::1]';
}

function parseOrigin(raw: string, what: string): string {
  let u: URL;
  try {
    u = new URL(raw);
  } catch {
    throw new ConfigError(`${what} is not a valid URL`);
  }
  if (u.username || u.password) throw new ConfigError(`${what} must not contain credentials`);
  if (u.protocol !== 'https:' && !(u.protocol === 'http:' && isLocalHost(u.hostname))) {
    throw new ConfigError(`${what} must use https:// (http:// only for localhost)`);
  }
  if ((u.pathname !== '/' && u.pathname !== '') || u.search || u.hash) {
    throw new ConfigError(`${what} must be an origin only (no path, query or fragment)`);
  }
  return u.origin;
}

function intIn(raw: string | undefined, def: number, min: number, max: number, what: string): number {
  if (raw === undefined || raw.trim() === '') return def;
  if (!/^\d+$/.test(raw.trim())) throw new ConfigError(`${what} must be a whole number`);
  const n = Number(raw.trim());
  if (n < min || n > max) throw new ConfigError(`${what} must be between ${min} and ${max}`);
  return n;
}

export function loadConfig(env: Env = process.env): AdminConfig {
  const base = (env.VOCABIST_API_BASE_URL ?? '').trim().replace(/\/+$/, '');
  if (!base) throw new ConfigError('VOCABIST_API_BASE_URL is not set');
  const apiBase = parseOrigin(base, 'VOCABIST_API_BASE_URL');

  const origins = new Set<string>();
  for (const raw of (env.ADMIN_WEB_ORIGIN ?? '').split(',').map((s) => s.trim()).filter(Boolean)) {
    origins.add(parseOrigin(raw, 'ADMIN_WEB_ORIGIN'));
  }
  // On Vercel, this deployment's own hosts are always this site (set by the platform).
  for (const host of [env.VERCEL_PROJECT_PRODUCTION_URL, env.VERCEL_URL, env.VERCEL_BRANCH_URL]) {
    if (host && /^[a-z0-9.-]+$/i.test(host)) origins.add(`https://${host.toLowerCase()}`);
  }
  if (origins.size === 0) throw new ConfigError('ADMIN_WEB_ORIGIN is not set');

  const secureCookies = [...origins].some((o) => o.startsWith('https://'));
  const sessionMinutes = intIn(env.ADMIN_SESSION_MAX_AGE_MINUTES, 480, 15, 1440, 'ADMIN_SESSION_MAX_AGE_MINUTES');
  const timeoutMs = intIn(env.VOCABIST_API_TIMEOUT_MS, 15000, 2000, 60000, 'VOCABIST_API_TIMEOUT_MS');
  const gid = (env.ADMIN_WEB_GOOGLE_CLIENT_ID ?? '').trim();
  if (gid && !/^[0-9]{6,20}-[a-z0-9]{10,64}\.apps\.googleusercontent\.com$/.test(gid)) {
    throw new ConfigError('ADMIN_WEB_GOOGLE_CLIENT_ID must be a Google web client id (….apps.googleusercontent.com)');
  }
  return {
    apiBase,
    allowedOrigins: origins,
    secureCookies,
    sessionMaxAgeSeconds: sessionMinutes * 60,
    timeoutMs,
    googleClientId: gid || null,
    // __Host- cookies: Secure, Path=/, no Domain, so no other (sub)domain can set or read them.
    cookies: secureCookies
      ? { session: '__Host-vx_session', csrf: '__Host-vx_csrf', googleNonce: '__Host-vx_gnonce' }
      : { session: 'vx_session', csrf: 'vx_csrf', googleNonce: 'vx_gnonce' },
  };
}

let cached: AdminConfig | null = null;

/** The process configuration (cached). Throws ConfigError when the deployment is misconfigured. */
export function config(): AdminConfig {
  if (!cached) cached = loadConfig();
  return cached;
}
