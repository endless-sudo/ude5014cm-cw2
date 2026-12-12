"""
app/db.py — Oracle 23ai Free connection pool & transaction helpers
UDE5014CM CW2 | Protocol v4 | Commit 604c45a
oracledb thin mode — no Instant Client required
"""

from __future__ import annotations
import os
import logging
from contextlib import contextmanager
from typing import Generator

import oracledb
from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)

# ── Connection parameters (from .env) ─────────────────────────────────────────
_HOST     = os.getenv("ORACLE_HOST",     "localhost")
_PORT     = int(os.getenv("ORACLE_PORT", "1521"))
_SERVICE  = os.getenv("ORACLE_SERVICE",  "FREEPDB1")
_USER     = os.getenv("ORACLE_USER",     "carbon_user")
_PASSWORD = os.getenv("ORACLE_PASSWORD", "")
_POOL_MIN = int(os.getenv("ORACLE_POOL_MIN", "2"))
_POOL_MAX = int(os.getenv("ORACLE_POOL_MAX", "10"))
_POOL_INC = int(os.getenv("ORACLE_POOL_INCREMENT", "1"))

# ── Module-level connection pool (singleton) ───────────────────────────────────
_pool: oracledb.ConnectionPool | None = None


def get_pool() -> oracledb.ConnectionPool:
    """Return the module-level connection pool, creating it on first call."""
    global _pool
    if _pool is None:
        # Thin mode: no Oracle Client libraries needed.
        # Do NOT call init_oracle_client() — that enables thick mode.
        _pool = oracledb.create_pool(
            user=_USER,
            password=_PASSWORD,
            dsn=f"{_HOST}:{_PORT}/{_SERVICE}",
            min=_POOL_MIN,
            max=_POOL_MAX,
            increment=_POOL_INC,
        )
        log.info("Oracle connection pool created: %s:%s/%s (min=%s max=%s)",
                 _HOST, _PORT, _SERVICE, _POOL_MIN, _POOL_MAX)
    return _pool


def close_pool() -> None:
    """Drain and close the connection pool (call at process shutdown)."""
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None
        log.info("Oracle connection pool closed.")


@contextmanager
def get_connection() -> Generator[oracledb.Connection, None, None]:
    """
    Context manager that acquires a connection from the pool.
    Commits on clean exit, rolls back on exception.
    """
    pool = get_pool()
    conn = pool.acquire()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        pool.release(conn)


@contextmanager
def get_cursor(conn: oracledb.Connection) -> Generator[oracledb.Cursor, None, None]:
    """Context manager around a cursor with automatic close."""
    cur = conn.cursor()
    try:
        yield cur
    finally:
        cur.close()


def execute_ddl_script(script_path: str) -> list[str]:
    """
    Execute a multi-statement SQL/PL/SQL script file.
    Splits on '/' (PL/SQL blocks) and ';' (DML/DDL).
    Returns a list of status messages.
    """
    with open(script_path, encoding="utf-8") as fh:
        raw = fh.read()

    messages: list[str] = []

    # Split on PL/SQL block terminators first (lines containing only '/')
    # then fall back to semicolon splitting for plain DDL.
    blocks = []
    current: list[str] = []
    for line in raw.splitlines():
        stripped = line.strip()
        if stripped == "/":
            if current:
                blocks.append("\n".join(current).strip())
                current = []
        else:
            current.append(line)
    if current:
        # process remaining as semicolon-delimited
        remainder = "\n".join(current)
        for stmt in remainder.split(";"):
            s = stmt.strip()
            if s and not s.startswith("--"):
                blocks.append(s)

    with get_connection() as conn:
        with get_cursor(conn) as cur:
            for block in blocks:
                b = block.strip()
                if not b or b.startswith("--") or b.startswith("/*"):
                    continue
                try:
                    cur.execute(b)
                    msg = f"OK: {b[:60].replace(chr(10),' ')}…"
                    messages.append(msg)
                    log.debug(msg)
                except oracledb.DatabaseError as exc:
                    err_msg = f"ERR ({exc}): {b[:60].replace(chr(10),' ')}…"
                    messages.append(err_msg)
                    log.warning(err_msg)

    return messages


def run_query(sql: str, params: dict | None = None) -> list[dict]:
    """
    Execute a SELECT query and return rows as list-of-dicts.
    params should be a dict of bind variables for oracledb named binds.
    """
    with get_connection() as conn:
        with get_cursor(conn) as cur:
            cur.execute(sql, params or {})
            cols = [d[0].lower() for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]


def execute_dml(sql: str, params: dict | None = None) -> int:
    """
    Execute a DML statement and return rowcount.
    Transaction is committed by the get_connection() context manager.
    """
    with get_connection() as conn:
        with get_cursor(conn) as cur:
            cur.execute(sql, params or {})
            return cur.rowcount


def executemany_dml(sql: str, params_list: list[dict]) -> int:
    """
    Execute a DML statement in batch mode (executemany).
    Returns total rowcount.
    """
    if not params_list:
        return 0
    with get_connection() as conn:
        with get_cursor(conn) as cur:
            cur.executemany(sql, params_list)
            return cur.rowcount


def health_check() -> bool:
    """Return True if Oracle is reachable, False otherwise."""
    try:
        rows = run_query("SELECT 1 FROM DUAL")
        return rows[0]["1"] == 1
    except Exception as exc:
        log.error("Oracle health check failed: %s", exc)
        return False

