"""
Vocabist database factory.

Supabase/PostgreSQL is the only supported production database. DB_BACKEND must be set:

  - "supabase" -> SupabaseRepository (supabase-py AsyncClient)       [the only production value]
  - not set    -> startup FAILS with an explicit message (it used to fall back to MongoDB, which
                  made a forgotten variable silently point production at the wrong database)
  - "mongo" / "dual" -> refused unless VOCABIST_ALLOW_LEGACY_DB=1. The legacy MongoDB and dual-write
                  repositories are kept only for migration tooling, rollback rehearsal and the tests
                  that validate them; they need the packages in requirements-legacy-mongo.txt, which
                  the production image does not install. "dual" also requires DUAL_WRITE_ENABLED=true.
  - any other  -> UnsupportedDatabaseConfiguration (never silently overridden)

The error messages never contain connection strings or keys.
"""
import logging
import os
from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger("vocabist.db")
_repo = None

SUPPORTED = "supabase"
LEGACY = ("mongo", "dual")


class UnsupportedDatabaseConfiguration(ValueError):
    """DB_BACKEND is missing, unknown, or a legacy backend that was not explicitly allowed."""


def _legacy_allowed() -> bool:
    return os.environ.get("VOCABIST_ALLOW_LEGACY_DB", "").strip().lower() in ("1", "true", "yes")


def get_db():
    """Return the singleton DatabaseRepository for the configured backend."""
    global _repo
    if _repo is None:
        raw = os.environ.get("DB_BACKEND") or ""
        backend = raw.lower().strip()
        if not backend:
            raise UnsupportedDatabaseConfiguration(
                "DB_BACKEND is not set. Vocabist supports DB_BACKEND=supabase only; there is no default "
                "database. Set DB_BACKEND=supabase together with SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY.")
        if backend == SUPPORTED:
            from db.supabase_repo import SupabaseRepository
            _repo = SupabaseRepository()
        elif backend in LEGACY:
            if not _legacy_allowed():
                raise UnsupportedDatabaseConfiguration(
                    f"DB_BACKEND={backend} is a legacy backend and is not supported for serving traffic. "
                    "Set DB_BACKEND=supabase. Legacy backends exist for migration tooling and tests only and "
                    "require VOCABIST_ALLOW_LEGACY_DB=1 (and the packages in requirements-legacy-mongo.txt).")
            log.warning("LEGACY database backend '%s' enabled by VOCABIST_ALLOW_LEGACY_DB: "
                        "not for production use", backend)
            if backend == "mongo":
                from db.mongo_repo import MongoRepository
                _repo = MongoRepository()
            else:
                if os.environ.get("DUAL_WRITE_ENABLED", "false").lower() != "true":
                    # Safety: the dual-write mirror only runs when it is explicitly switched on
                    log.warning("DB_BACKEND=dual but DUAL_WRITE_ENABLED is not 'true': using MongoRepository only")
                    from db.mongo_repo import MongoRepository
                    _repo = MongoRepository()
                else:
                    from db.dual_write_repo import DualWriteRepository
                    _repo = DualWriteRepository()
        else:
            raise UnsupportedDatabaseConfiguration(
                f"Invalid DB_BACKEND='{raw}'. The only supported value is 'supabase'. "
                "An explicitly invalid value is never silently overridden.")
    return _repo


def reset_db_for_testing():
    """Reset singleton — intended for test isolation only."""
    global _repo
    _repo = None
