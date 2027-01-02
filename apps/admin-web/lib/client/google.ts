// Google Identity Services (GIS) for Google-only administrators: console sign-in and step-up.
// Loaded only when the server passes a client id (ADMIN_WEB_GOOGLE_CLIENT_ID), only on demand. The CSP allows it
// then (lib/server/headers.ts). The ID token goes straight to this site's BFF / the backend, which verify it;
// nothing here decides whether a token is acceptable.

export const GIS_SRC = 'https://accounts.google.com/gsi/client';

type Credential = { credential?: string; select_by?: string };
export type Gis = {
  accounts: {
    id: {
      initialize(o: Record<string, unknown>): void;
      renderButton(el: HTMLElement, o: Record<string, unknown>): void;
      cancel(): void;
      disableAutoSelect(): void;
    };
  };
};

declare global {
  interface Window { google?: Gis }
}

let loading: Promise<Gis> | null = null;

/** Loads GIS once (rejects after timeoutMs; a later call retries). */
export function loadGoogle(timeoutMs = 10000): Promise<Gis> {
  if (typeof window === 'undefined') return Promise.reject(new Error('no window'));
  if (window.google?.accounts?.id) return Promise.resolve(window.google);
  if (loading) return loading;
  loading = new Promise<Gis>((resolve, reject) => {
    const s = document.createElement('script');
    s.src = GIS_SRC;
    s.async = true;
    s.defer = true;
    const timer = setTimeout(() => { loading = null; reject(new Error('timeout')); }, timeoutMs);
    s.onload = () => {
      clearTimeout(timer);
      if (window.google?.accounts?.id) resolve(window.google);
      else { loading = null; reject(new Error('unavailable')); }
    };
    s.onerror = () => { clearTimeout(timer); loading = null; s.remove(); reject(new Error('blocked')); };
    document.head.appendChild(s);
  });
  return loading;
}

/** Tests only. */
export function resetGoogleLoader(): void {
  loading = null;
}

/** Renders Google's button into el. Each render is initialised with a fresh, single-use nonce; auth_time is
 *  requested as an essential claim (the backend requires a sign-in at most 10 minutes old for step-up). */
export async function renderGoogleButton(el: HTMLElement, o: {
  clientId: string; nonce: string; onCredential: (idToken: string) => void; text?: 'signin_with' | 'continue_with';
}): Promise<void> {
  const g = await loadGoogle();
  g.accounts.id.initialize({
    client_id: o.clientId,
    nonce: o.nonce,
    callback: (r: Credential) => { if (typeof r?.credential === 'string') o.onCredential(r.credential); },
    auto_select: false,
    cancel_on_tap_outside: true,
    context: 'signin',
    ux_mode: 'popup',
    itp_support: true,
    use_fedcm_for_button: true,
    essential_claims: 'auth_time',
  });
  el.replaceChildren();
  g.accounts.id.renderButton(el, { type: 'standard', theme: 'outline', size: 'large', shape: 'pill', text: o.text ?? 'continue_with', width: 280 });
}
