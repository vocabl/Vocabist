// Welcome screen redesign (Playful Precision: Cobalt, Coral, Outfit Display + DM Sans):
// verifies artwork modularity, theme token discipline, display pairing, and pinned CTAs.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';

const root = new URL('../', import.meta.url).pathname;
const src = (p) => readFileSync(join(root, p), 'utf8');
const WELCOME = 'app/(auth)/welcome.tsx';
const ART = 'src/components/welcome/WelcomeArt.tsx';

test('welcome uses theme tokens and drops the old ivory/gold editorial treatment', () => {
  const w = src(WELCOME);
  const a = src(ART);
  assert.match(w, /useTheme\(\)/);
  assert.match(w, /statusBarStyle\(scheme\)/);
  assert.doesNotMatch(w, /#F8F4EA|#D08A2B|#0B2545/);
  assert.doesNotMatch(a, /LexiconArtwork|SunriseIllustration|LinearGradient|#F8F4EA|#D08A2B|#0B2545/i);
});

test('welcome uses the shared fonts: Outfit display for the headline, DM Sans for copy', () => {
  const w = src(WELCOME);
  assert.match(w, /fontFamily\.displayBold/);
  assert.match(w, /fontFamily\.regular/);
  assert.doesNotMatch(w, /CormorantGaramond|Lora|useFonts|require\('\.\.\/\.\.\/assets\/fonts/);
});

test('every action of the welcome screen is kept', () => {
  const w = src(WELCOME);
  assert.match(w, /router\.push\('\/\(auth\)\/get-started' as Href\)/);
  assert.match(w, /router\.push\('\/\(auth\)\/login'\)/);
  for (const id of ['welcome-logo', 'welcome-title', 'get-started-button', 'go-to-login-button', 'server-not-set', 'server-settings-link']) {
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
  assert.match(src(ART), /export function WelcomeArtwork/);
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
  assert.doesNotMatch(w, /ScrollView/);
  assert.match(w, /flex: 1,\s*minHeight: 0,\s*maxHeight: 280/);
  assert.match(w, /art\.height >= ART_MIN \?/);
});
