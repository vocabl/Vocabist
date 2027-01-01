import { PGlite } from '@electric-sql/pglite';
import { readFileSync } from 'node:fs';
const [P, V] = process.argv.slice(2);
const run = async (label, setup) => {
  const db = new PGlite();
  for (const r of ['anon', 'authenticated', 'service_role']) await db.exec(`CREATE ROLE ${r}`);
  await db.exec(`CREATE TABLE public.users (user_id text PRIMARY KEY); CREATE TABLE public.words (id text PRIMARY KEY);`);
  await db.exec(readFileSync(`${P}/037_vocabist_games.sql`, 'utf8'));
  await db.exec(readFileSync(`${P}/038_games_persistence_hardening.sql`, 'utf8'));
  await setup(db);
  try { await db.exec(readFileSync(`${V}/042_functional_check.sql`, 'utf8')); console.log(`${label}: functional check PASSED`); }
  catch (e) { console.log(`${label}: functional check FAILED -> ${e.message}`); }
};
await run('before 042', async () => {});
await run('after 042', async (db) => db.exec(readFileSync(`${P}/042_games_expansion.sql`, 'utf8')));
await run('after 042 + leftover narrow CHECK added later', async (db) => {
  await db.exec(readFileSync(`${P}/042_games_expansion.sql`, 'utf8'));
  await db.exec(`ALTER TABLE public.game_sessions ADD CONSTRAINT legacy_game_id_chk CHECK (game_id IN ('match_cards','speed_blitz'))`);
});
await run('after 042 then rollback', async (db) => {
  await db.exec(readFileSync(`${P}/042_games_expansion.sql`, 'utf8'));
  await db.exec(readFileSync(`${P}/042_games_expansion_rollback.sql`, 'utf8'));
});
