"""
Concrete implementations of UserBase, TeamBase and ProjectBoardBase.

All three classes share one JSON-backed ``Database`` (see storage.py), so state
created through one API (e.g. a user) is visible to the others (e.g. teams).

Conventions
-----------
* Every API takes / returns JSON *strings*; ``_parse`` and ``_dump`` are the
  only places that touch serialisation.
* Invalid input raises ``ValidationError``, missing entities ``NotFoundError``,
  uniqueness clashes ``DuplicateError`` and illegal state changes ``StateError``
  (all in exceptions.py). Nothing is persisted when an exception is raised.
* Operations that read-then-write across collections run under one service
  lock (``@_atomic``) so concurrent requests cannot break invariants such as
  "a board can only be closed when all tasks are COMPLETE".
"""
import functools
import json
import re
import textwrap
import threading
from datetime import datetime
from itertools import zip_longest
from pathlib import Path
from typing import Any, Dict, List

from exceptions import NotFoundError, StateError, ValidationError
from project_board_base import ProjectBoardBase
from storage import Database, db, utc_now_iso
from team_base import TeamBase
from user_base import UserBase

# --------------------------------------------------------------------------- constants
NAME_MAX = 64
DESCRIPTION_MAX = 128
MAX_TEAM_USERS = 50

BOARD_OPEN, BOARD_CLOSED = "OPEN", "CLOSED"
TASK_STATUSES = ("OPEN", "IN_PROGRESS", "COMPLETE")

OUT_DIR = Path(__file__).resolve().parent / "out"

_WRITE_LOCK = threading.RLock()


def _atomic(fn):
    """Serialise compound read-modify-write operations."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with _WRITE_LOCK:
            return fn(*args, **kwargs)

    return wrapper


# --------------------------------------------------------------------------- helpers
def _parse(request: str) -> dict:
    try:
        data = json.loads(request)
    except (TypeError, ValueError):
        raise ValidationError("Request must be a valid JSON string")
    if not isinstance(data, dict):
        raise ValidationError("Request must be a JSON object")
    return data


def _dump(payload: Any) -> str:
    return json.dumps(payload)


def _text(data: dict, field: str, max_len: int, required: bool = True, default: str = "") -> str:
    """Validated, stripped string field."""
    value = data.get(field)
    if value is None:
        if required:
            raise ValidationError(f"'{field}' is required")
        return default
    if not isinstance(value, str):
        raise ValidationError(f"'{field}' must be a string")
    value = value.strip()
    if required and not value:
        raise ValidationError(f"'{field}' must not be empty")
    if len(value) > max_len:
        raise ValidationError(f"'{field}' can be at most {max_len} characters")
    return value


def _id(data: dict, field: str = "id") -> str:
    return _text(data, field, max_len=64)


def _id_list(data: dict, field: str = "users") -> List[str]:
    """Non-empty list of unique ids, capped at MAX_TEAM_USERS."""
    values = data.get(field)
    if not isinstance(values, list) or not values:
        raise ValidationError(f"'{field}' must be a non-empty list of user ids")
    if not all(isinstance(v, str) and v.strip() for v in values):
        raise ValidationError(f"'{field}' must only contain non-empty strings")
    unique = list(dict.fromkeys(v.strip() for v in values))
    if len(unique) > MAX_TEAM_USERS:
        raise ValidationError(f"At most {MAX_TEAM_USERS} users can be handled in one request")
    return unique


def _timestamp(data: dict, field: str = "creation_time") -> str:
    """Caller-supplied ISO-8601 timestamp, or 'now' when omitted."""
    value = data.get(field)
    if value is None:
        return utc_now_iso()
    try:
        datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValidationError(f"'{field}' must be an ISO-8601 date:time string")
    return value


# --------------------------------------------------------------------------- users
class UserImpl(UserBase):
    def __init__(self, database: Database = db):
        self._db = database

    @_atomic
    def create_user(self, request: str) -> str:
        data = _parse(request)
        record = {
            "name": _text(data, "name", NAME_MAX),
            "display_name": _text(data, "display_name", NAME_MAX),
            "creation_time": utc_now_iso(),
        }
        return _dump({"id": self._db.users.insert(record)})  # DuplicateError on name clash

    def list_users(self) -> str:
        return _dump([
            {k: u[k] for k in ("id", "name", "display_name", "creation_time")}
            for u in self._db.users.all()
        ])

    def describe_user(self, request: str) -> str:
        user = self._db.users.get(_id(_parse(request)))
        return _dump({
            "name": user["name"],
            "display_name": user["display_name"],
            "description": user["display_name"],  # spec asks for 'description'; users only have a display name
            "creation_time": user["creation_time"],
        })

    @_atomic
    def update_user(self, request: str) -> str:
        data = _parse(request)
        user = self._db.users.get(_id(data))
        patch = data.get("user")
        if not isinstance(patch, dict):
            raise ValidationError("'user' must be an object")
        if "name" in patch and _text(patch, "name", NAME_MAX) != user["name"]:
            raise ValidationError("User name cannot be updated")
        changes = {}
        if "display_name" in patch:
            changes["display_name"] = _text(patch, "display_name", NAME_MAX)
        if changes:
            self._db.users.update(user["id"], changes)
        return _dump({})

    def get_user_teams(self, request: str) -> str:
        user = self._db.users.get(_id(_parse(request)))
        teams = self._db.teams.filter(lambda t: user["id"] in t["members"])
        return _dump([
            {k: t[k] for k in ("id", "name", "description", "creation_time")} for t in teams
        ])


# --------------------------------------------------------------------------- teams
class TeamImpl(TeamBase):
    def __init__(self, database: Database = db):
        self._db = database

    @staticmethod
    def _view(team: dict) -> dict:
        return {k: team[k] for k in ("id", "name", "description", "creation_time", "admin")}

    @_atomic
    def create_team(self, request: str) -> str:
        data = _parse(request)
        admin = _id(data, "admin")
        self._db.users.get(admin)  # NotFoundError if the admin is not a real user
        record = {
            "name": _text(data, "name", NAME_MAX),
            "description": _text(data, "description", DESCRIPTION_MAX, required=False),
            "admin": admin,
            "members": [admin],  # the admin is automatically a member
            "creation_time": utc_now_iso(),
        }
        return _dump({"id": self._db.teams.insert(record)})  # DuplicateError on name clash

    def list_teams(self) -> str:
        return _dump([self._view(t) for t in self._db.teams.all()])

    def describe_team(self, request: str) -> str:
        return _dump(self._view(self._db.teams.get(_id(_parse(request)))))

    @_atomic
    def update_team(self, request: str) -> str:
        data = _parse(request)
        team = self._db.teams.get(_id(data))
        patch = data.get("team")
        if not isinstance(patch, dict):
            raise ValidationError("'team' must be an object")

        changes: Dict[str, Any] = {}
        if "name" in patch:
            changes["name"] = _text(patch, "name", NAME_MAX)
        if "description" in patch:
            changes["description"] = _text(patch, "description", DESCRIPTION_MAX, required=False)
        if "admin" in patch:
            admin = _id(patch, "admin")
            self._db.users.get(admin)
            changes["admin"] = admin
            if admin not in team["members"]:
                if len(team["members"]) >= MAX_TEAM_USERS:
                    raise ValidationError(f"Team already has {MAX_TEAM_USERS} users")
                changes["members"] = team["members"] + [admin]
        if changes:
            self._db.teams.update(team["id"], changes)  # DuplicateError on name clash
        return _dump({})

    @_atomic
    def add_users_to_team(self, request: str) -> str:
        data = _parse(request)
        team = self._db.teams.get(_id(data))
        user_ids = _id_list(data)
        for uid in user_ids:
            self._db.users.get(uid)  # validate everything before changing anything
        members = team["members"] + [u for u in user_ids if u not in team["members"]]
        if len(members) > MAX_TEAM_USERS:
            raise ValidationError(f"A team can have at most {MAX_TEAM_USERS} users")
        self._db.teams.update(team["id"], {"members": members})
        return _dump({})

    @_atomic
    def remove_users_from_team(self, request: str) -> str:
        data = _parse(request)
        team = self._db.teams.get(_id(data))
        user_ids = _id_list(data)
        for uid in user_ids:
            self._db.users.get(uid)
        if team["admin"] in user_ids:
            raise ValidationError("The team admin cannot be removed; change the admin first")
        removed = set(user_ids)
        self._db.teams.update(team["id"], {"members": [m for m in team["members"] if m not in removed]})
        return _dump({})

    def list_team_users(self, request: str) -> str:
        team = self._db.teams.get(_id(_parse(request)))
        users = (self._db.users.get(uid) for uid in team["members"])
        return _dump([{k: u[k] for k in ("id", "name", "display_name")} for u in users])


# --------------------------------------------------------------------------- boards
class ProjectBoardImpl(ProjectBoardBase):
    def __init__(self, database: Database = db, out_dir: Path = OUT_DIR):
        self._db = database
        self._out_dir = Path(out_dir)

    @_atomic
    def create_board(self, request: str) -> str:
        data = _parse(request)
        team = self._db.teams.get(_id(data, "team_id"))
        record = {
            "name": _text(data, "name", NAME_MAX),
            "description": _text(data, "description", DESCRIPTION_MAX, required=False),
            "team_id": team["id"],
            "status": BOARD_OPEN,
            "creation_time": _timestamp(data),
            "end_time": None,
        }
        return _dump({"id": self._db.boards.insert(record)})  # unique per (team, name)

    @_atomic
    def close_board(self, request: str) -> str:
        board = self._db.boards.get(_id(_parse(request)))
        if board["status"] == BOARD_CLOSED:
            raise StateError("Board is already closed")
        pending = self._db.tasks.filter(lambda t: t["status"] != "COMPLETE", board_id=board["id"])
        if pending:
            raise StateError(f"Cannot close board: {len(pending)} task(s) are not COMPLETE")
        self._db.boards.update(board["id"], {"status": BOARD_CLOSED, "end_time": utc_now_iso()})
        return _dump({})

    @_atomic
    def add_task(self, request: str) -> str:
        data = _parse(request)
        board = self._db.boards.get(_id(data, "board_id"))
        if board["status"] != BOARD_OPEN:
            raise StateError("Tasks can only be added to an OPEN board")
        user_id = _id(data, "user_id")
        self._db.users.get(user_id)
        team = self._db.teams.get(board["team_id"])
        if user_id not in team["members"]:
            raise ValidationError("Task can only be assigned to a member of the board's team")
        record = {
            "board_id": board["id"],
            "title": _text(data, "title", NAME_MAX),
            "description": _text(data, "description", DESCRIPTION_MAX, required=False),
            "user_id": user_id,
            "status": "OPEN",
            "creation_time": _timestamp(data),
        }
        return _dump({"id": self._db.tasks.insert(record)})  # unique per (board, title)

    @_atomic
    def update_task_status(self, request: str) -> str:
        data = _parse(request)
        task = self._db.tasks.get(_id(data))
        status = data.get("status")
        if status not in TASK_STATUSES:
            raise ValidationError(f"'status' must be one of {', '.join(TASK_STATUSES)}")
        if self._db.boards.get(task["board_id"])["status"] != BOARD_OPEN:
            raise StateError("Tasks of a CLOSED board cannot be changed")
        self._db.tasks.update(task["id"], {"status": status})
        return _dump({})

    def list_boards(self, request: str) -> str:
        team = self._db.teams.get(_id(_parse(request)))
        boards = self._db.boards.filter(team_id=team["id"], status=BOARD_OPEN)
        return _dump([{"id": b["id"], "name": b["name"]} for b in boards])

    def export_board(self, request: str) -> str:
        board = self._db.boards.get(_id(_parse(request)))
        team = self._db.teams.get(board["team_id"])
        tasks = self._db.tasks.filter(board_id=board["id"])
        names = {}
        for uid in {t["user_id"] for t in tasks}:
            try:
                user = self._db.users.get(uid)
                names[uid] = user["display_name"] or user["name"]
            except NotFoundError:
                names[uid] = "unknown"

        slug = re.sub(r"[^A-Za-z0-9]+", "_", board["name"]).strip("_")[:40] or "board"
        file_name = f"{slug}_{board['id'][:8]}.txt"
        self._out_dir.mkdir(parents=True, exist_ok=True)
        (self._out_dir / file_name).write_text(_render_board(board, team, tasks, names), encoding="utf-8")
        return _dump({"out_file": file_name})


# --------------------------------------------------------------------------- export rendering
_COL_W = 32
_RULE_W = _COL_W * len(TASK_STATUSES) + len(TASK_STATUSES) - 1
_MARKS = {"OPEN": "[ ]", "IN_PROGRESS": "[~]", "COMPLETE": "[x]"}


def _card(title: str, assignee: str) -> List[str]:
    inner = _COL_W - 4
    lines = textwrap.wrap(title, inner) + [f"@{assignee}"[:inner]]
    rule = "+" + "-" * (_COL_W - 2) + "+"
    return [rule, *(f"| {line:<{inner}} |" for line in lines), rule]


def _column(status: str, cards: List[List[str]]) -> List[str]:
    lines = [f"{status} ({len(cards)})".center(_COL_W), "=" * _COL_W]
    for card in cards:
        lines += card + [""]
    return lines


def _render_board(board: dict, team: dict, tasks: List[dict], names: Dict[str, str]) -> str:
    done = sum(t["status"] == "COMPLETE" for t in tasks)
    pct = round(100 * done / len(tasks)) if tasks else 0
    bar = "#" * (pct // 5) + "-" * (20 - pct // 5)
    rule = "=" * _RULE_W

    out = [
        rule,
        f"  BOARD   : {board['name']}  [{board['status']}]",
        f"  TEAM    : {team['name']}",
        f"  ABOUT   : {board['description'] or '-'}",
        f"  CREATED : {board['creation_time']}" + (f"   CLOSED: {board['end_time']}" if board["end_time"] else ""),
        f"  PROGRESS: [{bar}] {pct}%  ({done}/{len(tasks)} tasks complete)",
        rule,
        "",
    ]

    columns = [
        _column(s, [_card(t["title"], names[t["user_id"]]) for t in tasks if t["status"] == s])
        for s in TASK_STATUSES
    ]
    for row in zip_longest(*columns, fillvalue=" " * _COL_W):
        out.append(" ".join(row).rstrip())

    out += ["", rule, "TASK DETAILS", rule]
    if not tasks:
        out.append("  (no tasks on this board)")
    for t in tasks:
        out.append(f"  {_MARKS[t['status']]} {t['title']}  --  {names[t['user_id']]}  --  created {t['creation_time']}")
        if t["description"]:
            out.append(f"      {t['description']}")
    return "\n".join(out) + "\n"
