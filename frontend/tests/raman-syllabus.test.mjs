// Raman quick actions and syllabus navigation (Phase 6 retrieval surface + Phase 11 quality).
// Plain Node, no network: these assert the screen wiring, the deep links, the provenance
// labelling and the token-only styling.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const root = path.resolve(import.meta.dirname, '..');
const src = (p) => fs.readFileSync(path.join(root, p), 'utf8');
const exists = (p) => fs.existsSync(path.join(root, p));

const QUICK = 'src/components/raman/RamanQuickActions.tsx';
const NAV = 'src/components/raman/SyllabusNavigator.tsx';
const SCREEN = 'app/raman.tsx';

test('the Raman quick-action and syllabus-navigation components exist', () => {
  assert.ok(exists(QUICK), `${QUICK} missing`);
  assert.ok(exists(NAV), `${NAV} missing`);
});

test('quick actions come from the learner endpoint, not from hardcoded numbers', () => {
  const s = src(QUICK);
  assert.match(s, /api<RamanQuickActionsPayload>\('\/raman\/quick-actions'\)/);
  assert.match(s, /queryKey: \['raman', 'quick-actions'\]/);
  // No invented counts: the component renders the label and description the API computed.
  assert.ok(!/reviewsDue \+|\+ 1|Math\.(round|floor|ceil)/.test(s), 'quick actions must not compute counts');
  assert.ok(!/next_review_at|fsrs|interval/i.test(s.replace(/FSRS-6 review state/g, '')),
    'the UI must not touch scheduling data');
});

test('every quick action is tappable, and navigation is preferred over chat', () => {
  const s = src(QUICK);
  assert.match(s, /testID=\{`raman-action-\$\{a\.key\}`\}/);
  assert.match(s, /accessibilityRole="button"/);
  assert.match(s, /if \(a\.kind === 'navigate' && a\.href\) router\.push\(a\.href as never\);/);
  assert.match(s, /else onAsk\(a\.message \|\| a\.label\)/);
  assert.match(s, /accessibilityState=\{\{ disabled: Boolean\(a\.disabled\) \}\}/);
});

test('the quick actions deep-link to the screens that already do the job', () => {
  // The hrefs are produced by backend/raman_syllabus.build_quick_actions; each must be a route
  // that exists in app/.
  const routes = {
    '/plan': 'app/plan.tsx',
    '/review': 'app/review.tsx',
    '/progress': 'app/progress.tsx',
    '/exams': 'app/exams.tsx',
    '/session': 'app/session.tsx',
    '/drills': 'app/drills/index.tsx',
    '/exam/[slug]': 'app/exam/[slug].tsx',
    '/(tabs)/practice': 'app/(tabs)/practice.tsx',
  };
  for (const [route, file] of Object.entries(routes)) {
    assert.ok(exists(file), `${route} has no screen at ${file}`);
  }
});

test('syllabus navigation separates reviewed syllabus from catalogue registration', () => {
  const s = src(NAV);
  assert.match(s, /api<CataloguePayload>\('\/raman\/syllabus\/exams'\)/);
  assert.match(s, /api<SyllabusDetail>\(`\/raman\/syllabus\/\$\{openId\}`\)/);
  assert.match(s, /VERIFIED SYLLABUS \(HUMAN-REVIEWED\)/);
  assert.match(s, /CATALOGUE REGISTRATION \(NOT SYLLABUS\)/);
  // The honest statement is what a learner sees when nothing has been reviewed.
  assert.match(s, /detail\.honest_statement/);
  assert.match(s, /testID=\{`raman-syllabus-empty-\$\{e\.exam_id\}`\}/);
  assert.match(s, /Awaiting review/);
  assert.match(s, /Reviewed syllabus/);
});

test('citations are shown and an unverified source is styled as a warning', () => {
  const s = src(NAV);
  assert.match(s, /detail\.citations\.map/);
  assert.match(s, /c\.source_verified \? colors\.muted : colors\.warning/);
  assert.match(s, /\{c\.citation_text\}/);
});

test('the catalogue never claims a candidate exam is the learner’s exam', () => {
  const s = src(NAV);
  assert.match(s, /catalogue_candidates_for_target/);
  assert.match(s, /Vocabist does not assume it for you/);
});

test('the Raman screen mounts quick actions and the syllabus panel', () => {
  const s = src(SCREEN);
  assert.match(s, /import \{ RamanQuickActions \} from '@\/src\/components\/raman\/RamanQuickActions'/);
  assert.match(s, /import \{ SyllabusNavigator \} from '@\/src\/components\/raman\/SyllabusNavigator'/);
  assert.match(s, /<RamanQuickActions onAsk=\{\(message\) => sendMessage\(message\)\} \/>/);
  assert.match(s, /testID="raman-syllabus-toggle"/);
  assert.match(s, /testID="raman-syllabus-panel"/);
  assert.match(s, /testID="raman-open-syllabus"/);
  // Opening one panel closes the other, so the screen never shows two drawers at once.
  assert.match(s, /setShowSyllabus\(\(s\) => !s\); setShowHistory\(false\);/);
  assert.match(s, /setShowHistory\(\(s\) => !s\); setShowSyllabus\(false\);/);
});

test('the raised centre Raman tab and the Home companion are left alone', () => {
  const nav = src('src/navigation.ts');
  assert.match(nav, /export const CENTER_TAB_NAME: 'raman' = TABS\[CENTER_TAB_INDEX\]\.name/);
  assert.ok(exists('src/components/raman/RamanCompanion.tsx'));
  assert.match(src('app/(tabs)/raman.tsx'), /export \{ default \} from '\.\.\/raman'/);
});

test('the new Raman surfaces use theme tokens only — no hex literals', () => {
  for (const file of [QUICK, NAV]) {
    const s = src(file);
    const hex = s.match(/#[0-9a-fA-F]{3,8}\b/g) || [];
    assert.deepEqual(hex, [], `${file} has hex colour literals: ${hex.join(', ')}`);
    assert.match(s, /makeStyles\(\(t\) => \(\{/, `${file} must use makeStyles`);
    assert.match(s, /t\.colors\./, `${file} must read colours from tokens`);
    assert.match(s, /t\.radius\./, `${file} must read radii from tokens`);
    assert.match(s, /t\.spacing\./, `${file} must read spacing from tokens`);
    assert.ok(!/fontFamily:|fontWeight: '/.test(s), `${file} must use AppText for typography`);
  }
});

test('the Raman surfaces add no admin view and never label unreviewed content as verified', () => {
  for (const file of [QUICK, NAV, SCREEN]) {
    const s = src(file);
    assert.ok(!/\/admin\//.test(s), `${file} must not call an admin route`);
    assert.ok(!/pending_review|research/.test(s.replace(/review_status_counts/g, '')),
      `${file} must not render unreviewed records`);
  }
});
