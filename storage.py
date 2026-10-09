"""
Shared JSON persistence layer used by every API implementation.

Design
------
* One JSON file per collection inside ``db/`` (users.json, teams.json, ...).
* Each file holds ``{id: record}`` and is loaded into memory once at start-up,
  so reads are O(1) dictionary lookups and never touch the disk.
* Writes update memory first, then atomically persist (temp file + ``os.replace``),
  so a crash mid-write can never leave a half-written / corrupt file.
* Uniqueness constraints (single or composite, e.g. ``(team_id, name)``) are
  enforced through in-memory indexes, making duplicate checks O(1) instead of
  a full scan.
* A re-entrant lock per collection makes operations thread-safe (Django's dev
  server and most WSGI servers are multi-threaded).
* Callers always receive *copies*, so mutating a returned dict can never
  silently corrupt the stored state.

Assumption: a single server process owns ``db/`` (no cross-process locking).
"""
import copy
import json
import os
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from exceptions import DuplicateError, NotFoundError

DB_DIR = Path(__file__).resolve().parent / "db"


def utc_now_iso() -> str:
    """Current UTC time as an ISO-8601 string, e.g. 2026-10-09T06:30:00+00:00."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id() -> str:
    return uuid.uuid4().hex


class Collection:
    """A persisted, indexed set of JSON records keyed by id."""

    def __init__(self, name: str, unique: Iterable[Sequence[str]] = (), db_dir: Path = DB_DIR):
        self.name = name
        self._path = Path(db_dir) / f"{name}.json"
        self._unique: List[Tuple[str, ...]] = [tuple(fields) for fields in unique]
        self._lock = threading.RLock()
        self._records: Dict[str, dict] = {}
        self._indexes: Dict[Tuple[str, ...], Dict[tuple, str]] = {}
        self._load()

    # ------------------------------------------------------------------ reads
    def get(self, record_id: str) -> dict:
        """Return a copy of the record, or raise NotFoundError."""
        with self._lock:
            record = self._records.get(record_id)
            if record is None:
                raise NotFoundError(f"{self.name[:-1].capitalize()} '{record_id}' not found")
            return copy.deepcopy(record)

    def exists(self, record_id: str) -> bool:
        with self._lock:
            return record_id in self._records

    def all(self) -> List[dict]:
        """All records in insertion order."""
        with self._lock:
            return [copy.deepcopy(r) for r in self._records.values()]

    def filter(self, predicate: Optional[Callable[[dict], bool]] = None, **equals: Any) -> List[dict]:
        """Records matching every ``field=value`` pair and the optional predicate."""
        with self._lock:
            return [
                copy.deepcopy(r)
                for r in self._records.values()
                if all(r.get(k) == v for k, v in equals.items()) and (predicate is None or predicate(r))
            ]

    # ----------------------------------------------------------------- writes
    def insert(self, record: dict) -> str:
        """Store a new record (an id is generated if absent) and return its id."""
        with self._lock:
            record = copy.deepcopy(record)
            record_id = record.setdefault("id", new_id())
            if record_id in self._records:
                raise DuplicateError(f"{self.name} id '{record_id}' already exists")
            self._check_unique(record, ignore_id=None)
            self._records[record_id] = record
            self._index_add(record)
            self._persist_or_rollback()
            return record_id

    def update(self, record_id: str, changes: dict) -> dict:
        """Merge ``changes`` into an existing record; returns the updated copy."""
        with self._lock:
            old = self._records.get(record_id)
            if old is None:
                raise NotFoundError(f"{self.name[:-1].capitalize()} '{record_id}' not found")
            new = {**old, **copy.deepcopy(changes), "id": record_id}
            self._check_unique(new, ignore_id=record_id)
            self._index_remove(old)
            self._records[record_id] = new
            self._index_add(new)
            self._persist_or_rollback()
            return copy.deepcopy(new)

    def delete(self, record_id: str) -> None:
        with self._lock:
            old = self._records.pop(record_id, None)
            if old is None:
                raise NotFoundError(f"{self.name[:-1].capitalize()} '{record_id}' not found")
            self._index_remove(old)
            self._persist_or_rollback()

    # --------------------------------------------------------------- internals
    @staticmethod
    def _key(record: dict, fields: Tuple[str, ...]) -> tuple:
        return tuple(record.get(f) for f in fields)

    def _check_unique(self, record: dict, ignore_id: Optional[str]) -> None:
        for fields in self._unique:
            owner = self._indexes[fields].get(self._key(record, fields))
            if owner is not None and owner != ignore_id:
                raise DuplicateError(f"{' + '.join(fields)} must be unique in {self.name}")

    def _index_add(self, record: dict) -> None:
        for fields in self._unique:
            self._indexes[fields][self._key(record, fields)] = record["id"]

    def _index_remove(self, record: dict) -> None:
        for fields in self._unique:
            self._indexes[fields].pop(self._key(record, fields), None)

    def _load(self) -> None:
        with self._lock:
            self._records = {}
            self._indexes = {fields: {} for fields in self._unique}
            if self._path.exists() and self._path.stat().st_size > 0:
                with open(self._path, "r", encoding="utf-8") as fh:
                    self._records = json.load(fh)
            for record in self._records.values():
                self._index_add(record)

    def _persist_or_rollback(self) -> None:
        """Atomically write to disk; if that fails restore memory from the last good file."""
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(dir=self._path.parent, suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(self._records, fh, indent=2)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp_name, self._path)
            except BaseException:
                if os.path.exists(tmp_name):
                    os.remove(tmp_name)
                raise
        except BaseException:
            self._load()
            raise


class Database:
    """Registry of every collection, with the uniqueness rules from the spec."""

    def __init__(self, db_dir: Path = DB_DIR):
        self.users = Collection("users", unique=[("name",)], db_dir=db_dir)
        self.teams = Collection("teams", unique=[("name",)], db_dir=db_dir)
        self.boards = Collection("boards", unique=[("team_id", "name")], db_dir=db_dir)
        self.tasks = Collection("tasks", unique=[("board_id", "title")], db_dir=db_dir)


# Module-level singleton: every API class shares the same in-memory state.
db = Database()
