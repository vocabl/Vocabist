// Welcome screen redesign (navy, ivory, muted gold; Lora + DM Sans): the design stays within
// its palette, the fonts ship with their licences, and every action of the old screen remains.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';

const root = new URL('../', import.meta.url).pathname;
const src = (p) => readFileSync(join(root, p), 'utf8');
const WELCOME = 'app/(auth)/welcome.tsx';
const ART = 'src/components/welcome/WelcomeArt.tsx';

const PALETTE = ['#0B2545', '#D08A2B', '#F8F4EA', '#E2E8F0', '#44546D', '#8792A5', '#C4CDDA'];

test('welcome uses only the navy / gold / ivory / blue-grey palette (no green, violet or neon)', () => {
  for (const f of [WELCOME, ART]) {
    const hexes = [...src(f).matchAll(/#[0-9A-Fa-f]{6}\b/g)].map((m) => m[0].toUpperCase());
    for (const h of hexes) assert.ok(PALETTE.includes(h), `${f}: ${h} is outside the palette`);
  }
  assert.doesNotMatch(src(WELCOME), /colors\.brand|brandTertiary/);   // the old green brand tokens
});

test('Lora and DM Sans: static files with their OFL licences, loaded by the welcome screen', () => {
  const w = src(WELCOME);
  for (const f of ['Lora-Regular', 'Lora-SemiBold', 'DMSans-Regular', 'DMSans-Medium', 'DMSans-SemiBold']) {
    const p = join(root, 'assets/fonts', `${f}.ttf`);
    assert.ok(existsSync(p) && statSync(p).size > 20000, `${f}.ttf missing`);
    assert.match(w, new RegExp(`'${f}': require\\('\\.\\./\\.\\./assets/fonts/${f}\\.ttf'\\)`));
  }
  for (const l of ['Lora-OFL.txt', 'DMSans-OFL.txt']) assert.match(src(`assets/fonts/${l}`), /SIL Open Font License/);
  assert.match(w, /useFonts\(WELCOME_FONTS\)/);
});

test('every action of the welcome screen is kept', () => {
  const w = src(WELCOME);
  assert.match(w, /router\.push\('\/\(auth\)\/get-started' as Href\)/);
  assert.match(w, /router\.push\('\/\(auth\)\/login'\)/);
  for (const id of ['welcome-title', 'get-started-button', 'go-to-login-button', 'server-not-set', 'server-settings-link']) {
    assert.match(w, new RegExp(`testID="${id}"`));
  }
  for (const k of ['welcome.title', 'welcome.subtitle', 'welcome.getStarted', 'welcome.haveAccount']) {
    assert.match(w, new RegExp(`t\\('${k.replace('.', '\\.')}'\\)`));
  }
  assert.match(w, /<GoogleSignInButton key=\{server\} \/>/);
  for (const c of ['Discover', 'Recall', 'Master']) assert.match(w, new RegExp(`label: '${c}'`));
  assert.match(w, /insets\.top/);
  assert.match(w, /insets\.bottom/);
});

test('the welcome artwork is vector (react-native-svg) and used by no other screen', () => {
  assert.match(src(ART), /from 'react-native-svg'/);
  const users = [];
  const walk = (d) => {
    for (const e of readdirSync(join(root, d), { withFileTypes: true })) {
      const p = join(d, e.name);
      if (e.isDirectory()) walk(p);
      else if (/\.tsx?$/.test(e.name) && src(p).includes('components/welcome/WelcomeArt')) users.push(p);
    }
  };
  walk('app');
  walk('src');
  assert.deepEqual(users, [WELCOME]);
});

test('the buttons always fit on screen: no scroll container; the illustration only takes the height left', () => {
  const w = src(WELCOME);
  assert.doesNotMatch(w, /ScrollView/);        // in a ScrollView a flex:1 illustration grew and pushed the buttons off-screen
  assert.match(w, /flex: 1, minHeight: 0, maxHeight: 340/);
  assert.match(w, /art\.height >= ART_MIN \?/);
});
