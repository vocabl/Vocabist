import type { Metadata, Viewport } from 'next';
import localFont from 'next/font/local';
import { headers } from 'next/headers';
import type { ReactNode } from 'react';
import { ToastProvider } from '@/components/ui/Toast';
import { THEME_BOOT } from '@/lib/client/theme';
import './globals.css';

// The brand fonts, self-hosted from the mobile app's licensed files (SIL OFL, see app/fonts/*-OFL.txt).
const display = localFont({
  src: [{ path: './fonts/CormorantGaramond-Regular.ttf', weight: '400' }, { path: './fonts/CormorantGaramond-SemiBold.ttf', weight: '600' }],
  variable: '--font-display', display: 'swap',
});
const sans = localFont({
  src: [{ path: './fonts/DMSans-Regular.ttf', weight: '400' }, { path: './fonts/DMSans-Medium.ttf', weight: '500' },
    { path: './fonts/DMSans-SemiBold.ttf', weight: '600' }],
  variable: '--font-sans', display: 'swap',
});

export const metadata: Metadata = {
  title: { default: 'Vocabist Admin', template: '%s · Vocabist Admin' },
  description: 'Administration for the Vocabist platform.',
  robots: { index: false, follow: false },
};

export const viewport: Viewport = {
  themeColor: [{ media: '(prefers-color-scheme: light)', color: '#F8F4EA' }, { media: '(prefers-color-scheme: dark)', color: '#0E1A2C' }],
};

export default async function RootLayout({ children }: { children: ReactNode }) {
  const nonce = (await headers()).get('x-nonce') ?? undefined;
  return (
    <html lang="en-GB" className={`${display.variable} ${sans.variable}`} suppressHydrationWarning>
      <head>
        <script nonce={nonce} dangerouslySetInnerHTML={{ __html: THEME_BOOT }} />
      </head>
      <body className="min-h-screen bg-surface font-sans text-ink">
        <ToastProvider>{children}</ToastProvider>
      </body>
    </html>
  );
}
