"""Database connection supporting Render/production PostgreSQL with local SQLite fallback."""
import json
import logging
import os
import sqlite3
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
import psycopg
from psycopg.rows import dict_row

load_dotenv()
logger = logging.getLogger("claimpilot.db")

ROOT_DIR = Path(__file__).resolve().parent.parent
PG_SCHEMA = ROOT_DIR / "db" / "schema.sql"
SQLITE_SCHEMA = ROOT_DIR / "db" / "schema_sqlite.sql"
SQLITE_PATH = ROOT_DIR / "db" / "claimpilot.db"


def _normalize_dsn(raw: str) -> str:
    if raw.startswith("postgres://"):
        return "postgresql://" + raw[len("postgres://"):]
    return raw


DSN = _normalize_dsn(os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/claimpilot"))
REQUIRE_POSTGRES = os.getenv("REQUIRE_POSTGRES", "0") == "1"
DB_BACKEND = "sqlite" if (os.getenv("USE_SQLITE") == "1" and not REQUIRE_POSTGRES) else "auto"

JSON_COLS = {"ped_conditions", "exclusions", "required_docs", "documents", "line_items", "analysis", "attachments"}
DATE_COLS = {"start_date", "admit_date", "discharge_date", "policy_start"}
BOOL_COLS = {"irdai_non_payable", "patient_visible"}

BOOTSTRAP_LOCK_ID = 884210


def _decode_row(row: dict | None) -> dict | None:
    if row is None:
        return None
    out = {}
    for k, v in row.items():
        if k in JSON_COLS and isinstance(v, str):
            out[k] = json.loads(v)
        elif k in DATE_COLS and isinstance(v, str):
            out[k] = date.fromisoformat(v[:10])
        elif k in BOOL_COLS and isinstance(v, int):
            out[k] = bool(v)
        else:
            out[k] = v
    return out


class SqliteCursor:
    def __init__(self, cur: sqlite3.Cursor):
        self._cur = cur

    def execute(self, sql: str, params=()):
        q = sql.replace("%s", "?")
        norm_params = []
        for p in params:
            if isinstance(p, (list, dict)):
                norm_params.append(json.dumps(p))
            elif isinstance(p, date):
                norm_params.append(p.isoformat())
            elif isinstance(p, bool):
                norm_params.append(1 if p else 0)
            else:
                norm_params.append(p)
        self._cur.execute(q, norm_params)
        return self

    def fetchone(self):
        row = self._cur.fetchone()
        return _decode_row(dict(row)) if row else None

    def fetchall(self):
        return [_decode_row(dict(r)) for r in self._cur.fetchall()]

    def __iter__(self):
        return iter(self.fetchall())


class SqliteConn:
    def __init__(self, path: Path):
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")

    def cursor(self):
        return SqliteCursor(self._conn.cursor())

    def execute(self, sql: str, params=()):
        return self.cursor().execute(sql, params)

    def commit(self):
        self._conn.commit()

    def close(self):
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, _val, _tb):
        if exc_type:
            self._conn.rollback()
        else:
            self._conn.commit()
        self.close()


ACTIVE_ENGINE = "postgresql"


def detect_engine() -> str:
    global ACTIVE_ENGINE
    if DB_BACKEND == "sqlite":
        ACTIVE_ENGINE = "sqlite"
        logger.info("Using SQLite database (%s)", SQLITE_PATH)
        return ACTIVE_ENGINE
    try:
        with psycopg.connect(DSN, connect_timeout=5):
            ACTIVE_ENGINE = "postgresql"
            logger.info("Connected to PostgreSQL successfully")
    except Exception as exc:
        if REQUIRE_POSTGRES:
            logger.error("REQUIRE_POSTGRES=1 and PostgreSQL connection failed: %s", exc)
            raise
        ACTIVE_ENGINE = "sqlite"
        logger.warning("PostgreSQL unavailable (%s); falling back to SQLite (%s)", exc, SQLITE_PATH)
    return ACTIVE_ENGINE


def get_conn():
    if ACTIVE_ENGINE == "sqlite":
        return SqliteConn(SQLITE_PATH)
    return psycopg.connect(DSN, row_factory=dict_row, connect_timeout=5)


def bootstrap_database(seed_fn):
    """Initialize schema and seed demo data safely across multi-worker startups."""
    engine = detect_engine()
    if engine == "postgresql":
        with get_conn() as conn:
            conn.execute("SELECT pg_advisory_lock(%s)", (BOOTSTRAP_LOCK_ID,))
            try:
                exists = conn.execute("SELECT to_regclass('public.claims') AS tbl").fetchone()["tbl"]
                if not exists:
                    logger.info("Applying PostgreSQL schema from %s", PG_SCHEMA)
                    conn.execute(PG_SCHEMA.read_text(encoding="utf-8"))
                seed_fn(conn.cursor())
                conn.commit()
            finally:
                conn.execute("SELECT pg_advisory_unlock(%s)", (BOOTSTRAP_LOCK_ID,))
                conn.commit()
    else:
        with SqliteConn(SQLITE_PATH) as conn:
            exists = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='claims'"
            ).fetchone()
            if not exists:
                logger.info("Applying SQLite schema from %s", SQLITE_SCHEMA)
                conn._conn.executescript(SQLITE_SCHEMA.read_text(encoding="utf-8"))
            seed_fn(conn.cursor())
            conn.commit()
