import json
import os
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TypeVar

T = TypeVar("T")


_WRITE_VERBS = frozenset({"INSERT", "UPDATE", "DELETE", "REPLACE", "CREATE", "DROP", "ALTER"})


class MemoConnection(sqlite3.Connection):
    """Connection carrying a per-request memo of repeated read-only lookups.

    Any data write invalidates the memo so a same-connection read-after-write
    always observes fresh state.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.aqp_memo: dict[Any, Any] = {}

    def execute(self, sql: str, parameters: Any = (), /) -> sqlite3.Cursor:
        cursor = super().execute(sql, parameters)
        self._invalidate_if_write(sql)
        return cursor

    def executemany(self, sql: str, parameters: Any, /) -> sqlite3.Cursor:
        cursor = super().executemany(sql, parameters)
        self._invalidate_if_write(sql)
        return cursor

    def executescript(self, sql_script: str, /) -> sqlite3.Cursor:
        cursor = super().executescript(sql_script)
        self.aqp_memo.clear()
        return cursor

    def _invalidate_if_write(self, sql: str) -> None:
        if not self.aqp_memo:
            return
        head = sql.lstrip().split(maxsplit=1)[0].upper() if sql.strip() else ""
        if head in _WRITE_VERBS:
            self.aqp_memo.clear()


def memo[T](db: sqlite3.Connection, key: Any, loader: Callable[[], T]) -> T:
    """Cache loader() under key for the lifetime of this connection."""
    cache = getattr(db, "aqp_memo", None)
    if cache is None:
        return loader()
    if key not in cache:
        cache[key] = loader()
    return cache[key]  # type: ignore[no-any-return]


def database_path() -> Path:
    return Path(os.environ.get("AQP_DB", "data/aqp.sqlite3"))


@contextmanager
def connection(path: Path) -> Iterator[sqlite3.Connection]:
    db = sqlite3.connect(path, timeout=10, factory=MemoConnection)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        with db:
            yield db
    finally:
        db.close()


def migrate(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with connection(path) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE IF NOT EXISTS migrations (version TEXT PRIMARY KEY)")
        for script in sorted(Path(__file__).with_name("migrations").glob("*.sql")):
            db.execute("BEGIN IMMEDIATE")
            if not db.execute(
                "SELECT 1 FROM migrations WHERE version=?", (script.name,)
            ).fetchone():
                buf = ""
                for line in script.read_text(encoding="utf-8").splitlines(keepends=True):
                    buf += line
                    if sqlite3.complete_statement(buf):
                        stmt = buf.strip()
                        if stmt:
                            db.execute(stmt)
                        buf = ""
                if buf.strip():
                    db.execute(buf.strip())
                db.execute("INSERT INTO migrations VALUES (?)", (script.name,))
            db.commit()


def audit(
    db: sqlite3.Connection,
    actor: int | None,
    action: str,
    target: str,
    outcome: str = "success",
    details: dict[str, object] | None = None,
) -> None:
    def redact(value: object) -> object:
        sensitive = {
            "password",
            "password_hash",
            "token",
            "api_key",
            "secret",
            "content",
            "text",
            "body",
            "raw",
            "student_number",
            "name",
        }
        if isinstance(value, dict):
            return {
                key: redact(item)
                for key, item in value.items()
                if str(key).lower() not in sensitive
            }
        if isinstance(value, list):
            return [redact(item) for item in value]
        return value

    db.execute(
        "INSERT INTO audit(actor_id,action,target,outcome,created_at,details) VALUES (?,?,?,?,?,?)",
        (
            actor,
            action,
            target,
            outcome,
            int(time.time()),
            json.dumps(redact(details or {})),
        ),
    )
