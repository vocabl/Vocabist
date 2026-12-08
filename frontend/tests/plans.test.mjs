// Subscription integrity: Pro benefits match what the server enforces; nothing can be "bought"
// unless the server reports a connected payment provider and a price; no price lives in the app.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { FREE_LIMITS, freePlanLine, proBenefits, purchaseOffer } from '../src/utils/plans.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');
const server = readFileSync(new URL('../../backend/server.py', import.meta.url), 'utf8');

test('the Free limits used to describe Pro are the backend Free limits', () => {
  const m = server.match(/"free": \{"daily_new_words": (\d+), "ai_coach_per_day": (\d+), "locked_exams": \[([^\]]*)\]/);
  assert.ok(m, 'ENTITLEMENTS["free"] not found in backend/server.py');
  assert.equal(FREE_LIMITS.daily_new_words, Number(m[1]));
  assert.equal(FREE_LIMITS.ai_coach_per_day, Number(m[2]));
  assert.deepEqual(FREE_LIMITS.locked_exams, [...m[3].matchAll(/"([a-z]+)"/g)].map((x) => x[1]));
});

test('every Pro benefit is something the server does; no invented benefits', () => {
  const b = proBenefits();
  const titles = b.map((x) => x.title).join(' | ');
  assert.match(titles, /new words/);
  assert.match(titles, /AI Coach/);
  assert.match(titles, /GRE and GMAT/);
  assert.match(titles, /hourly limits/);
  for (const t of ['SENTENCE_LIMIT', 'TRANSLATE_LIMIT', 'SCENARIO_REPLY_LIMIT', 'SPEAKING_LIMIT']) {
    const m = server.match(new RegExp(`${t} = \\{"free": (\\d+), "pro": (\\d+)\\}`));
    assert.ok(m && Number(m[2]) > Number(m[1]), `${t}: Pro allows more than Free`);
  }
  assert.doesNotMatch(titles, /insight|analytics|premium tools/i);
  assert.equal(b.length, 4);
});

test('no provider: nothing purchasable, even if the server sends placeholder prices', () => {
  const placeholder = { annual: { price_display: '$49.99', period: 'year' }, monthly: { price_display: '$7.99', period: 'month' } };
  assert.deepEqual(purchaseOffer({ provider_connected: false, pricing: placeholder }), { available: false, plans: [] });
  assert.deepEqual(purchaseOffer(undefined), { available: false, plans: [] });
  assert.deepEqual(purchaseOffer({}), { available: false, plans: [] });
});

test('provider connected: only plans the server prices are offered, in order', () => {
  const o = purchaseOffer({ provider_connected: true, pricing: { monthly: { price_display: '€8,99', period: 'month' }, annual: { price_display: ' ' } } });
  assert.equal(o.available, true);
  assert.deepEqual(o.plans, [{ key: 'monthly', label: 'Monthly', price: '€8,99', period: 'month' }]);
  assert.equal(purchaseOffer({ provider_connected: true, pricing: {} }).available, false);
});

test('the Free plan line comes from the server limits', () => {
  assert.equal(freePlanLine(FREE_LIMITS), 'Up to 8 new words and 3 AI Coach explanations a day. GRE and GMAT word lists are not included.');
  assert.equal(freePlanLine({ ...FREE_LIMITS, unlimited: true }), 'No daily limits.');
  assert.equal(freePlanLine(null), null);
});

test('no screen hard-codes a price or offers a purchase without billing', () => {
  for (const f of ['app/paywall.tsx', 'app/(tabs)/profile.tsx', 'app/exam/[slug].tsx', 'src/hooks/useEntitlement.ts']) {
    assert.doesNotMatch(src(f), /\$\d+\.\d\d|49\.99|7\.99/, `${f} contains a price`);
  }
  const pw = src('app/paywall.tsx');
  assert.match(pw, /const offer = purchaseOffer\(ent\.data\);/);
  assert.match(pw, /\) : offer\.available \? \(\n\s+\/\* Plan selection/);
  assert.match(pw, /\) : offer\.available \? \(\n\s+<>\n\s+<Button testID="subscribe-button"/);
  assert.match(pw, /testID="purchases-unavailable"/);
  assert.match(pw, /testID="paywall-continue"/);
  // the entitlement checks stay on the server: the app only reads is_pro
  assert.match(src('src/hooks/useEntitlement.ts'), /const isPro = q\.data\?\.is_pro \?\? false;/);
  assert.match(src('app/exam/[slug].tsx'), /canBuyPro \? 'Unlock with Pro' : 'See what Pro includes'/);
});
