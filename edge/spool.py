"""Persistent local storage for immutable v1 CSV and manifest pairs."""

from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
import sqlite3


Stream = tuple[str, str, str]  # machine_id, experiment_id, stream_id


@dataclass(frozen=True)
class Position:
    block_seq: int = 0
    sample_seq: int = 0
    last_timestamp_ns: int | None = None


class Spool:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        try:
            self._db.execute("PRAGMA synchronous = FULL")
            # Store nanoseconds as text to retain the full v1 UTC range beyond SQLite's signed integer range.
            self._db.execute("""
                CREATE TABLE IF NOT EXISTS blocks (
                    machine_id TEXT NOT NULL,
                    experiment_id TEXT NOT NULL,
                    stream_id TEXT NOT NULL,
                    block_seq INTEGER NOT NULL,
                    last_sample_seq INTEGER NOT NULL,
                    last_timestamp_ns TEXT NOT NULL,
                    raw_csv BLOB NOT NULL,
                    manifest_json BLOB NOT NULL,
                    PRIMARY KEY (machine_id, experiment_id, stream_id, block_seq)
                ) WITHOUT ROWID
            """)
        except Exception:
            self._db.close()
            raise

    def __enter__(self) -> "Spool":
        return self

    def __exit__(self, *_: object) -> None:
        self._db.close()

    def position(self, stream: Stream) -> Position:
        row = self._db.execute("""
            SELECT block_seq, last_sample_seq, last_timestamp_ns FROM blocks
            WHERE machine_id = ? AND experiment_id = ? AND stream_id = ?
            ORDER BY block_seq DESC LIMIT 1
        """, stream).fetchone()
        return Position(row[0] + 1, row[1] + 1, int(row[2])) if row else Position()

    def blocks(self, stream: Stream, *, before: int = 2**53) -> Iterator[tuple[bytes, bytes]]:
        """Yield CSV and manifest bytes in block order, up to an optional exclusive checkpoint."""
        with closing(self._db.execute("""
            SELECT raw_csv, manifest_json FROM blocks
            WHERE machine_id = ? AND experiment_id = ? AND stream_id = ? AND block_seq < ?
            ORDER BY block_seq
        """, (*stream, before))) as cursor:
            yield from cursor

    def append(self, stream: Stream, expected: Position, last_sample_seq: int, last_timestamp_ns: int,
               raw_csv: bytes, manifest_json: bytes) -> None:
        """Commit the pair and its resume position together, guarded against a stale writer."""
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            if self.position(stream) != expected:
                raise ValueError("Spool advanced during capture. Restart to use the committed position.")
            self._db.execute("INSERT INTO blocks VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (
                *stream, expected.block_seq, last_sample_seq, str(last_timestamp_ns), raw_csv, manifest_json,
            ))
