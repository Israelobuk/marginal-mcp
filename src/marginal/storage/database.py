"""Single-owner DuckDB connection and checksummed schema migrations."""

from __future__ import annotations

import hashlib
import os
import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, BinaryIO, Self, cast

import duckdb

from marginal.errors import DomainError, ErrorCode

_MIGRATION_NAME = re.compile(r"^(\d+)_.*\.sql$")


class Database:
    """Own one connection, serialize access, and apply immutable migrations."""

    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        self._lock = threading.RLock()
        self._depth = 0
        self._closed = False
        self._database_lock_file: BinaryIO | None = None
        self._lock_path: Path | None = None
        if self.path != ":memory:":
            db_path = Path(self.path).expanduser().resolve()
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self.path = str(db_path)
            self._lock_path = db_path.with_suffix(db_path.suffix + ".owner.lock")
            self._acquire_file_lock()
        try:
            self._connection = duckdb.connect(self.path)
            self._connection.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations "
                "(version INTEGER PRIMARY KEY, checksum VARCHAR NOT NULL, applied_at TIMESTAMPTZ NOT NULL DEFAULT current_timestamp)"
            )
            self._apply_migrations()
        except BaseException as exc:
            if hasattr(self, "_connection"):
                self._connection.close()
            self._release_file_lock()
            if isinstance(exc, DomainError):
                raise
            message = (
                "database is locked by another process"
                if "lock" in str(exc).lower()
                else "could not initialize database"
            )
            raise DomainError(ErrorCode.STORAGE_ERROR, message) from exc

    def _acquire_file_lock(self) -> None:
        """Hold a nonblocking OS advisory lock; stale files are harmless."""
        assert self._lock_path is not None
        lock_file = self._lock_path.open("a+b")
        try:
            if os.name == "nt":
                import msvcrt

                lock_module = cast(Any, msvcrt)
                lock_file.seek(0)
                if lock_file.read(1) == b"":
                    lock_file.write(b"\0")
                    lock_file.flush()
                lock_file.seek(0)
                lock_module.locking(lock_file.fileno(), lock_module.LK_NBLCK, 1)
            else:
                import fcntl

                lock_module = cast(Any, fcntl)
                lock_module.flock(
                    lock_file.fileno(), lock_module.LOCK_EX | lock_module.LOCK_NB
                )
        except OSError as exc:
            lock_file.close()
            raise DomainError(
                ErrorCode.STORAGE_ERROR,
                "database is locked by another process",
            ) from exc
        self._database_lock_file = lock_file

    def _release_file_lock(self) -> None:
        lock_file = self._database_lock_file
        if lock_file is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                lock_module = cast(Any, msvcrt)
                lock_file.seek(0)
                lock_module.locking(lock_file.fileno(), lock_module.LK_UNLCK, 1)
            else:
                import fcntl

                lock_module = cast(Any, fcntl)
                lock_module.flock(lock_file.fileno(), lock_module.LOCK_UN)
        finally:
            lock_file.close()
            self._database_lock_file = None

    def _apply_migrations(self) -> None:
        folder = Path(__file__).parent / "migrations"
        migrations: list[tuple[int, Path]] = []
        for path in folder.glob("*.sql"):
            match = _MIGRATION_NAME.fullmatch(path.name)
            if match:
                migrations.append((int(match.group(1)), path))
        migrations.sort()
        applied_rows = self._connection.execute(
            "SELECT version, checksum FROM schema_migrations ORDER BY version"
        ).fetchall()
        applied = {int(version): checksum for version, checksum in applied_rows}
        available_versions = {version for version, _ in migrations}
        if not set(applied).issubset(available_versions):
            raise DomainError(
                ErrorCode.STORAGE_ERROR,
                "database contains a migration unavailable in this package",
            )
        for version, path in migrations:
            sql = path.read_text(encoding="utf-8")
            checksum = hashlib.sha256(sql.encode("utf-8")).hexdigest()
            if version in applied:
                if applied[version] != checksum:
                    raise DomainError(
                        ErrorCode.STORAGE_ERROR,
                        f"applied migration {version} checksum does not match",
                    )
                continue
            if version != len(applied) + 1:
                raise DomainError(
                    ErrorCode.STORAGE_ERROR, "database migration sequence has a gap"
                )
            self._connection.execute("BEGIN TRANSACTION")
            try:
                for statement in sql.split(";"):
                    if statement.strip():
                        self._connection.execute(statement)
                self._connection.execute(
                    "INSERT INTO schema_migrations(version, checksum) VALUES (?, ?)",
                    [version, checksum],
                )
                self._connection.execute("COMMIT")
                applied[version] = checksum
            except BaseException:
                self._connection.execute("ROLLBACK")
                raise

    @contextmanager
    def transaction(self, *, write: bool = True) -> Iterator[duckdb.DuckDBPyConnection]:
        """Yield the owned connection inside a serialized (possibly nested) transaction."""
        if self._closed:
            raise DomainError(ErrorCode.STORAGE_ERROR, "database is closed")
        self._lock.acquire()
        outermost = self._depth == 0
        self._depth += 1
        try:
            if outermost:
                self._connection.execute("BEGIN TRANSACTION")
            yield self._connection
            if outermost:
                self._connection.execute("COMMIT")
        except BaseException as exc:
            if outermost:
                try:
                    self._connection.execute("ROLLBACK")
                except duckdb.Error:
                    pass
            if isinstance(exc, DomainError):
                raise
            if not isinstance(exc, Exception):
                raise
            raise DomainError(
                ErrorCode.STORAGE_ERROR, "database transaction failed"
            ) from exc
        finally:
            self._depth -= 1
            self._lock.release()

    def close(self) -> None:
        """Close the sole connection and release this process's ownership lock."""
        with self._lock:
            if self._closed:
                return
            if self._depth:
                raise DomainError(
                    ErrorCode.STORAGE_ERROR, "cannot close during a transaction"
                )
            self._connection.close()
            self._closed = True
            self._release_file_lock()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
