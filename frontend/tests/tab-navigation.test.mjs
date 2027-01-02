// PHASE 2 — bottom navigation (Home | Discover | Raman | Practice | Profile) and the
// Saved Words relocation into Profile. Plain Node, no network, no renderer: src/navigation.ts
// imports react-native, so it is read as source here, like the other structure tests do.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');
const nav = () => src('src/navigation.ts');
const layout = () => src('app/(tabs)/_layout.tsx');

/** The TABS literal, in declaration order: [{ name, label, icon, iconOutline, sf }, ...]. */
function tabs() {
  const s = nav();
  const block = s.slice(s.indexOf('export const TABS = ['), s.indexOf('] as const;'));
  return [...block.matchAll(/\{ name: '(\w+)', label: '([\w ]+)', icon: '([\w-]+)', iconOutline: '([\w-]+)', sf: '([\w.]+)' \}/g)]
    .map((m) => ({ name: m[1], label: m[2], icon: m[3], iconOutline: m[4], sf: m[5] }));
}

/** Routes under app/(tabs)/ that are registered but kept off the bar. */
function hiddenTabs() {
  const s = nav();
  const block = s.slice(s.indexOf('export const HIDDEN_TABS = ['));
  return [...block.slice(0, block.indexOf('] as const;')).matchAll(/\{ name: '(\w+)', label: '([\w ]+)' \}/g)]
    .map((m) => ({ name: m[1], label: m[2] }));
}

const centerIndex = () => Number(nav().match(/export const CENTER_TAB_INDEX = (\d+);/)[1]);

// ---- the five visible tabs, in order -------------------------------------------------

test('the tab bar has exactly five tabs in the order Home, Discover, Raman, Practice, Profile', () => {
  const t = tabs();
  assert.deepEqual(t.map((x) => x.name), ['home', 'discover', 'raman', 'practice', 'profile']);
  assert.deepEqual(t.map((x) => x.label), ['Home', 'Discover', 'Raman', 'Practice', 'Profile']);
  assert.equal(t.length, 5);
  // every visible tab has both icon states and an SF Symbol for the native iOS bar
  for (const x of t) assert.ok(x.icon && x.iconOutline && x.sf, x.name);
});

test('Raman is the centre tab (index 2, two tabs either side)', () => {
  const t = tabs();
  const i = centerIndex();
  assert.equal(i, 2);
  assert.equal(t[i].name, 'raman');
  assert.equal(t.slice(0, i).length, 2);
  assert.equal(t.slice(i + 1).length, 2);
  // the centre name is derived from TABS, so reordering TABS cannot silently move it
  assert.match(nav(), /export const CENTER_TAB_NAME: 'raman' = TABS\[CENTER_TAB_INDEX\]\.name;/);
});

test('Discover is a visible tab again: no href: null and no hidden trigger for it', () => {
  assert.ok(tabs().some((t) => t.name === 'discover'));
  assert.ok(!hiddenTabs().some((t) => t.name === 'discover'));
  assert.doesNotMatch(layout(), /name="discover"/);
});

// ---- saved: out of the bar, still routable -------------------------------------------

test('Saved is not a tab-bar button but stays a navigable route', () => {
  assert.ok(!tabs().some((t) => t.name === 'saved'), 'saved must not be in the tab bar');
  assert.deepEqual(hiddenTabs().map((t) => t.name), ['saved']);
  // the route file is still there, with its saved-word logic and API calls
  const saved = src('app/(tabs)/saved.tsx');
  assert.match(saved, /export default function/);
  assert.match(saved, /from '@\/src\/utils\/personalVocab'/);
  assert.match(saved, /api</);
  // TabName still covers saved, so tabHref('saved') keeps type-checking
  assert.match(nav(), /export type TabName = VisibleTabName \| HiddenTabName;/);
  assert.match(nav(), /export const tabHref = \(name: TabName\): Href => `\/\(tabs\)\/\$\{name\}` as Href;/);
});

test('the layout hides saved with the same mechanism PR #72 used for discover', () => {
  const s = layout();
  // classic JS bar: href: null keeps the screen registered but off the bar
  assert.match(s, /options=\{\{ href: null, title: t\.label \}\}/);
  // native iOS 26+ bar: a hidden trigger
  assert.match(s, /<NativeTabs\.Trigger key=\{t\.name\} name=\{t\.name\} hidden>/);
  // both are driven by HIDDEN_TABS, so there is exactly one list of off-bar routes
  assert.equal((s.match(/HIDDEN_TABS\.map/g) ?? []).length, 2);
});

test('every existing deep link to a (tabs) route still points at a registered route', () => {
  const registered = new Set([...tabs(), ...hiddenTabs()].map((t) => `/(tabs)/${t.name}`));
  for (const f of ['app/(tabs)/practice.tsx', 'app/raman.tsx', 'app/(tabs)/home.tsx', 'app/mission.tsx',
    'app/review.tsx', 'app/plan.tsx', 'app/progress.tsx', 'app/topic/[slug].tsx', 'app/word/[id].tsx',
    'app/connections/[id].tsx', 'src/components/raman/RamanCompanion.tsx']) {
    const s = src(f);
    for (const m of s.matchAll(/['"`](\/\(tabs\)\/[a-z]+)/g)) {
      assert.ok(registered.has(m[1]), `${f} links to ${m[1]}, which is not a registered tab route`);
    }
    for (const m of s.matchAll(/tabHref\('(\w+)'\)/g)) {
      assert.ok(registered.has(`/(tabs)/${m[1]}`), `${f} calls tabHref('${m[1]}'), which is not a registered tab route`);
    }
  }
});

// ---- the raised Raman centre button ---------------------------------------------------

test('Raman gets a circular raised centre button with a >= 44pt touch target', () => {
  const s = layout();
  assert.match(s, /function RamanCenterIcon/);
  assert.match(s, /tabBarIcon: center/);
  // round, brand-coloured, ringed and shadowed so it reads as raised off the bar
  assert.match(s, /borderRadius: CENTER \/ 2/);
  assert.match(s, /backgroundColor: colors\.brand/);
  assert.match(s, /borderColor: colors\.surfaceSecondary/);
  assert.match(s, /marginTop: -CENTER_LIFT/);
  assert.match(s, /\.\.\.shadow\.md/);
  assert.match(s, /color=\{colors\.onBrand\}/);
  // only theme tokens: no literal hex colours anywhere in the bar
  assert.doesNotMatch(s, /#[0-9a-fA-F]{3,8}\b/);
  const size = Number(s.match(/const CENTER = (\d+);/)[1]);
  const lift = Number(s.match(/const CENTER_LIFT = (\d+);/)[1]);
  assert.ok(size >= 44, `centre button is ${size}dp, below the 44pt minimum`);
  // whatever is lifted out of the bar is not hit-testable on Android, so at least a full
  // 44pt target has to remain inside it
  assert.ok(size - lift >= 44, `only ${size - lift}dp of the centre button stays inside the bar`);
  // the laid-out icon slot matches the lifted box, so it still fits the bar's content height
  assert.match(s, /tabBarIconStyle: \{ width: CENTER, height: CENTER - CENTER_LIFT, marginBottom: 0 \}/);
  const bar = Number(s.match(/const BAR = (\d+);/)[1]);
  const padTop = Number(s.match(/paddingTop: (\d+),/)[1]);
  assert.ok(size - lift <= bar - padTop, 'the centre button does not fit the bar content height');
});

test('the bar never clips the raised button and keeps the flanking tabs evenly spaced', () => {
  const s = layout();
  assert.match(s, /overflow: 'visible'/);
  assert.doesNotMatch(s, /overflow: 'hidden'/);
  // every item, centre included, is centred in its equal-width slot
  assert.match(s, /tabBarItemStyle: \{ alignSelf: 'center', paddingTop: 2 \}/);
  assert.match(s, /tabBarItemStyle: \{ alignSelf: 'center', paddingTop: 0 \}/);
});

test('only Raman uses the centre treatment; the other four keep the standard icon', () => {
  const s = layout();
  assert.match(s, /const center = t\.name === CENTER_TAB_NAME;/);
  assert.match(s, /tabBarLabel: \(\) => null/);
  assert.match(s, /Icon name=\{\(focused \? t\.icon : t\.iconOutline\) as never\} size=\{22\}/);
});

test('the native iOS 26+ bar keeps the same five tabs in the same order', () => {
  const s = layout();
  const native = s.slice(s.indexOf('if (usesNativeTabs)'), s.indexOf('return (\n    <Tabs'));
  assert.match(native, /TABS\.map\(\(t\) => \(/);
  assert.match(native, /<NativeTabs\.Trigger\.Icon sf=\{t\.sf as never\} \/>/);
  assert.match(native, /<NativeTabs\.Trigger\.Label>\{t\.label\}<\/NativeTabs\.Trigger\.Label>/);
  // no custom raised button on the native path
  assert.doesNotMatch(native, /RamanCenterIcon/);
});

// ---- accessibility --------------------------------------------------------------------

test('every tab keeps its accessibility label and tab-<name> test ID', () => {
  const s = layout();
  assert.match(s, /tabBarAccessibilityLabel: t\.label/);
  assert.match(s, /tabBarButtonTestID: `tab-\$\{t\.name\}`/);
  // both are set once, before the centre-specific overrides, so Raman keeps them too
  const opts = s.slice(s.indexOf('TABS.map((t) => {'));
  assert.ok(opts.indexOf('tabBarAccessibilityLabel') < opts.indexOf('...(center'), 'centre overrides must come after the shared options');
  assert.ok(opts.indexOf('tabBarButtonTestID') < opts.indexOf('...(center'));
});

// ---- safe areas -----------------------------------------------------------------------

test('the bar grows by the safe-area inset so it never sits under the system navigation', () => {
  const s = layout();
  assert.match(s, /from 'react-native-safe-area-context'/);
  assert.match(s, /const insets = useSafeAreaInsets\(\);/);
  assert.match(s, /const BAR = 56;/);
  assert.match(s, /height: BAR \+ insets\.bottom/);
  assert.match(s, /paddingBottom: insets\.bottom/);
});

// ---- Profile is the hub ----------------------------------------------------------------

test('Profile leads with Saved Words and groups the preference destinations', () => {
  const p = src('app/(tabs)/profile.tsx');
  assert.match(p, /testID="profile-saved-words"/);
  assert.match(p, /title="Saved Words"/);
  assert.match(p, /onPress=\{\(\) => router\.push\(tabHref\('saved'\)\)\}/);
  assert.match(p, /from '@\/src\/navigation'/);
  // Saved Words comes before the Settings group
  assert.ok(p.indexOf('testID="profile-saved-words"') < p.indexOf('testID="profile-settings"'));
  // the existing overview and destinations are untouched
  for (const id of ['profile-identity', 'profile-overview', 'profile-plan', 'profile-progress', 'profile-social', 'profile-settings']) {
    assert.match(p, new RegExp(`testID="${id}"`), id);
  }
});
