import { dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { FlatCompat } from '@eslint/eslintrc';

const compat = new FlatCompat({ baseDirectory: dirname(fileURLToPath(import.meta.url)) });

const config = [
  { ignores: ['.next/**', 'node_modules/**', 'next-env.d.ts'] },
  ...compat.extends('next/core-web-vitals', 'next/typescript'),
  {
    rules: {
      // the session token must never reach browser storage
      'no-restricted-globals': ['error', { name: 'localStorage', message: 'Use lib/client/theme.ts only (theme preference).' }],
    },
  },
  { files: ['lib/client/theme.ts', 'components/ThemeScript.tsx'], rules: { 'no-restricted-globals': 'off' } },
];

export default config;
