"""Run with:  python -m unittest test_implementation -v"""
import json
import tempfile
import unittest
from pathlib import Path

from exceptions import DuplicateError, NotFoundError, StateError, ValidationError
from implementation import ProjectBoardImpl, TeamImpl, UserImpl
from storage import Database


def j(**kwargs):
    return json.dumps(kwargs)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.db = Database(self.tmp / "db")
        self.users = UserImpl(self.db)
        self.teams = TeamImpl(self.db)
        self.boards = ProjectBoardImpl(self.db, out_dir=self.tmp / "out")

    def user(self, name="alice", display="Alice"):
        return json.loads(self.users.create_user(j(name=name, display_name=display)))["id"]

    def team(self, admin, name="core"):
        return json.loads(self.teams.create_team(j(name=name, description="d", admin=admin)))["id"]

    def board(self, team_id, name="sprint-1"):
        return json.loads(self.boards.create_board(j(name=name, description="b", team_id=team_id)))["id"]

    def task(self, board_id, user_id, title="t1"):
        return json.loads(self.boards.add_task(j(board_id=board_id, title=title, description="x", user_id=user_id)))["id"]


class UserTests(Base):
    def test_create_list_describe(self):
        uid = self.user()
        listed = json.loads(self.users.list_users())
        self.assertEqual(listed[0]["name"], "alice")
        d = json.loads(self.users.describe_user(j(id=uid)))
        self.assertEqual(d["name"], "alice")
        self.assertIn("creation_time", d)

    def test_constraints(self):
        self.user()
        with self.assertRaises(DuplicateError):
            self.user()
        with self.assertRaises(ValidationError):
            self.users.create_user(j(name="x" * 65, display_name="ok"))
        with self.assertRaises(ValidationError):
            self.users.create_user(j(name="ok2", display_name="x" * 65))
        with self.assertRaises(ValidationError):
            self.users.create_user(j(name="", display_name="ok"))
        with self.assertRaises(ValidationError):
            self.users.create_user(j(display_name="ok"))
        with self.assertRaises(ValidationError):
            self.users.create_user("not json")
        with self.assertRaises(ValidationError):
            self.users.create_user("[1,2]")
        with self.assertRaises(ValidationError):
            self.users.create_user(j(name=5, display_name="ok"))

    def test_update(self):
        uid = self.user()
        self.users.update_user(j(id=uid, user={"display_name": "Alice B"}))
        self.assertEqual(json.loads(self.users.describe_user(j(id=uid)))["display_name"], "Alice B")
        self.users.update_user(j(id=uid, user={"name": "alice", "display_name": "Same name ok"}))
        with self.assertRaises(ValidationError):
            self.users.update_user(j(id=uid, user={"name": "renamed"}))
        with self.assertRaises(ValidationError):
            self.users.update_user(j(id=uid, user={"display_name": "x" * 65}))
        with self.assertRaises(NotFoundError):
            self.users.update_user(j(id="nope", user={"display_name": "a"}))

    def test_not_found(self):
        with self.assertRaises(NotFoundError):
            self.users.describe_user(j(id="missing"))
        with self.assertRaises(ValidationError):
            self.users.describe_user(j())

    def test_get_user_teams(self):
        a, b = self.user("a", "A"), self.user("b", "B")
        t1, t2 = self.team(a, "t1"), self.team(b, "t2")
        self.teams.add_users_to_team(j(id=t2, users=[a]))
        names = sorted(t["name"] for t in json.loads(self.users.get_user_teams(j(id=a))))
        self.assertEqual(names, ["t1", "t2"])
        self.assertEqual(len(json.loads(self.users.get_user_teams(j(id=b)))), 1)


class TeamTests(Base):
    def test_create_and_describe(self):
        a = self.user()
        tid = self.team(a)
        d = json.loads(self.teams.describe_team(j(id=tid)))
        self.assertEqual((d["name"], d["admin"]), ("core", a))
        self.assertEqual(len(json.loads(self.teams.list_teams())), 1)
        self.assertEqual([u["id"] for u in json.loads(self.teams.list_team_users(j(id=tid)))], [a])

    def test_constraints(self):
        a = self.user()
        self.team(a)
        with self.assertRaises(DuplicateError):
            self.team(a)
        with self.assertRaises(ValidationError):
            self.teams.create_team(j(name="x" * 65, description="", admin=a))
        with self.assertRaises(ValidationError):
            self.teams.create_team(j(name="n", description="d" * 129, admin=a))
        with self.assertRaises(NotFoundError):
            self.teams.create_team(j(name="n", description="", admin="ghost"))

    def test_update(self):
        a, b = self.user("a", "A"), self.user("b", "B")
        t1, t2 = self.team(a, "t1"), self.team(a, "t2")
        self.teams.update_team(j(id=t1, team={"name": "renamed", "description": "new", "admin": b}))
        d = json.loads(self.teams.describe_team(j(id=t1)))
        self.assertEqual((d["name"], d["admin"]), ("renamed", b))
        self.assertIn(b, [u["id"] for u in json.loads(self.teams.list_team_users(j(id=t1)))])
        with self.assertRaises(DuplicateError):
            self.teams.update_team(j(id=t1, team={"name": "t2"}))
        self.teams.update_team(j(id=t1, team={"name": "renamed"}))  # own name is fine
        with self.assertRaises(NotFoundError):
            self.teams.update_team(j(id=t1, team={"admin": "ghost"}))

    def test_add_remove_users(self):
        a = self.user("a", "A")
        tid = self.team(a)
        extra = [self.user(f"u{i}", f"U{i}") for i in range(3)]
        self.teams.add_users_to_team(j(id=tid, users=extra + extra))  # duplicates collapse
        self.teams.add_users_to_team(j(id=tid, users=extra[:1]))      # re-adding is a no-op
        self.assertEqual(len(json.loads(self.teams.list_team_users(j(id=tid)))), 4)
        self.teams.remove_users_from_team(j(id=tid, users=extra[:2]))
        self.assertEqual(len(json.loads(self.teams.list_team_users(j(id=tid)))), 2)
        with self.assertRaises(ValidationError):  # admin protected
            self.teams.remove_users_from_team(j(id=tid, users=[a]))
        with self.assertRaises(NotFoundError):    # nothing partially applied
            self.teams.add_users_to_team(j(id=tid, users=[self.user("zz", "Z"), "ghost"]))
        self.assertEqual(len(json.loads(self.teams.list_team_users(j(id=tid)))), 2)
        with self.assertRaises(ValidationError):
            self.teams.add_users_to_team(j(id=tid, users=[]))

    def test_cap_of_50(self):
        a = self.user("admin", "Admin")
        tid = self.team(a)
        ids = [self.user(f"u{i}", "U") for i in range(60)]
        with self.assertRaises(ValidationError):                       # >50 in one request
            self.teams.add_users_to_team(j(id=tid, users=ids[:51]))
        self.teams.add_users_to_team(j(id=tid, users=ids[:49]))        # admin + 49 = 50
        with self.assertRaises(ValidationError):                       # 51st member rejected
            self.teams.add_users_to_team(j(id=tid, users=ids[49:50]))
        self.assertEqual(len(json.loads(self.teams.list_team_users(j(id=tid)))), 50)


class BoardTests(Base):
    def setUp(self):
        super().setUp()
        self.a = self.user("a", "Alice")
        self.t = self.team(self.a)

    def test_create_and_list(self):
        b = self.board(self.t)
        self.assertEqual(json.loads(self.boards.list_boards(j(id=self.t))), [{"id": b, "name": "sprint-1"}])
        with self.assertRaises(DuplicateError):
            self.board(self.t)
        other_team = self.team(self.a, "other")
        self.board(other_team)  # same name, different team: allowed
        with self.assertRaises(ValidationError):
            self.boards.create_board(j(name="x" * 65, description="", team_id=self.t))
        with self.assertRaises(ValidationError):
            self.boards.create_board(j(name="n", description="d" * 129, team_id=self.t))
        with self.assertRaises(NotFoundError):
            self.boards.create_board(j(name="n", description="", team_id="ghost"))
        with self.assertRaises(ValidationError):
            self.boards.create_board(j(name="n2", description="", team_id=self.t, creation_time="yesterday"))
        self.boards.create_board(j(name="n3", team_id=self.t, creation_time="2026-10-09T10:00:00"))

    def test_add_task_rules(self):
        b = self.board(self.t)
        self.task(b, self.a)
        with self.assertRaises(DuplicateError):
            self.task(b, self.a)
        outsider = self.user("out", "Out")
        with self.assertRaises(ValidationError):
            self.task(b, outsider, "t2")
        with self.assertRaises(NotFoundError):
            self.task(b, "ghost", "t2")
        with self.assertRaises(ValidationError):
            self.task(b, self.a, "x" * 65)
        with self.assertRaises(NotFoundError):
            self.task("ghost", self.a, "t9")

    def test_status_and_close(self):
        b = self.board(self.t)
        t1, t2 = self.task(b, self.a, "t1"), self.task(b, self.a, "t2")
        with self.assertRaises(ValidationError):
            self.boards.update_task_status(j(id=t1, status="DONE"))
        with self.assertRaises(NotFoundError):
            self.boards.update_task_status(j(id="ghost", status="OPEN"))
        self.boards.update_task_status(j(id=t1, status="COMPLETE"))
        with self.assertRaises(StateError):  # t2 still OPEN
            self.boards.close_board(j(id=b))
        self.boards.update_task_status(j(id=t2, status="IN_PROGRESS"))
        with self.assertRaises(StateError):
            self.boards.close_board(j(id=b))
        self.boards.update_task_status(j(id=t2, status="COMPLETE"))
        self.boards.close_board(j(id=b))
        self.assertEqual(self.db.boards.get(b)["status"], "CLOSED")
        self.assertIsNotNone(self.db.boards.get(b)["end_time"])
        with self.assertRaises(StateError):
            self.task(b, self.a, "late")
        with self.assertRaises(StateError):
            self.boards.update_task_status(j(id=t1, status="OPEN"))
        with self.assertRaises(StateError):
            self.boards.close_board(j(id=b))
        self.assertEqual(json.loads(self.boards.list_boards(j(id=self.t))), [])  # closed boards hidden

    def test_close_empty_board(self):
        b = self.board(self.t)
        self.boards.close_board(j(id=b))

    def test_export(self):
        b = self.board(self.t, "Launch / Q4 board!")
        t1 = self.task(b, self.a, "Write an extremely long task title that must wrap nicely")
        self.task(b, self.a, "Second")
        self.boards.update_task_status(j(id=t1, status="IN_PROGRESS"))
        out = json.loads(self.boards.export_board(j(id=b)))["out_file"]
        text = (self.tmp / "out" / out).read_text(encoding="utf-8")
        print("\n" + text)
        self.assertTrue(out.endswith(".txt"))
        for needle in ("Launch / Q4 board!", "IN_PROGRESS (1)", "OPEN (1)", "COMPLETE (0)", "TASK DETAILS", "@Alice"):
            self.assertIn(needle, text)
        empty = self.board(self.t, "empty")
        out2 = json.loads(self.boards.export_board(j(id=empty)))["out_file"]
        self.assertIn("no tasks", (self.tmp / "out" / out2).read_text(encoding="utf-8"))
        with self.assertRaises(NotFoundError):
            self.boards.export_board(j(id="ghost"))

    def test_persistence_across_restart(self):
        b = self.board(self.t)
        self.task(b, self.a)
        db2 = Database(self.tmp / "db")  # simulate restart
        self.assertEqual(len(db2.tasks.all()), 1)
        with self.assertRaises(DuplicateError):
            ProjectBoardImpl(db2).add_task(j(board_id=b, title="t1", user_id=self.a))


if __name__ == "__main__":
    unittest.main()
