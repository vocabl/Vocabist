import type { NextConfig } from 'next';

// Static security headers for every response. The Content-Security-Policy carries a per-request
// nonce and is set in middleware.ts (lib/server/headers.ts cspFor), as is Cross-Origin-Opener-Policy
// (same-origin; same-origin-allow-popups only when Google sign-in is configured, coopFor).
export function securityHeaders(production: boolean): { key: string; value: string }[] {
  const h = [
    { key: 'X-Frame-Options', value: 'DENY' },
    { key: 'X-Content-Type-Options', value: 'nosniff' },
    { key: 'Referrer-Policy', value: 'no-referrer' },
    { key: 'Permissions-Policy', value: 'camera=(), microphone=(), geolocation=(), payment=(), usb=()' },
    { key: 'Cross-Origin-Resource-Policy', value: 'same-origin' },
    { key: 'X-Robots-Tag', value: 'noindex, nofollow' },
  ];
  if (production) h.push({ key: 'Strict-Transport-Security', value: 'max-age=63072000; includeSubDomains' });
  return h;
}

const nextConfig: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  async headers() {
    return [{ source: '/:path*', headers: securityHeaders(process.env.NODE_ENV === 'production') }];
  },
};

export default nextConfig;
