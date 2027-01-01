import { PGlite } from '@electric-sql/pglite';
import { readFileSync } from 'node:fs';
const P = process.argv[2];
const fwd = process.argv[3] ?? `${P}/042_games_expansion.sql`;
const rb = process.argv[4] ?? `${P}/042_games_expansion_rollback.sql`;
const db = new PGlite();
const q = (s, a) => db.query(s, a);
const file = (f) => db.exec(readFileSync(f, 'utf8'));
const code = (e) => e?.code ?? e?.cause?.code;
for (const r of ['anon', 'authenticated', 'service_role']) await db.exec(`CREATE ROLE ${r}`);
await db.exec(`CREATE TABLE public.users (user_id text PRIMARY KEY); CREATE TABLE public.words (id text PRIMARY KEY); INSERT INTO public.users VALUES ('u1');`);
await file(`${P}/037_vocabist_games.sql`); console.log('037 applied (local)');
await file(`${P}/038_games_persistence_hardening.sql`); console.log('038 applied (local)');
const s041 = readFileSync(`${P}/041_social_learning_communities.sql`, 'utf8');
const tail = s041.slice(s041.indexOf('CREATE TABLE IF NOT EXISTS public.social_challenges'));
const m = tail.match(/game_id\s+text NOT NULL CHECK \(game_id IN \(([\s\S]*?)\)\)/);
await db.exec(`CREATE TABLE public.social_challenges (id text PRIMARY KEY, game_id text NOT NULL CHECK (game_id IN (${m[1]})))`);
const cons = async () => (await q(`SELECT conrelid::regclass::text t, conname c, pg_get_constraintdef(oid) d FROM pg_constraint
  WHERE conrelid IN ('public.game_sessions'::regclass,'public.social_challenges'::regclass,'public.game_daily_challenges'::regclass)
  AND contype='c' AND pg_get_constraintdef(oid) ILIKE '%game_id%' ORDER BY 1,2`)).rows.map((r) => `${r.t}.${r.c}=${(r.d.match(/'[a-z_]+'::text/g) || []).length}`);
const ins = (id, g) => q(`INSERT INTO public.game_sessions (id, user_id, game_id) VALUES ($1,'u1',$2)`, [id, g]);
const expectCheck = async (fn, label) => { try { await fn(); console.log(`UNEXPECTED accepted: ${label}`); } catch (e) { console.log(`${code(e) === '23514' ? 'rejected (23514 check_violation)' : 'ERROR ' + e.message}: ${label}`); } };
if (process.env.EXTRA_LEGACY) { await db.exec(`ALTER TABLE public.game_sessions ADD CONSTRAINT legacy_game_id_chk CHECK (game_id IN ('match_cards','memory_cards','speed_blitz','word_builder','crossword','gravity_challenge'))`); console.log('added a second, differently named 6-game CHECK on game_sessions'); }
console.log('BEFORE  ', (await cons()).join(' | '));
await ins('s-old', 'match_cards');
await expectCheck(() => ins('s-pre', 'rapid_fire'), 'rapid_fire session before 042');
await file(fwd); console.log('042 applied (local)');
await file(fwd); console.log('042 applied again: idempotent, no error');
console.log('AFTER   ', (await cons()).join(' | '));
for (const g of ['rapid_fire', 'guess_the_image', 'daily_treasure_hunt']) await ins(`s-${g}`, g);
console.log('after 042: rapid_fire, guess_the_image, daily_treasure_hunt sessions accepted');
await q(`INSERT INTO public.game_daily_challenges (user_id, challenge_date, game_id, session_id) VALUES ('u1','2027-01-01','daily_treasure_hunt','s-daily_treasure_hunt')`);
await q(`INSERT INTO public.social_challenges VALUES ('c1','guess_the_image')`);
await expectCheck(() => ins('s-bad', 'not_a_game'), 'invalid game_id after 042');
const before = (await q(`SELECT count(*)::int n FROM public.game_sessions`)).rows[0].n;
try { await file(rb); console.log('UNEXPECTED: rollback succeeded with new-game rows'); }
catch (e) { console.log(`rollback with new-game rows present: fails (${code(e)}); constraints now:`, (await cons()).join(' | ')); }
console.log('rows unchanged by failed rollback:', before === (await q(`SELECT count(*)::int n FROM public.game_sessions`)).rows[0].n);
await db.exec(`DELETE FROM public.game_daily_challenges; DELETE FROM public.game_sessions WHERE game_id <> 'match_cards';`);
try { await file(rb); console.log('rollback OK with only a 041-valid social_challenges row left; constraints:', (await cons()).join(' | ')); }
catch (e) { console.log(`rollback fails (${code(e)}) while social_challenges holds 'guess_the_image', a value 041 already allowed`); }
await db.exec(`DELETE FROM public.social_challenges;`);
await file(rb); console.log('AFTER RB', (await cons()).join(' | '));
