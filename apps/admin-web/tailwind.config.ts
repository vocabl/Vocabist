import type { Config } from 'tailwindcss';

// Colours come from CSS variables (app/globals.css) so light and dark themes share one palette:
// midnight navy, warm ivory, muted gold and their pale blue-grey tints (frontend/src/theme.ts).
const v = (name: string) => `rgb(var(--${name}) / <alpha-value>)`;

const config: Config = {
  content: ['./app/**/*.{ts,tsx}', './components/**/*.{ts,tsx}', './hooks/**/*.{ts,tsx}', './lib/**/*.{ts,tsx}'],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        surface: v('surface'),
        'surface-2': v('surface-2'),
        'surface-3': v('surface-3'),
        ink: v('ink'),
        'ink-2': v('ink-2'),
        muted: v('muted'),
        brand: v('brand'),
        'on-brand': v('on-brand'),
        'brand-soft': v('brand-soft'),
        accent: v('accent'),
        'on-accent': v('on-accent'),
        border: v('border'),
        'border-strong': v('border-strong'),
        success: v('success'),
        'success-soft': v('success-soft'),
        warning: v('warning'),
        'warning-soft': v('warning-soft'),
        'on-warning-soft': v('on-warning-soft'),
        danger: v('danger'),
        'danger-soft': v('danger-soft'),
        'on-danger-soft': v('on-danger-soft'),
        sidebar: v('sidebar'),
        'on-sidebar': v('on-sidebar'),
      },
      fontFamily: {
        display: ['var(--font-display)', 'Georgia', 'serif'],
        sans: ['var(--font-sans)', 'system-ui', 'sans-serif'],
      },
      borderRadius: { xl: '0.875rem', '2xl': '1.125rem' },
      boxShadow: { card: '0 1px 2px rgb(11 37 69 / 0.06), 0 1px 1px rgb(11 37 69 / 0.04)' },
    },
  },
  plugins: [],
};

export default config;
