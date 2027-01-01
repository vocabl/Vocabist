const { chromium } = require('playwright');
const OUT = '/projects/sandbox/Vocabist/verification/video3/screenshots';
const APP = 'http://127.0.0.1:8766';
const log = [];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function shot(page, name, note) {
  await page.screenshot({ path: `${OUT}/${name}.png`, fullPage: true });
  log.push(`${name}.png: ${note}`);
}
async function newPage(browser) {
  const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  page.on('console', (m) => { if (m.type() === 'error') log.push(`  console error: ${m.text().slice(0, 140)}`); });
  await page.goto(APP + '/');
  await page.evaluate(() => localStorage.setItem('vocabist.token', 'demo'));
  return page;
}
async function startGame(page, gid) {
  await page.goto(`${APP}/games/play/${gid}?difficulty=medium`);
  await sleep(6000);
}
(async () => {
  const browser = await chromium.launch({ args: ['--no-sandbox'] });
  try {
    // Hub
    let page = await newPage(browser);
    await page.goto(APP + '/games'); await sleep(5000);
    await shot(page, '01_games_hub', 'Games Hub: featured game with artwork, daily challenge, stats (completed/accuracy/best/streak), per-game cards');
    // Memory cards
    await startGame(page, 'memory_cards');
    await shot(page, '02_memory_cards_face_down', 'Memory Cards: face-down grid (word-meaning pairs hidden)');
    const card = page.locator('[data-testid^="memory-card-"]').first();
    if (await card.count()) { await card.click(); await sleep(900); }
    await shot(page, '03_memory_cards_revealed', 'Memory Cards: one card flipped showing the word/meaning text');
    // Match cards
    await startGame(page, 'match_cards');
    await shot(page, '04_match_cards', 'Match Cards: word column + meaning column with real definitions');
    // Speed blitz
    await startGame(page, 'speed_blitz');
    await shot(page, '05_speed_blitz', 'Speed Blitz: timed meaning MCQ with unique correct answer');
    // Word builder
    await startGame(page, 'word_builder');
    await shot(page, '06_word_builder', 'Word Builder: clue + letter tiles matching the target exactly');
    // Crossword
    await startGame(page, 'crossword');
    await shot(page, '07_crossword', 'Crossword: connected grid + clue list');
    // Gravity
    await startGame(page, 'gravity_challenge');
    await shot(page, '08_gravity_challenge', 'Gravity Challenge: falling options, fair fall speed');
    // Rapid fire
    await startGame(page, 'rapid_fire');
    await shot(page, '09_rapid_fire', 'Rapid Fire: quick rounds, no synonym distractors');
    // Guess the image (honest fallback)
    await startGame(page, 'guess_the_image');
    await shot(page, '10_guess_image_fallback', 'Guess the Image: clearly labelled clue fallback (no fake image)');
    // Daily treasure hunt
    await startGame(page, 'daily_treasure_hunt');
    await shot(page, '11_daily_treasure', 'Daily Treasure Hunt: daily word discovery with hints');
    // Pause modal
    const back = page.locator('[data-testid="game-hud-back"], [aria-label*="back" i]').first();
    if (await back.count()) { await back.click(); await sleep(800); }
    await shot(page, '12_pause_modal', 'Pause: progress preserved, resume/exit choices');
  } catch (e) { log.push('ERROR ' + (e && e.stack || e)); }
  await browser.close();
  console.log(log.join('\n'));
})();
