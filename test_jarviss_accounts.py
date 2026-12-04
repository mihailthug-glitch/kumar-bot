"""Тесты входа по логину и паролю (jarviss_accounts). Не требуют PostgreSQL, aiogram и aiohttp: база и библиотеки подменяются заглушками."""
import asyncio
import sys
import time
import unittest
from unittest.mock import MagicMock

for name in ("asyncpg", "aiogram", "aiogram.filters"):
    sys.modules.setdefault(name, MagicMock())

import jarviss_accounts as acc  # noqa: E402
import jarviss_auth  # noqa: E402
from test_kumar_music_rooms import MusicRoomTests  # noqa: E402


class FakeDB:
    def __init__(self):
        self.users, self.sessions, self.next_id = {}, {}, 0


class FakeConn:
    def __init__(self, db):
        self.db = db

    async def fetch(self, sql, *args):
        q = " ".join(sql.split())
        if q.startswith("SELECT id, username FROM jarviss_accounts"):
            prefix, limit = args
            rows = [
                {"id": value["id"], "username": name}
                for name, value in self.db.users.items()
                if name.startswith(prefix)
            ]
            return sorted(rows, key=lambda row: row["username"])[:limit]
        raise AssertionError("неожиданный fetch: " + q)

    async def fetchval(self, sql, *args):
        q = " ".join(sql.split())
        if q.startswith("SELECT username FROM jarviss_accounts WHERE id=$1"):
            account_id = args[0]
            return next((name for name, value in self.db.users.items() if value["id"] == account_id), None)
        raise AssertionError("неожиданный fetchval: " + q)

    async def fetchrow(self, sql, *args):
        q = " ".join(sql.split())
        if q.startswith("INSERT INTO jarviss_accounts"):
            username, pw_hash = args
            if username in self.db.users:
                return None
            self.db.next_id += 1
            self.db.users[username] = {"id": self.db.next_id, "pw_hash": pw_hash}
            return {"id": self.db.next_id}
        if q.startswith("SELECT id, pw_hash FROM jarviss_accounts"):
            return self.db.users.get(args[0])
        if q.startswith("SELECT id, username FROM jarviss_accounts"):
            prefix, limit = args
            rows = [
                {"id": value["id"], "username": name}
                for name, value in self.db.users.items()
                if name.startswith(prefix[:-1])
            ]
            return sorted(rows, key=lambda row: row["username"])[:limit]
        if q.startswith("UPDATE jarviss_sessions SET revoked_at=now() WHERE token_hash=$1 AND revoked_at IS NULL AND expires_at>now()"):
            s = self.db.sessions.get(args[0])
            if s and not s["revoked"] and s["exp"] > time.time():
                s["revoked"] = True
                return {"account_id": s["account_id"]}
            return None
        raise AssertionError("неожиданный fetchrow: " + q)

    async def execute(self, sql, *args):
        q = " ".join(sql.split())
        if q.startswith("INSERT INTO jarviss_sessions"):
            token_hash, account_id, secs = args
            self.db.sessions[token_hash] = {"account_id": account_id, "exp": time.time() + secs, "revoked": False}
        elif q.startswith("UPDATE jarviss_sessions SET revoked_at=now() WHERE token_hash=$1 AND revoked_at IS NULL"):
            if args[0] in self.db.sessions:
                self.db.sessions[args[0]]["revoked"] = True
        elif not q.startswith("DELETE FROM jarviss_sessions"):
            raise AssertionError("неожиданный execute: " + q)


class _Ctx:
    def __init__(self, conn):
        self.conn = conn

    async def __aenter__(self):
        return self.conn

    async def __aexit__(self, *exc):
        return False


class FakePool:
    def __init__(self):
        self.db = FakeDB()

    def acquire(self):
        return _Ctx(FakeConn(self.db))


class FakeRequest:
    def __init__(self, token):
        self.headers = {"Authorization": f"Bearer {token}"}


def run(coro):
    return asyncio.run(coro)


class AccountsTest(unittest.TestCase):
    def setUp(self):
        acc._HITS.clear()
        acc._POOL = FakePool()
        acc._KEY = b"k" * 32
        jarviss_auth.POOL = object()

    def test_password_hash(self):
        h = acc.hash_password("correct horse")
        self.assertTrue(acc.check_password("correct horse", h))
        self.assertFalse(acc.check_password("wrong horse", h))
        self.assertFalse(acc.check_password("x", "garbage"))

    def test_validation(self):
        self.assertIsNotNone(acc.validate("ab", "12345678"))
        self.assertIsNotNone(acc.validate("john", "short"))
        self.assertIsNotNone(acc.validate("john_doe", "john_doe"))
        self.assertIsNone(acc.validate("john_doe", "strongpass1"))

    def test_register_login_refresh_logout(self):
        status, data = run(acc.register_core("1.1.1.1", "John_Doe", "strongpass1"))
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(acc.verify_access(data["access_token"]), 1)

        status, data = run(acc.register_core("1.1.1.1", "john_doe", "another-pass1"))
        self.assertEqual(status, 409, "логин регистронезависим и уникален")

        self.assertEqual(run(acc.login_core("2.2.2.2", "john_doe", "wrong-pass"))[0], 401)
        self.assertEqual(run(acc.login_core("2.2.2.2", "nobody", "whatever12"))[0], 401)
        status, tokens = run(acc.login_core("2.2.2.2", "JOHN_DOE", "strongpass1"))
        self.assertEqual(status, 200)

        status, new = run(acc.refresh_core("3.3.3.3", tokens["refresh_token"]))
        self.assertEqual(status, 200)
        self.assertNotEqual(new["refresh_token"], tokens["refresh_token"])
        self.assertEqual(run(acc.refresh_core("3.3.3.3", tokens["refresh_token"]))[0], 401, "старый refresh отозван")

        run(acc.logout_core(new["refresh_token"]))
        self.assertEqual(run(acc.refresh_core("3.3.3.3", new["refresh_token"]))[0], 401)

    def test_access_token_checks(self):
        token = acc.make_access(7)
        self.assertEqual(acc.verify_access(token), 7)
        self.assertIsNone(acc.verify_access(token[:-2] + "xx"))
        self.assertIsNone(acc.verify_access("jva_garbage"))
        self.assertIsNone(acc.verify_access("jv1_legacy"))
        acc._KEY = b"z" * 32
        self.assertIsNone(acc.verify_access(token), "токен с чужим ключом не принимается")

    def test_expired_access(self):
        real = time.time
        token = acc.make_access(5)
        time.time = lambda: real() + acc.ACCESS_TTL + 10
        try:
            self.assertIsNone(acc.verify_access(token))
        finally:
            time.time = real

    def test_rate_limits(self):
        for i in range(10):
            run(acc.login_core(f"9.9.9.{i}", "victim", "wrong-pass1"))
        self.assertEqual(run(acc.login_core("8.8.8.8", "victim", "wrong-pass1"))[0], 429)
        for _ in range(5):
            run(acc.register_core("7.7.7.7", f"user_{_}", "strongpass1"))
        self.assertEqual(run(acc.register_core("7.7.7.7", "user_x", "strongpass1"))[0], 429)

    def test_registration_can_be_closed(self):
        import os
        os.environ["JARVISS_OPEN_REGISTRATION"] = "0"
        try:
            self.assertEqual(run(acc.register_core("1.1.1.1", "john_doe", "strongpass1"))[0], 403)
        finally:
            del os.environ["JARVISS_OPEN_REGISTRATION"]

    def test_no_database(self):
        acc._POOL = None
        self.assertEqual(run(acc.login_core("1.1.1.1", "a", "b"))[0], 503)

    def test_search_accounts_by_username(self):
        run(acc.register_core("1.1.1.1", "mike_01", "strongpass1"))
        run(acc.register_core("1.1.1.2", "michael", "strongpass2"))
        run(acc.register_core("1.1.1.3", "other", "strongpass3"))
        found = run(acc.search_accounts("@mi", 10))
        self.assertEqual([x["username"] for x in found], ["michael", "mike_01"])
        self.assertTrue(all(x["account_id"] > 0 for x in found))
        self.assertEqual(run(acc.search_accounts("x", 10)), [])

    def test_messenger_account_identity_lookup(self):
        run(acc.register_core("1.1.1.1", "mike_01", "strongpass1"))
        self.assertTrue(run(acc.account_exists(1)))
        self.assertFalse(run(acc.account_exists(999)))
        self.assertEqual(run(acc.account_username(1)), "mike_01")
        self.assertIsNone(run(acc.account_username(-1)))

    def test_authenticate_request_gives_negative_id(self):
        _, data = run(acc.register_core("1.1.1.1", "john_doe", "strongpass1"))
        uid = run(jarviss_auth.authenticate_request(FakeRequest(data["access_token"])))
        self.assertEqual(uid, -1, "аккаунты по логину получают отрицательный id")
        self.assertIsNone(run(jarviss_auth.authenticate_request(FakeRequest("jva_bad.token"))))
        self.assertIsNone(run(jarviss_auth.authenticate_request(FakeRequest(data["refresh_token"]))), "refresh не годится как access")


if __name__ == "__main__":
    unittest.main()
