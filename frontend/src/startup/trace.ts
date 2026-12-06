import { createDiagState, createTrace } from '@/src/startup/startup';

/** App-wide startup trace. Phases appear in `adb logcat` as "[startup] +123ms phase {...}". */
export const trace = createTrace(Date.now, (line) => console.log(line));

/** Live values for the on-screen diagnostic (no secrets: secret-looking keys are refused). */
export const diag = createDiagState();

/** Build identifier inlined at bundle time by CI (EXPO_PUBLIC_BUILD_ID); 'dev' locally. */
export const BUILD_ID: string = (process.env.EXPO_PUBLIC_BUILD_ID as string | undefined) || 'dev';

/** Temporary always-visible diagnostic banner, enabled per build with EXPO_PUBLIC_STARTUP_DIAGNOSTICS=1. */
export const DIAGNOSTIC_BANNER: boolean = process.env.EXPO_PUBLIC_STARTUP_DIAGNOSTICS === '1';
