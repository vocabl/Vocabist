// Global scroll reset: every screen starts at offset 0 whenever it is entered or re-entered,
// and nothing resets while the user stays on a screen. The real rules (src/utils/scrollReset.ts)
// run against a small navigator that emits focus / blur / tabPress the way React Navigation's
// bottom tabs and native stack do, and fake ScrollView / FlatList / SectionList objects.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { attachScrollReset, keyChanged, scrollToStart } from '../src/utils/scrollReset.ts';

// ---------------------------------------------------------------- fakes

function scrollView(name = 'scroll') {
  const s = { name, y: 0, x: 0, resets: [], scrollTo({ x = 0, y = 0, animated }) { s.x = x; s.y = y; s.resets.push(animated); } };
  return s;
}
function flatList(name = 'list') {
  const s = { name, y: 0, resets: [], scrollToOffset({ offset, animated }) { s.y = offset; s.resets.push(animated); } };
  return s;
}
function sectionList(name = 'sections') {
  const inner = scrollView(`${name}.inner`);
  return { name, inner, getScrollResponder: () => inner, get y() { return inner.y; }, set y(v) { inner.y = v; }, get resets() { return inner.resets; } };
}

class Route {
  constructor(name, type) { this.name = name; this.type = type; this.focused = false; this.listeners = {}; this.mounted = []; }
  nav() {
    return {
      addListener: (t, cb) => { (this.listeners[t] ??= new Set()).add(cb); return () => this.listeners[t].delete(cb); },
      isFocused: () => this.focused,
      getState: () => ({ type: this.type }),
    };
  }
  emit(t) { for (const cb of [...(this.listeners[t] ?? [])]) cb(); }
  listenerCount() { return Object.values(this.listeners).reduce((n, s) => n + s.size, 0); }
  /** Mount a scrollable on this screen, as <ScrollView> / <FlatList> / ... from Scrollable.tsx does. */
  mount(node) {
    const ref = { current: node };
    const unsub = attachScrollReset(this.nav(), () => ref.current);
    const m = { node, ref, unsub };
    this.mounted.push(m);
    return node;
  }
  unmountAll() { for (const m of this.mounted) m.unsub(); this.mounted = []; }
  get nodes() { return this.mounted.map((m) => m.node); }
}

const TAB_NAMES = ['home', 'discover', 'practice', 'saved', 'profile'];

/** Bottom tabs inside a root stack; stack screens and modals are pushed over the tabs. */
class App {
  constructor() {
    this.tabs = new Map(TAB_NAMES.map((n) => [n, new Route(n, 'tab')]));
    this.active = 'home';
    this.stack = [];          // routes pushed over the tab navigator
    this.tabs.get('home').focused = true;
    // tabs are lazy: a tab's screen mounts on first visit and then stays mounted
    this.visited = new Set(['home']);
  }
  current() { return this.stack.length ? this.stack[this.stack.length - 1] : this.tabs.get(this.active); }
  _move(prev, next) {
    if (prev === next) return;
    prev.focused = false; prev.emit('blur');
    next.focused = true; next.emit('focus');
  }
  pressTab(name) {
    assert.equal(this.stack.length, 0, 'the tab bar is only visible on tab screens');
    const target = this.tabs.get(name);
    target.emit('tabPress');                 // emitted before the switch (React Navigation order)
    if (name !== this.active) {
      const prev = this.current();
      this.active = name;
      this.visited.add(name);
      this._move(prev, target);
    }
  }
  push(name, type = 'stack') {
    const prev = this.current();
    const r = new Route(name, type);         // a pushed screen is a new instance
    this.stack.push(r);
    prev.focused = false; prev.emit('blur');
    r.focused = true; r.emit('focus');
    return r;
  }
  back() {
    const r = this.stack.pop();
    r.focused = false; r.emit('blur'); r.unmountAll();
    const now = this.current();
    now.focused = true; now.emit('focus');
  }
  /** router.navigate to a tab from a stack screen ("Back to Home", "Open Practice"). */
  navigateToTab(name) {
    while (this.stack.length) {
      const r = this.stack.pop();
      r.focused = false; r.emit('blur'); r.unmountAll();
    }
    const prev = this.tabs.get(this.active);
    this.active = name;
    const target = this.tabs.get(name);
    prev.focused = false; prev.emit('blur');
    target.focused = true; target.emit('focus');
  }
}

/** Each tab's screen: Screen.tsx's ScrollView, Discover's FlatList with a horizontal chip row. */
function appWithScreens() {
  const app = new App();
  const s = {
    home: app.tabs.get('home').mount(scrollView('home')),
    homeRail: app.tabs.get('home').mount(scrollView('home.rail')),          // horizontal rail
    discover: app.tabs.get('discover').mount(flatList('discover')),
    discoverChips: app.tabs.get('discover').mount(scrollView('discover.chips')),
    practice: app.tabs.get('practice').mount(scrollView('practice')),
    saved: app.tabs.get('saved').mount(flatList('saved')),
    profile: app.tabs.get('profile').mount(scrollView('profile')),
  };
  return { app, s };
}

// ---------------------------------------------------------------- required scenarios

test('Home -> Profile -> Home: both start at the top', () => {
  const { app, s } = appWithScreens();
  s.home.y = 1400;
  app.pressTab('profile');
  assert.equal(s.profile.y, 0);
  s.profile.y = 600;
  app.pressTab('home');
  assert.equal(s.home.y, 0);
  assert.equal(s.profile.y, 0);
});

test('Home -> Discover -> Home: list and chip row reset, the old offsets never come back', () => {
  const { app, s } = appWithScreens();
  s.home.y = 900; s.homeRail.x = 0; s.homeRail.y = 0;
  app.pressTab('discover');
  s.discover.y = 2200; s.discoverChips.x = 300;
  app.pressTab('home');
  assert.equal(s.home.y, 0);
  app.pressTab('discover');
  assert.equal(s.discover.y, 0);
  assert.equal(s.discoverChips.x, 0);
});

test('Practice -> Read -> Practice (Read pushed from Practice, then back)', () => {
  const { app, s } = appWithScreens();
  app.pressTab('practice');
  s.practice.y = 750;
  const read = app.push('read');
  const article = read.mount(scrollView('read'));
  assert.equal(s.practice.y, 0, 'reset while covered, so going back never shows the old offset');
  assert.equal(article.y, 0);
  article.y = 3000;
  app.back();
  assert.equal(s.practice.y, 0);
  assert.equal(read.listenerCount(), 0, 'the popped screen left no listener behind');
});

test('scroll to the bottom -> switch tab -> return: top', () => {
  const { app, s } = appWithScreens();
  app.pressTab('saved');
  s.saved.y = 99999;
  app.pressTab('practice');
  app.pressTab('saved');
  assert.equal(s.saved.y, 0);
});

test('scroll down -> tap the selected tab again: animated scroll to the top', () => {
  const { app, s } = appWithScreens();
  s.home.y = 1200;
  const before = s.home.resets.length;
  app.pressTab('home');
  assert.equal(s.home.y, 0);
  assert.deepEqual(s.home.resets.slice(before), [true], 'one animated reset, nothing else');
  assert.equal(app.active, 'home');
});

test('pressing another tab does not animate the destination (its focus reset is instant)', () => {
  const { app, s } = appWithScreens();
  s.profile.y = 500;                         // left scrolled earlier (e.g. before this fix)
  app.pressTab('profile');
  assert.equal(s.profile.y, 0);
  assert.ok(s.profile.resets.every((a) => a === false));
});

test('internal links and reopening: word page from Discover, back, the same word again, Back to Home', () => {
  const { app, s } = appWithScreens();
  app.pressTab('discover');
  s.discover.y = 1800;
  const w1 = app.push('word/abate');
  const word1 = w1.mount(scrollView('word'));
  word1.y = 1200;
  const c = app.push('connections/abate');   // link inside the word page
  const conn = c.mount(scrollView('connections'));
  assert.equal(word1.y, 0);
  assert.equal(conn.y, 0);
  conn.y = 400;
  app.back();                                // back to the word page
  assert.equal(word1.y, 0);
  app.back();                                // back to Discover
  assert.equal(s.discover.y, 0);
  const w2 = app.push('word/abate');         // reopened: a new instance, at the top
  assert.equal(w2.mount(scrollView('word')).y, 0);
  s.discover.y = 0;
  app.navigateToTab('home');                 // "Back to Home" shortcut from a stack screen
  assert.equal(s.home.y, 0);
});

test('Profile menu -> Preferences -> back, and Profile -> Settings sub-pages', () => {
  const { app, s } = appWithScreens();
  app.pressTab('profile');
  s.profile.y = 700;
  const prefs = app.push('preferences');
  const p = prefs.mount(scrollView('preferences'));
  p.y = 900;
  const legal = app.push('legal/privacy');
  assert.equal(p.y, 0);
  assert.equal(legal.mount(scrollView('privacy')).y, 0);
  app.back(); app.back();
  assert.equal(s.profile.y, 0);
});

test('nested scrollables (vertical list, horizontal rail, section list) all start at the top', () => {
  const app = new App();
  const topic = app.push('topic/work');
  const list = topic.mount(flatList('topic'));
  const rail = topic.mount(scrollView('topic.rail'));
  const picker = topic.mount(sectionList('topic.picker'));
  list.y = 800; rail.x = 240; picker.y = 300;
  app.push('word/x');
  assert.equal(list.y, 0);
  assert.equal(rail.x, 0);
  assert.equal(picker.y, 0);
});

test('modal screens: covered screen resets; the modal starts at the top every time it opens', () => {
  const { app, s } = appWithScreens();
  app.pressTab('practice');
  s.practice.y = 640;
  const session = app.push('session', 'stack');       // presentation: fullScreenModal
  const q = session.mount(scrollView('session'));
  assert.equal(s.practice.y, 0);
  q.y = 500;
  app.back();
  assert.equal(s.practice.y, 0);
  const again = app.push('session', 'stack');
  assert.equal(again.mount(scrollView('session')).y, 0);
});

test('in-screen sheets (React Native <Modal>) on a screen: reset when the screen is left', () => {
  const app = new App();
  const read = app.push('read/a1');
  const body = read.mount(scrollView('read.body'));
  const sheet = read.mount(sectionList('read.sheet'));  // SearchPicker / lookup sheet content
  body.y = 1000; sheet.y = 200;
  app.push('word/x');
  assert.equal(body.y, 0);
  assert.equal(sheet.y, 0);
});

test('rapid repeated tab switching: always at the top, no duplicate or leaked listeners', () => {
  const { app, s } = appWithScreens();
  const counts = TAB_NAMES.map((n) => app.tabs.get(n).listenerCount());
  let seed = 7;
  for (let i = 0; i < 500; i++) {
    seed = (seed * 48271) % 2147483647;
    const name = TAB_NAMES[seed % TAB_NAMES.length];
    app.current().nodes.forEach((n) => { n.y = 123 + i; });   // the user scrolls a little each time
    app.pressTab(name);
    for (const n of app.current().nodes) assert.equal(n.y, 0, `${name} after ${i} presses`);
  }
  assert.deepEqual(TAB_NAMES.map((n) => app.tabs.get(n).listenerCount()), counts);
  assert.ok(s.home.resets.length > 0);
});

test('asynchronously loaded content: no node yet is harmless; loaded content starts at the top', () => {
  const app = new App();
  const ref = { current: null };
  const route = app.push('paths');
  attachScrollReset(route.nav(), () => ref.current);
  app.push('paths/p1');                     // left before the list rendered
  app.back();                               // focus with no node: no crash
  ref.current = flatList('paths');          // data arrives, list renders at 0
  assert.equal(ref.current.y, 0);
  ref.current.y = 450;                      // user scrolls the loaded list
  app.push('paths/p2');
  assert.equal(ref.current.y, 0);
});

test('a refetch while the user stays on the screen does not move the list', () => {
  const { s } = appWithScreens();
  s.home.y = 900;
  // a re-render or new data is not a navigation event: nothing is emitted
  assert.equal(s.home.y, 900);
  assert.equal(s.home.resets.length, 0);
});

test('normal scrolling without navigation is untouched', () => {
  const { app, s } = appWithScreens();
  for (let y = 0; y <= 5000; y += 250) s.home.y = y;
  assert.equal(s.home.y, 5000);
  assert.equal(s.home.resets.length, 0);
  assert.equal(app.active, 'home');
});

test('stack screens do not listen for tab presses; unmounted scrollables are unsubscribed', () => {
  const app = new App();
  const word = app.push('word/x');
  word.mount(scrollView('word'));
  assert.equal(word.listeners.tabPress, undefined);
  assert.equal(word.listenerCount(), 2);                 // blur + focus only
  word.unmountAll();
  assert.equal(word.listenerCount(), 0);
  const home = app.tabs.get('home');
  home.mount(scrollView('home'));
  assert.equal(home.listenerCount(), 3);                 // blur + focus + tabPress
});

test('content that changes in place resets on a new key only (step, question, filter)', () => {
  // the hook keeps the previous key in a ref and resets the scrollable when keyChanged() is true
  const node = scrollView('session');
  let last = null;
  const render = (key) => {
    const changed = keyChanged(last, key);
    last = { value: key };
    if (changed) scrollToStart(node, false);
    return changed;
  };
  node.y = 300;
  assert.equal(render('0:teach'), false);    // first render: no reset
  assert.equal(node.y, 300);
  assert.equal(render('0:teach'), false);    // re-render with the same key: no reset
  assert.equal(node.y, 300);
  assert.equal(render('0:question'), true);  // next phase
  assert.equal(node.y, 0);
  node.y = 120;
  assert.equal(render('1:teach'), true);     // next question
  assert.equal(node.y, 0);
  assert.equal(render(undefined), true);     // a key removed counts as a change
  assert.equal(keyChanged(null, undefined), false);
});

test('scrollToStart drives every scrollable type and ignores anything else', () => {
  const sv = scrollView(); sv.y = 10; sv.x = 5;
  const fl = flatList(); fl.y = 10;
  const sl = sectionList(); sl.y = 10;
  assert.equal(scrollToStart(sv, false), true); assert.equal(sv.y, 0); assert.equal(sv.x, 0);
  assert.equal(scrollToStart(fl, true), true); assert.equal(fl.y, 0); assert.deepEqual(fl.resets, [true]);
  assert.equal(scrollToStart(sl, false), true); assert.equal(sl.y, 0);
  assert.equal(scrollToStart(null, false), false);
  assert.equal(scrollToStart({}, false), false);
  assert.doesNotThrow(() => attachScrollReset(null, () => sv)());
});

// ---------------------------------------------------------------- whole-app coverage

const root = new URL('../', import.meta.url).pathname;
const read = (p) => readFileSync(join(root, p), 'utf8');
function files(dir) {
  const out = [];
  for (const e of readdirSync(join(root, dir), { withFileTypes: true })) {
    const p = join(dir, e.name);
    if (e.isDirectory()) out.push(...files(p));
    else if (/\.tsx?$/.test(e.name)) out.push(p);
  }
  return out;
}
// Outside every navigator (root overlay shown before navigation exists), so it cannot follow
// navigation events; it is a diagnostics panel, not a screen.
const EXEMPT = new Set(['src/components/Scrollable.tsx', 'src/startup/StartupDiagnostics.tsx']);

test('no screen or component uses a scrollable that bypasses the reset', () => {
  const offenders = [];
  for (const f of [...files('app'), ...files('src')]) {
    if (EXEMPT.has(f)) continue;
    const s = read(f);
    for (const m of s.matchAll(/import\s*\{([^}]*)\}\s*from\s*'(react-native|react-native-keyboard-controller|react-native-gesture-handler|react-native-reanimated)'/g)) {
      const names = m[1].split(',').map((x) => x.trim().replace(/^type\s+/, ''));
      for (const n of ['ScrollView', 'FlatList', 'SectionList', 'KeyboardAwareScrollView', 'VirtualizedList']) {
        if (names.includes(n)) offenders.push(`${f}: ${n} from ${m[2]}`);
      }
    }
    if (/Animated\.(ScrollView|FlatList)|FlashList/.test(s)) offenders.push(`${f}: Animated/Flash list`);
    if (/<(ScrollView|FlatList|SectionList|KeyboardAwareScrollView)\b/.test(s)
        && !/from '@\/src\/components\/Scrollable'|from '\.\/Scrollable'/.test(s)) offenders.push(`${f}: scrollable JSX without Scrollable import`);
  }
  assert.deepEqual(offenders, []);
});

test('every route is covered: it renders a reset scrollable, the shared Screen, or does not scroll', () => {
  const NO_SCROLL = new Set([
    'app/index.tsx', 'app/(auth)/welcome.tsx', 'app/(tabs)/_layout.tsx', 'app/(auth)/_layout.tsx',
    'app/admin/_layout.tsx', 'app/_layout.tsx',
  ]);
  // A route that is only a re-export (app/(tabs)/raman.tsx -> app/raman.tsx) is covered by
  // whatever it re-exports, so follow the link instead of exempting the file.
  const reExportTarget = (f, s) => {
    const m = s.trim().match(/^export \{ default \} from '(\.[^']+)';$/);
    if (!m) return null;
    const dir = f.slice(0, f.lastIndexOf('/'));
    const parts = `${dir}/${m[1]}`.split('/');
    const out = [];
    for (const p of parts) {
      if (p === '.' || p === '') continue;
      if (p === '..') out.pop();
      else out.push(p);
    }
    return `${out.join('/')}.tsx`;
  };
  const uncovered = [];
  for (const f of files('app')) {
    if (NO_SCROLL.has(f)) continue;
    let s = read(f);
    const target = reExportTarget(f, s);
    if (target) s = read(target);
    // shared page components that render <Screen> (LegalPage) count as covered
    const PAGES = ['LegalPage'];
    const covered = /from '@\/src\/components\/Scrollable'/.test(s) || /<Screen\b/.test(s)
      || PAGES.some((c) => new RegExp(`<${c}\\b`).test(s) && /<Screen\b/.test(read(`src/components/${c}.tsx`)));
    if (!covered) uncovered.push(f);
  }
  assert.deepEqual(uncovered, [], 'a route neither scrolls through Scrollable nor uses <Screen>');
  assert.match(read('src/components/Screen.tsx'), /from '@\/src\/components\/Scrollable'/);
});

test('in-place content changes are keyed: onboarding steps, practice questions, review filters', () => {
  assert.match(read('app/(auth)/get-started.tsx'), /<ScrollView resetKey=\{step\}/);
  assert.match(read('app/onboarding.tsx'), /<ScrollView resetKey=\{step\}/);
  assert.match(read('app/account-delete.tsx'), /resetKey=\{step\}/);
  assert.match(read('app/session.tsx'), /resetKey=\{`\$\{index\}:\$\{phase\}`\}/);
  assert.match(read('app/review.tsx'), /resetKey=\{filter\}/);
});

test('the wrappers subscribe on mount, unsubscribe on unmount, and never on every render', () => {
  const s = read('src/components/Scrollable.tsx');
  assert.match(s, /React\.useEffect\(\(\) => \{\n\s+if \(!resetOnFocus\) return undefined;\n\s+return attachScrollReset\(navigation, \(\) => node\.current\);\n\s+\}, \[navigation, resetOnFocus\]\);/);
  assert.match(s, /\}, \[resetKey\]\);/);              // keyed reset runs only when the key changes
  assert.doesNotMatch(s, /setTimeout|setInterval|requestAnimationFrame|onContentSizeChange/);
  for (const n of ['ScrollView', 'FlatList', 'SectionList', 'KeyboardAwareScrollView']) {
    assert.match(s, new RegExp(`export const ${n} = React\\.forwardRef`));
  }
});
