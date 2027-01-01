"""Static checks for proposed Migration 042 (the SQL itself was executed on a disposable local
PostgreSQL; see verification/migration042/)."""
import re
from pathlib import Path

MIG = Path(__file__).resolve().parents[1] / "migrations"
FWD = (MIG / "proposed" / "042_games_expansion.sql").read_text(encoding="utf-8")
RB = (MIG / "proposed" / "042_games_expansion_rollback.sql").read_text(encoding="utf-8")
CHK = (MIG / "verify" / "042_functional_check.sql").read_text(encoding="utf-8")
S041 = (MIG / "proposed" / "041_social_learning_communities.sql").read_text(encoding="utf-8")
NEW = ("rapid_fire", "guess_the_image", "daily_treasure_hunt")
TABLES = ("game_sessions", "social_challenges", "game_daily_challenges")


def _block(sql: str, table: str) -> str:
    start = sql.index(f"to_regclass('public.{table}')")
    nxt = [sql.find("to_regclass(", start + 1)]
    end = min([n for n in nxt if n != -1] or [len(sql)])
    return sql[start:end]


def _values(block: str) -> set:
    m = re.search(r"CHECK \(game_id IN \((.*?)\)\)", block, re.S)
    return set(re.findall(r"'([a-z_]+)'", m.group(1)))


def test_forward_drops_every_legacy_game_id_check_in_a_loop():
    for t in TABLES:
        b = _block(FWD, t)
        assert "FOR c IN SELECT conname FROM pg_constraint" in b and "END LOOP;" in b, t
        assert "LIMIT 1" not in b, t
        assert set(NEW) <= _values(b) and len(_values(b)) == 9, t


def test_rollback_restores_the_pre_042_definitions():
    assert _values(_block(RB, "game_sessions")).isdisjoint(NEW)
    assert _values(_block(RB, "game_daily_challenges")).isdisjoint(NEW)
    # 041 created social_challenges with all nine games; rolling back 042 must not narrow it
    tail = S041[S041.index("CREATE TABLE IF NOT EXISTS public.social_challenges"):]
    s041 = set(re.findall(r"'([a-z_]+)'", re.search(r"game_id\s+text NOT NULL CHECK \(game_id IN \((.*?)\)\)", tail, re.S).group(1)))
    assert _values(_block(RB, "social_challenges")) == s041 and len(s041) == 9


def test_functional_check_covers_all_three_tables_and_leftover_checks():
    assert "ARRAY['game_sessions', 'social_challenges', 'game_daily_challenges']" in CHK
    for gid in NEW:
        assert f"'{gid}'" in CHK
    assert "n_checks <> 1" in CHK
