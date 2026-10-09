"""HTTP-level tests. Run with:  python manage.py test planner"""
import json
import tempfile
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase

from implementation import ProjectBoardImpl, TeamImpl, UserImpl
from planner import views
from storage import Database


class ApiTests(SimpleTestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        database = Database(self.tmp / "db")
        services = {
            "users": UserImpl(database),
            "teams": TeamImpl(database),
            "boards": ProjectBoardImpl(database, out_dir=self.tmp / "out"),
        }
        patcher = mock.patch.dict(views.SERVICES, services)
        patcher.start()
        self.addCleanup(patcher.stop)

    def post(self, path, **body):
        return self.client.post(f"/{path}", json.dumps(body), content_type="application/json")

    def test_full_flow(self):
        uid = self.post("users/create", name="alice", display_name="Alice").json()["id"]
        tid = self.post("teams/create", name="core", description="d", admin=uid).json()["id"]
        bid = self.post("boards/create", name="sprint", description="d", team_id=tid).json()["id"]
        task = self.post("tasks/add", board_id=bid, title="t1", description="x", user_id=uid).json()["id"]

        self.assertEqual(self.client.get("/users/list").json()[0]["name"], "alice")
        self.assertEqual(self.post("boards/list", id=tid).json(), [{"id": bid, "name": "sprint"}])
        self.assertEqual(self.post("boards/close", id=bid).status_code, 409)  # task not complete yet

        self.assertEqual(self.post("tasks/update_status", id=task, status="COMPLETE").status_code, 200)
        self.assertEqual(self.post("boards/close", id=bid).status_code, 200)

        out_file = self.post("boards/export", id=bid).json()["out_file"]
        self.assertTrue((self.tmp / "out" / out_file).exists())
        self.assertEqual(self.post("users/teams", id=uid).json()[0]["name"], "core")

    def test_error_mapping(self):
        self.post("users/create", name="alice", display_name="Alice")
        self.assertEqual(self.post("users/create", name="alice", display_name="A").status_code, 409)
        self.assertEqual(self.post("users/create", name="x" * 65, display_name="A").status_code, 400)
        self.assertEqual(self.post("users/describe", id="ghost").status_code, 404)
        self.assertIn("error", self.post("users/describe", id="ghost").json())

    def test_bad_input_and_methods(self):
        bad = self.client.post("/users/create", "{not json", content_type="application/json")
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.client.get("/users/create").status_code, 405)
        self.assertEqual(self.client.post("/users/list").status_code, 405)
