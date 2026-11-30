"""C-02: nobody can self-register as admin; only admins create users; no default passwords in code or UI."""
from __future__ import annotations

import os
import sqlite3
import unittest
from pathlib import Path
from unittest import mock

from fastapi import HTTPException

import vforge.core.database as db
import vforge.studio.server as srv
from tests.parity import harness as H

REPO = H.REPO


def _users() -> dict:
    conn = db.get_db()
    try:
        return {r["username"]: dict(r) for r in conn.execute("SELECT * FROM users")}
    finally:
        conn.close()


class RegisterAndUsersTests(unittest.TestCase):
    def test_public_register_never_creates_an_admin(self) -> None:
        with H.sandbox():
            req = srv.RegisterReq(username="mallory", display_name="Mallory", password="pw1234", role="admin")
            res = srv.api_register(req)
            self.assertTrue(res["ok"])
            self.assertEqual("member", res["user"]["role"])
            self.assertEqual("member", _users()["mallory"]["role"])

    def test_creating_users_requires_admin(self) -> None:
        with H.sandbox():
            req = srv.RegisterReq(username="bob", display_name="Bob", password="pw1234", role="admin")
            with self.assertRaises(HTTPException) as ctx:
                srv.api_create_user(req, user={"id": 2, "role": "member"})
            self.assertEqual(403, ctx.exception.status_code)
            self.assertNotIn("bob", _users())

    def test_admin_can_create_admin_and_member(self) -> None:
        with H.sandbox():
            admin = {"id": 1, "role": "admin"}
            res = srv.api_create_user(srv.RegisterReq(username="boss", display_name="Boss", password="pw1234", role="admin"), user=admin)
            self.assertEqual("admin", res["user"]["role"])
            res = srv.api_create_user(srv.RegisterReq(username="dev", display_name="Dev", password="pw1234", role="whatever"), user=admin)
            self.assertEqual("member", res["user"]["role"])


class SeedTests(unittest.TestCase):
    def test_only_admin_is_seeded_and_password_comes_from_env(self) -> None:
        with mock.patch.dict(os.environ, {"VF_ADMIN_PASSWORD": "S3cret-from-env"}):
            with H.sandbox():
                users = _users()
                self.assertEqual(["admin"], sorted(users))
                row = users["admin"]
                self.assertTrue(db.verify_password("S3cret-from-env", row["password_hash"], row["salt"]))
                self.assertFalse(db.verify_password("admin123", row["password_hash"], row["salt"]))
                self.assertFalse((db.DB_PATH.parent / ".initial_admin_password").exists())

    def test_without_env_a_random_password_is_written_next_to_the_db_not_printed(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != "VF_ADMIN_PASSWORD"}
        with mock.patch.dict(os.environ, env, clear=True):
            with H.sandbox():
                pwd_file: Path = db.DB_PATH.parent / ".initial_admin_password"
                self.assertTrue(pwd_file.is_file())
                pwd = pwd_file.read_text(encoding="utf-8").strip()
                self.assertGreaterEqual(len(pwd), 12)
                row = _users()["admin"]
                self.assertTrue(db.verify_password(pwd, row["password_hash"], row["salt"]))
                self.assertFalse(db.verify_password("admin123", row["password_hash"], row["salt"]))


class NoDefaultPasswordsInSourceTests(unittest.TestCase):
    UI_FILES = (
        "vforge/studio/static/index.html",
        "vforge/studio/static/styles.css",
        "vforge/studio/static/js/api.js",
        "vforge/studio/static/js/dom.js",
        "vforge/studio/static/js/studio.js",
    )

    def test_no_default_credentials_in_ui_or_launcher(self) -> None:
        for rel in (*self.UI_FILES, "flow_web_studio.py", "vforge/core/database.py"):
            text = (REPO / rel).read_text(encoding="utf-8")
            self.assertNotIn("admin123", text, rel)
            self.assertNotIn("123456", text, rel)

    def test_ui_does_not_auto_login(self) -> None:
        combined = "\n".join((REPO / rel).read_text(encoding="utf-8") for rel in self.UI_FILES)
        self.assertNotIn('{ username: "admin"', combined)
        self.assertNotIn("quickSwitchUser", combined)


if __name__ == "__main__":
    unittest.main()
