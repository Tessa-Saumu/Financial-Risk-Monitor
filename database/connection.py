"""SQLite connections for V2: foreign keys on, clear lock errors, one transaction per block."""
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager

LOCK_TIMEOUT_SECONDS = 30


@contextmanager
def connect(db_path: str, timeout: float = LOCK_TIMEOUT_SECONDS) -> Iterator[sqlite3.Connection]:
    """Yield a connection with manual transactions and enforced foreign keys."""
    conn = sqlite3.connect(db_path, timeout=timeout, isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        yield conn
    except sqlite3.OperationalError as exc:
        if "locked" in str(exc).lower():
            raise sqlite3.OperationalError(
                f"'{db_path}' is locked. Close other programs using it (Power BI, DB Browser, Jupyter) and rerun."
            ) from exc
        raise
    finally:
        conn.close()


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """Commit everything in the block, or nothing."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
