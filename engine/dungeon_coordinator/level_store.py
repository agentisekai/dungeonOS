"""A per-run SQLite store for room inputs and outputs."""

import hashlib
import json
import sqlite3
import threading
import time


class NotReadable(Exception):
    """The reader cannot access this cell."""


class NotWrittenYet(Exception):
    """The reader has access, but the cell is empty."""


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _now():
    return time.time()


class LevelStore:
    """Store one workflow run. Keep the database connection private to the engine."""

    def __init__(self, path):
        self._lock = threading.RLock()
        self.connection = sqlite3.connect(
            str(path), isolation_level=None, check_same_thread=False
        )
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        if str(path) != ":memory:":
            self.connection.execute("PRAGMA journal_mode = WAL")
        self.connection.executescript("""
            CREATE TABLE IF NOT EXISTS settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                sealed INTEGER NOT NULL CHECK (sealed IN (0, 1))
            );
            INSERT OR IGNORE INTO settings VALUES (1, 0);

            CREATE TABLE IF NOT EXISTS cells (
                name TEXT PRIMARY KEY,
                writer TEXT NOT NULL,
                kind TEXT NOT NULL CHECK (kind IN ('output', 'starter', 'reference')),
                sha256 TEXT REFERENCES blobs(sha256),
                size INTEGER,
                written_at REAL,
                receipt TEXT,
                CHECK (
                    (sha256 IS NULL AND size IS NULL AND written_at IS NULL
                     AND receipt IS NULL)
                    OR
                    (sha256 IS NOT NULL AND size IS NOT NULL AND size >= 0
                     AND written_at IS NOT NULL)
                ),
                CHECK (kind != 'output' OR sha256 IS NULL OR
                       (receipt IS NOT NULL AND json_valid(receipt) AND
                        json_type(receipt, '$.exit_code') = 'integer' AND
                        json_extract(receipt, '$.exit_code') = 0))
            );

            CREATE TABLE IF NOT EXISTS readers (
                cell TEXT NOT NULL REFERENCES cells(name),
                reader TEXT NOT NULL,
                PRIMARY KEY (cell, reader)
            );

            CREATE TABLE IF NOT EXISTS blobs (
                sha256 TEXT PRIMARY KEY,
                data BLOB NOT NULL
            );

            CREATE TABLE IF NOT EXISTS pieces (
                cell TEXT NOT NULL REFERENCES cells(name),
                position INTEGER NOT NULL,
                id TEXT NOT NULL,
                text TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                tags TEXT NOT NULL,
                source TEXT,
                PRIMARY KEY (cell, id),
                UNIQUE (cell, position)
            );

            CREATE TABLE IF NOT EXISTS attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cell TEXT NOT NULL REFERENCES cells(name),
                writer TEXT NOT NULL,
                data BLOB NOT NULL,
                sha256 TEXT NOT NULL,
                reason TEXT NOT NULL,
                at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS event_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                at REAL NOT NULL,
                action TEXT NOT NULL CHECK (action IN (
                    'declare', 'seal', 'write', 'read', 'read_refused',
                    'failed_attempt'
                )),
                cell TEXT,
                who TEXT,
                sha256 TEXT
            );

            CREATE TRIGGER IF NOT EXISTS cells_no_insert_after_seal
            BEFORE INSERT ON cells
            WHEN (SELECT sealed FROM settings WHERE id = 1) = 1
            BEGIN SELECT RAISE(ABORT, 'store is sealed'); END;

            CREATE TRIGGER IF NOT EXISTS cells_no_delete
            BEFORE DELETE ON cells
            BEGIN SELECT RAISE(ABORT, 'cells cannot be deleted'); END;

            CREATE TRIGGER IF NOT EXISTS cells_update_guard
            BEFORE UPDATE ON cells
            WHEN OLD.sha256 IS NOT NULL
                 OR NEW.name IS NOT OLD.name
                 OR NEW.writer IS NOT OLD.writer
                 OR NEW.kind IS NOT OLD.kind
                 OR NEW.sha256 IS NULL
                 OR (OLD.kind = 'output' AND
                     (SELECT sealed FROM settings WHERE id = 1) = 0)
            BEGIN SELECT RAISE(ABORT, 'cell cannot be changed'); END;

            CREATE TRIGGER IF NOT EXISTS readers_insert_guard
            BEFORE INSERT ON readers
            WHEN (SELECT sealed FROM settings WHERE id = 1) = 1
                 OR NEW.reader = (SELECT writer FROM cells WHERE name = NEW.cell)
            BEGIN SELECT RAISE(ABORT, 'reader cannot be added'); END;

            CREATE TRIGGER IF NOT EXISTS readers_update_guard
            BEFORE UPDATE ON readers
            BEGIN SELECT RAISE(ABORT, 'readers cannot be changed'); END;

            CREATE TRIGGER IF NOT EXISTS readers_delete_guard
            BEFORE DELETE ON readers
            WHEN (SELECT sealed FROM settings WHERE id = 1) = 1
            BEGIN SELECT RAISE(ABORT, 'store is sealed'); END;

            CREATE TRIGGER IF NOT EXISTS settings_guard
            BEFORE UPDATE ON settings
            WHEN OLD.sealed = 1 OR NEW.id != 1 OR NEW.sealed != 1
            BEGIN SELECT RAISE(ABORT, 'seal cannot be undone'); END;

            CREATE TRIGGER IF NOT EXISTS settings_no_delete
            BEFORE DELETE ON settings
            BEGIN SELECT RAISE(ABORT, 'settings cannot be deleted'); END;

            CREATE TRIGGER IF NOT EXISTS blobs_no_update
            BEFORE UPDATE ON blobs
            BEGIN SELECT RAISE(ABORT, 'blobs cannot be changed'); END;
            CREATE TRIGGER IF NOT EXISTS blobs_no_delete
            BEFORE DELETE ON blobs
            BEGIN SELECT RAISE(ABORT, 'blobs cannot be deleted'); END;

            CREATE TRIGGER IF NOT EXISTS pieces_insert_guard
            BEFORE INSERT ON pieces
            WHEN (SELECT sha256 FROM cells WHERE name = NEW.cell) IS NOT NULL
            BEGIN SELECT RAISE(ABORT, 'written pieces cannot be changed'); END;
            CREATE TRIGGER IF NOT EXISTS pieces_no_update
            BEFORE UPDATE ON pieces
            BEGIN SELECT RAISE(ABORT, 'pieces cannot be changed'); END;
            CREATE TRIGGER IF NOT EXISTS pieces_no_delete
            BEFORE DELETE ON pieces
            BEGIN SELECT RAISE(ABORT, 'pieces cannot be deleted'); END;

            CREATE TRIGGER IF NOT EXISTS events_no_update
            BEFORE UPDATE ON event_log
            BEGIN SELECT RAISE(ABORT, 'events cannot be changed'); END;
            CREATE TRIGGER IF NOT EXISTS events_no_delete
            BEFORE DELETE ON event_log
            BEGIN SELECT RAISE(ABORT, 'events cannot be deleted'); END;

            CREATE TRIGGER IF NOT EXISTS attempts_no_update
            BEFORE UPDATE ON attempts
            BEGIN SELECT RAISE(ABORT, 'attempts cannot be changed'); END;
            CREATE TRIGGER IF NOT EXISTS attempts_no_delete
            BEFORE DELETE ON attempts
            BEGIN SELECT RAISE(ABORT, 'attempts cannot be deleted'); END;
        """)

    def close(self):
        """Close the store after all callers have stopped."""
        with self._lock:
            self.connection.close()

    def _event(self, action, cell=None, who=None, sha256=None):
        self.connection.execute(
            "INSERT INTO event_log(at, action, cell, who, sha256) VALUES (?, ?, ?, ?, ?)",
            (_now(), action, cell, who, sha256),
        )

    def _transaction(self, operation):
        with self._lock:
            self.connection.execute("BEGIN IMMEDIATE")
            try:
                result = operation()
                self.connection.execute("COMMIT")
                return result
            except BaseException:
                self.connection.execute("ROLLBACK")
                raise

    def declare_cell(self, cell, writer, readers, *, kind="output"):
        """Declare a cell and its complete set of readers."""
        if not isinstance(cell, str) or not cell:
            raise ValueError("cell must be a nonempty string")
        if not isinstance(writer, str) or not writer:
            raise ValueError("writer must be a nonempty string")
        if kind not in ("output", "starter", "reference"):
            raise ValueError("invalid kind")
        readers = list(readers)
        if any(not isinstance(r, str) or not r for r in readers):
            raise ValueError("readers must be nonempty strings")
        if len(set(readers)) != len(readers):
            raise ValueError("duplicate reader")
        if writer in readers:
            raise ValueError("writer cannot be a reader")

        def declare():
            sealed = self.connection.execute(
                "SELECT sealed FROM settings WHERE id = 1"
            ).fetchone()[0]
            if sealed:
                raise ValueError("store is sealed")
            old = self.connection.execute(
                "SELECT writer, kind FROM cells WHERE name = ?", (cell,)
            ).fetchone()
            if old:
                existing = {
                    row[0] for row in self.connection.execute(
                        "SELECT reader FROM readers WHERE cell = ?", (cell,)
                    )
                }
                if old["writer"] != writer or old["kind"] != kind or existing != set(readers):
                    raise ValueError("cell declaration differs")
                return
            self.connection.execute(
                "INSERT INTO cells(name, writer, kind) VALUES (?, ?, ?)",
                (cell, writer, kind),
            )
            self.connection.executemany(
                "INSERT INTO readers(cell, reader) VALUES (?, ?)",
                [(cell, reader) for reader in readers],
            )
            self._event("declare", cell, writer)
        self._transaction(declare)

    def seal(self):
        """Finish declarations. Calling this again has no effect."""
        def do_seal():
            if not self.connection.execute(
                "SELECT sealed FROM settings WHERE id = 1"
            ).fetchone()[0]:
                self.connection.execute("UPDATE settings SET sealed = 1 WHERE id = 1")
                self._event("seal")
        self._transaction(do_seal)

    def write_cell(self, cell, writer, data, *, gate_receipt=None, pieces=None):
        """Write a declared cell once and return its fingerprint."""
        if not isinstance(data, bytes):
            raise TypeError("data must be bytes")
        if gate_receipt is not None and not isinstance(gate_receipt, dict):
            raise TypeError("gate_receipt must be a dict")
        receipt = None if gate_receipt is None else json.dumps(
            gate_receipt, allow_nan=False, sort_keys=True
        )
        prepared = []
        ids = set()
        for piece in pieces or []:
            if not isinstance(piece, dict):
                raise TypeError("each piece must be a dict")
            piece_id, text = piece["id"], piece["text"]
            if not isinstance(piece_id, str) or not isinstance(text, str):
                raise TypeError("piece id and text must be strings")
            if piece_id in ids:
                raise ValueError("duplicate piece id")
            ids.add(piece_id)
            tags = piece.get("tags", [])
            source = piece.get("source")
            if not isinstance(tags, list) or any(not isinstance(t, str) for t in tags):
                raise TypeError("piece tags must be a list of strings")
            if source is not None and not isinstance(source, str):
                raise TypeError("piece source must be a string or None")
            prepared.append((piece_id, text, _digest(text.encode("utf-8")),
                             json.dumps(tags, allow_nan=False), source))
        fingerprint = _digest(data)

        def write():
            row = self.connection.execute(
                "SELECT writer, kind, sha256 FROM cells WHERE name = ?", (cell,)
            ).fetchone()
            if row is None:
                raise ValueError("cell is not declared")
            if row["writer"] != writer:
                raise ValueError("wrong writer")
            if row["sha256"] is not None:
                raise ValueError("cell is already written")
            if row["kind"] == "output":
                if not self.connection.execute(
                    "SELECT sealed FROM settings WHERE id = 1"
                ).fetchone()[0]:
                    raise ValueError("store is not sealed")
                if (gate_receipt is None or
                        type(gate_receipt.get("exit_code")) is not int or
                        gate_receipt["exit_code"] != 0):
                    raise ValueError("output needs a successful gate receipt")
            self.connection.execute(
                "INSERT OR IGNORE INTO blobs(sha256, data) VALUES (?, ?)",
                (fingerprint, data),
            )
            stored = self.connection.execute(
                "SELECT data FROM blobs WHERE sha256 = ?", (fingerprint,)
            ).fetchone()[0]
            if stored != data:
                raise ValueError("fingerprint collision or corrupted blob")
            self.connection.executemany(
                "INSERT INTO pieces(cell, position, id, text, sha256, tags, source) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(cell, i, *piece) for i, piece in enumerate(prepared)],
            )
            self.connection.execute(
                "UPDATE cells SET sha256 = ?, size = ?, written_at = ?, receipt = ? "
                "WHERE name = ?",
                (fingerprint, len(data), _now(), receipt, cell),
            )
            self._event("write", cell, writer, fingerprint)
            return fingerprint
        return self._transaction(write)

    def record_failed_attempt(self, cell, writer, data, reason):
        """Keep a refused answer apart from cell results."""
        if not isinstance(data, bytes):
            raise TypeError("data must be bytes")
        if not isinstance(reason, str):
            raise TypeError("reason must be a string")

        def record():
            row = self.connection.execute(
                "SELECT writer FROM cells WHERE name = ?", (cell,)
            ).fetchone()
            if row is None:
                raise ValueError("cell is not declared")
            if row["writer"] != writer:
                raise ValueError("wrong writer")
            fingerprint = _digest(data)
            cursor = self.connection.execute(
                "INSERT INTO attempts(cell, writer, data, sha256, reason, at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (cell, writer, data, fingerprint, reason, _now()),
            )
            self._event("failed_attempt", cell, writer, fingerprint)
            return cursor.lastrowid
        return self._transaction(record)

    def _read(self, cell, reader, want_pieces):
        def read():
            row = self.connection.execute(
                "SELECT c.sha256 FROM cells c JOIN readers r ON r.cell = c.name "
                "WHERE c.name = ? AND r.reader = ?", (cell, reader)
            ).fetchone()
            if row is None:
                self._event("read_refused", cell, reader)
                return "refused", None
            if row["sha256"] is None:
                self._event("read_refused", cell, reader)
                return "unwritten", None
            fingerprint = row["sha256"]
            if want_pieces:
                result = []
                for piece in self.connection.execute(
                    "SELECT id, text, sha256, tags, source FROM pieces "
                    "WHERE cell = ? ORDER BY position", (cell,)
                ):
                    item = dict(piece)
                    item["tags"] = json.loads(item["tags"])
                    result.append(item)
            else:
                result = self.connection.execute(
                    "SELECT data FROM blobs WHERE sha256 = ?", (fingerprint,)
                ).fetchone()[0]
            self._event("read", cell, reader, fingerprint)
            return "ok", result

        status, result = self._transaction(read)
        if status == "refused":
            raise NotReadable("cell is not readable")
        if status == "unwritten":
            raise NotWrittenYet("cell is not written yet")
        return result

    def read_cell(self, cell, reader):
        """Read bytes as a named reader."""
        return self._read(cell, reader, False)

    def read_pieces(self, cell, reader):
        """Read pieces in their original order as a named reader."""
        return self._read(cell, reader, True)

    def readable_cells(self, reader):
        """List only cells granted to this reader, including empty cells."""
        with self._lock:
            return [row[0] for row in self.connection.execute(
                "SELECT cell FROM readers WHERE reader = ? ORDER BY cell", (reader,)
            )]

    def cell_info(self, cell):
        """Return cell details for the engine and owner's console only."""
        with self._lock:
            row = self.connection.execute(
                "SELECT name, writer, kind, sha256, size, written_at "
                "FROM cells WHERE name = ?", (cell,)
            ).fetchone()
            if row is None:
                raise KeyError(cell)
            info = dict(row)
            info["written"] = info["sha256"] is not None
            info["readers"] = [r[0] for r in self.connection.execute(
                "SELECT reader FROM readers WHERE cell = ? ORDER BY reader", (cell,)
            )]
            return info

    def all_cells(self):
        """Return all cell details for the engine and owner's console only."""
        with self._lock:
            names = [r[0] for r in self.connection.execute(
                "SELECT name FROM cells ORDER BY name"
            )]
            return [self.cell_info(name) for name in names]

    def failed_attempts(self, cell=None):
        """Return refused answers for the engine and owner's console only."""
        with self._lock:
            sql = "SELECT id, cell, writer, data, sha256, reason, at FROM attempts"
            args = ()
            if cell is not None:
                sql += " WHERE cell = ?"
                args = (cell,)
            return [dict(row) for row in self.connection.execute(sql + " ORDER BY id", args)]

    def events(self, since_id=0):
        """Return audit events for the engine and owner's console only."""
        with self._lock:
            return [dict(row) for row in self.connection.execute(
                "SELECT id, at, action, cell, who, sha256 FROM event_log "
                "WHERE id > ? ORDER BY id", (since_id,)
            )]

    def verify(self):
        """Check stored blob and piece fingerprints."""
        problems = []
        with self._lock:
            for row in self.connection.execute("SELECT sha256, data FROM blobs"):
                if _digest(row["data"]) != row["sha256"]:
                    problems.append("blob fingerprint mismatch: " + row["sha256"])
            for row in self.connection.execute(
                "SELECT cell, id, text, sha256 FROM pieces ORDER BY cell, position"
            ):
                if _digest(row["text"].encode("utf-8")) != row["sha256"]:
                    problems.append("piece fingerprint mismatch: " + row["cell"] + "/" + row["id"])
        return problems

    def provenance(self, cell):
        """Return a result's read history for the engine and owner's console only."""
        with self._lock:
            row = self.connection.execute(
                "SELECT writer, kind, sha256, receipt FROM cells WHERE name = ?", (cell,)
            ).fetchone()
            if row is None:
                raise KeyError(cell)
            if row["sha256"] is None:
                raise NotWrittenYet("cell is not written yet")
            write = self.connection.execute(
                "SELECT id FROM event_log WHERE action = 'write' AND cell = ? "
                "ORDER BY id LIMIT 1", (cell,)
            ).fetchone()
            reads = [dict(r) for r in self.connection.execute(
                "SELECT cell, sha256 FROM event_log "
                "WHERE action = 'read' AND who = ? AND id < ? ORDER BY id",
                (row["writer"], write["id"]),
            )]
            return {
                "sha256": row["sha256"],
                "writer": row["writer"],
                "kind": row["kind"],
                "gate_receipt": json.loads(row["receipt"]) if row["receipt"] else None,
                "read_before_write": reads,
            }
