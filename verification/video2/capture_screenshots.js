const { chromium } = require('playwright');
const OUT = '/projects/sandbox/Vocabist/verification/video2/screenshots';
const APP = 'http://127.0.0.1:8766';
const log = [];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function tapIf(page, id, ms = 800) {
  const el = page.locator(`[data-testid="${id}"]`).first();
  if (await el.count() && await el.isVisible().catch(() => false)) { await el.click(); await sleep(ms); return true; }
  return false;
}
async function toQuestion(page) {
  for (let i = 0; i < 6; i++) {
    if (await page.locator('[data-testid="spelling-input"], [data-testid^="question-"]').first().isVisible().catch(() => false)) {
      if (!(await tapIf(page, 'teach-continue'))) return;
    }
    const clicked = (await tapIf(page, 'teach-continue')) || (await tapIf(page, 'intro-start')) || (await tapIf(page, 'session-start'));
    if (!clicked) {
      const b = page.getByRole('button', { name: /start|begin|let's go|test me/i }).first();
      if (await b.count()) { await b.click(); await sleep(800); } else return;
    }
  }
}
async function shot(page, name, note) {
  await page.screenshot({ path: `${OUT}/${name}.png`, fullPage: true });
  log.push(`${name}.png: ${note}`);
}
async function newPage(browser) {
  const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  page.on('console', (m) => { if (m.type() === 'error') log.push(`  console error: ${m.text().slice(0, 160)}`); });
  await page.goto(APP + '/');
  await page.evaluate(() => localStorage.setItem('vocabist.token', 'demo'));
  return page;
}
(async () => {
  const browser = await chromium.launch({ args: ['--no-sandbox'] });
  try {
    let page;
    // 2. historical "2/2": the third answer is refused by the server (new-word limit reached meanwhile)
    page = await newPage(browser);
    await page.goto(APP + '/session?source=list&ref=gather,wander,develop&mode=spelling');
    await sleep(5000);
    for (let i = 0; i < 3; i++) {
      await toQuestion(page);
      const prompt = await page.locator('body').innerText();
      const word = /together/.test(prompt) ? 'gather' : /direction/.test(prompt) ? 'wander' : 'developer';
      if (word === 'developer') await page.request.post('http://127.0.0.1:8765/api/_demo/new-word-limit?n=2');
      await page.locator('[data-testid="spelling-input"]').fill(word);
      await page.getByRole('button', { name: /check your answer/i }).click(); await sleep(2500);
      if (word === 'developer') { await shot(page, '04_refused_answer_toast', 'third answer refused by the server (409): the question is skipped, nothing recorded'); await sleep(4500); break; }
      await tapIf(page, 'next-button', 2500);
    }
    await sleep(3000);
    await shot(page, '05_summary_2_of_2_with_not_counted_line', 'summary shows 2/2 from recorded answers AND says 1 question was skipped and not counted');
    await page.request.post('http://127.0.0.1:8765/api/_demo/new-word-limit?n=20');
    // 1. spelling: "developer" for "develop"
    page = await newPage(browser);
    await page.goto(APP + '/session?source=word&ref=develop&mode=spelling');
    await sleep(5000); await toQuestion(page);
    await shot(page, '01_spelling_question', 'spelling question for "to grow, change, or become better over time"');
    await page.locator('[data-testid="spelling-input"]').fill('developer');
    await page.getByRole('button', { name: /check your answer/i }).click(); await sleep(2500);
    await shot(page, '02_spelling_developer_feedback', 'typed "developer": server marks it wrong and shows the answer "develop"');
    await tapIf(page, 'next-button', 4000);
    await shot(page, '03_spelling_summary_0_of_1', 'summary: 1 answer, 0 correct (the wrong answer is not counted as correct)');
    // 3. capital in context
    page = await newPage(browser);
    await page.goto(APP + '/session?source=word&ref=capital&mode=multiple_choice');
    await sleep(5000); await toQuestion(page);
    await shot(page, '06_capital_question_with_sentence', 'meaning question for "capital" shows the business sentence, not "What does capital mean?"');
    // 4. sentence feedback on the word page
    for (const [wid, sentence, name, note] of [
      ['achieve', 'I want to achieve big', '07_sentence_achieve_big', 'recommended change (not a grammar error), natural version, two alternatives, punctuation as optional polish'],
      ['go', 'She has went there.', '08_sentence_has_went', 'grammar correction: "has gone"'],
      ['go', "I ain't going there.", '09_sentence_aint_informal', 'informal English accepted with a note, no correction'],
      ['achieve', 'I want to achieve great things in my career.', '10_sentence_acceptable', 'acceptable: no invented problem'],
    ]) {
      page = await newPage(browser);
      await page.goto(`${APP}/word/${wid}`); await sleep(5000);
      const input = page.locator('[data-testid="use-it-input"]');
      if (!(await input.count())) { log.push(`${name}: word page had no sentence input (skipped)`); continue; }
      await input.scrollIntoViewIfNeeded(); await input.fill(sentence);
      await page.locator('[data-testid="use-it-submit"]').click(); await sleep(3000);
      const fb = page.locator('[data-testid="use-it-feedback"]');
      if (await fb.count()) { await fb.scrollIntoViewIfNeeded(); await fb.screenshot({ path: `${OUT}/${name}.png` }); log.push(`${name}.png: ${note}`); }
      else { await shot(page, name, note + ' (full page)'); }
    }
  } catch (e) { log.push('ERROR ' + (e && e.stack || e)); }
  await browser.close();
  console.log(log.join('\n'));
})();
