// Earliest-render and second-launch navigation tests (plain Node, no network).
// React components are not rendered here (no renderer in this project); the decision
// logic is tested directly and the root layout's structure is checked from source.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  ROUTE_HOME,
  ROUTE_WELCOME,
  bootstrapSession,
  createDiagState,
  isLanded,
  isStalled,
  navTarget,
} from '../src/startup/startup.ts';

const LIMITS = { bootingMs: 45_000, readyMs: 8_000 };
const HOME_USER = { onboarded: true };
const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

// ---- Root layout structure (the "navigator before first navigation" requirement) ----------

/** Body of a top-level function, by brace matching. */
function fnBody(code, signature) {
  const start = code.indexOf(signature);
  assert.ok(start >= 0, `missing ${signature}`);
  let i = code.indexOf('{', code.indexOf(')', start));
  let depth = 0;
  for (let j = i; j < code.length; j++) {
    if (code[j] === '{') depth++;
    else if (code[j] === '}' && --depth === 0) return code.slice(i, j + 1);
  }
  throw new Error('unbalanced');
}

test('RootLayout never renders nothing (no `return null` while fonts or auth load)', () => {
  const body = fnBody(src('app/_layout.tsx'), 'export default function RootLayout');
  assert.ok(!/return null/.test(body), 'RootLayout must render on its first render');
});

test('RootNav renders the Stack unconditionally: no early return before the navigator', () => {
  const body = fnBody(src('app/_layout.tsx'), 'function RootNav(');
  const returns = body.match(/^\s{2}return\b/gm) ?? [];
  assert.equal(returns.length, 1, 'RootNav must have exactly one top-level return');
  assert.ok(!/if \(status === 'booting'\) return/.test(body));
  assert.ok(!/if \(status === 'unreachable'\) return/.test(body));
  assert.match(body, /<Stack[\s>]/);
});

test('startup navigation waits for the root navigator', () => {
  const body = fnBody(src('app/_layout.tsx'), 'function RootNav(');
  assert.match(body, /useRootNavigationState\(\)/);
  assert.match(body, /navTarget\(status, user, first, navReady(, second)?\)/);
});

test('the root placeholder does not navigate by itself (one owner of startup navigation)', () => {
  const index = src('app/index.tsx');
  assert.ok(!/Redirect|router\.(replace|push)/.test(index));
});

test('splash screen is released on the first React mount, not after fonts or auth', () => {
  const body = fnBody(src('app/_layout.tsx'), 'export default function RootLayout');
  assert.match(body, /trace\.mark\('react\.root\.mounted'\);\s*\/\/[^\n]*\n\s*splash\.release\(\);/);
});

test('diagnostic banner sits outside the error boundary and uses no custom fonts/theme', () => {
  const layout = src('app/_layout.tsx');
  assert.ok(layout.lastIndexOf('<DiagnosticBanner />') > layout.lastIndexOf('</ErrorBoundary>'));
  const diag = src('src/startup/StartupDiagnostics.tsx');
  const imports = diag.split('\n').filter((l) => /^import /.test(l)).join('\n');
  assert.ok(!/@\/src\/theme|AppText|AuthContext|expo-router|storage|expo-font|api\/client/.test(imports), imports);
  assert.ok(!/PlusJakarta|fontFamily: '(?!monospace)/.test(diag));
  assert.match(diag, /VOCABIST DIAGNOSTIC/);
});

// ---- Navigation gating ----------------------------------------------------------------

test('no navigation is attempted before the navigator is ready', () => {
  assert.equal(navTarget('ready', HOME_USER, undefined, false), null);
  assert.equal(navTarget('ready', null, undefined, false), null);
});

test('once the navigator is ready the same decision is made (second launch -> Home)', () => {
  assert.equal(navTarget('ready', HOME_USER, undefined, true), ROUTE_HOME);
  assert.equal(navTarget('ready', null, undefined, true), ROUTE_WELCOME);
  assert.equal(navTarget('booting', HOME_USER, undefined, true), null);
});

/**
 * Model of the guard effect: it re-runs whenever (status, user, segment, navReady) change.
 * Simulates a second launch where the navigator becomes ready only AFTER the session is
 * known. The previous code navigated once, on the status change, and never again.
 */
function simulateGuard(events) {
  let state = { status: 'booting', user: null, first: undefined, navReady: false };
  const navigations = [];
  for (const ev of events) {
    state = { ...state, ...ev };
    const to = navTarget(state.status, state.user, state.first, state.navReady);
    if (to) {
      navigations.push(to);
      state.first = to === ROUTE_HOME ? '(tabs)' : '(auth)'; // router applied it
    }
  }
  return { state, navigations };
}

test('second launch: session ready before navigator -> navigates once the navigator is ready', () => {
  const r = simulateGuard([{ status: 'ready', user: HOME_USER }, { navReady: true }]);
  assert.deepEqual(r.navigations, [ROUTE_HOME]);
  assert.equal(r.state.first, '(tabs)');
});

test('second launch: navigator ready before session -> navigates when the session is known', () => {
  const r = simulateGuard([{ navReady: true }, { status: 'ready', user: HOME_USER }]);
  assert.deepEqual(r.navigations, [ROUTE_HOME]);
});

test('first launch (no token): Welcome in both orders, exactly one navigation', () => {
  assert.deepEqual(simulateGuard([{ status: 'ready' }, { navReady: true }]).navigations, [ROUTE_WELCOME]);
  assert.deepEqual(simulateGuard([{ navReady: true }, { status: 'ready' }]).navigations, [ROUTE_WELCOME]);
});

// ---- Landing and stall detection ---------------------------------------------------------

test('landed only when the session is known and the URL has left "/"', () => {
  assert.equal(isLanded('ready', '/home'), true);
  assert.equal(isLanded('ready', '/welcome'), true);
  assert.equal(isLanded('ready', '/'), false);
  assert.equal(isLanded('ready', ''), false);
  assert.equal(isLanded('ready', null), false);
  assert.equal(isLanded('booting', '/home'), false);
});

test('stall: ready but stuck on "/" shows diagnostics after 8 s', () => {
  assert.equal(isStalled(7_999, 'ready', false, LIMITS), false);
  assert.equal(isStalled(8_000, 'ready', false, LIMITS), true);
});

test('stall: booting gets the longer limit (two /auth/me attempts fit inside it)', () => {
  assert.equal(isStalled(40_000, 'booting', false, LIMITS), false);
  assert.equal(isStalled(45_000, 'booting', false, LIMITS), true);
  // bootstrap worst case with production limits: 5 s storage x2 + 2 x 17 s + 1.5 s = 45.5 s,
  // and the AuthContext ceiling is 60 s; the stall panel offers Retry in that window.
});

test('stall: never shown once landed or on the connection-error screen', () => {
  assert.equal(isStalled(10 ** 9, 'ready', true, LIMITS), false);
  assert.equal(isStalled(10 ** 9, 'unreachable', false, LIMITS), false);
});

test('every unlanded non-error state eventually shows the stall panel (no silent spinner)', () => {
  for (const status of ['booting', 'ready']) {
    assert.equal(isStalled(60_000, status, false, LIMITS), true, status);
  }
});

// ---- Diagnostic state -------------------------------------------------------------

test('diag state refuses secret-looking keys and truncates values', () => {
  const d = createDiagState();
  d.set('status', 'ready');
  d.set('sessionToken', 'SECRET');
  d.set('authorization', 'Bearer SECRET');
  d.set('pathname', 'x'.repeat(200));
  d.set('navReady', false);
  d.set('segment', undefined);
  const s = d.snapshot();
  assert.equal(s.status, 'ready');
  assert.equal(s.navReady, 'false');
  assert.equal(s.segment, '-');
  assert.equal(s.pathname.length, 80);
  assert.ok(!JSON.stringify(s).includes('SECRET'));
});

// ---- Second launch end to end (logic) ---------------------------------------------------

test('second launch end to end: restore, wait for navigator, go Home, land, no stall', async () => {
  const token = 'persisted';
  const r = await bootstrapSession({
    initServer: async () => {},
    isConfigured: () => true,
    loadToken: async () => token,
    fetchMe: async () => HOME_USER,
    clearToken: async () => {},
    sleep: async () => {},
    log: () => {},
  });
  assert.equal(r.kind, 'signed-in');
  const g = simulateGuard([{ status: 'ready', user: r.user }, { navReady: true }]);
  assert.deepEqual(g.navigations, [ROUTE_HOME]);
  assert.equal(isLanded('ready', '/home'), true);
  assert.equal(isStalled(60_000, 'ready', true, LIMITS), false);
});
