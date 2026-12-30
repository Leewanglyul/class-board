"""임시 폴더와 임시 포트에서 서버를 시험한다. 실제 수업 자료는 건드리지 않는다."""
import http.client
import json
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

from server import make_server

PASSWORD = "test-only-password"


class SharedBoard(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.start()
        self.t = self.ok("setup", dict(title="시험 수업", groups=3, password=PASSWORD, sample=True))["token"]
        self.code = self.state(self.t)["code"]
        self.s1, self.s2 = self.join(1, "구름"), self.join(2, "우산")

    def start(self):
        self.server = make_server("127.0.0.1", 0, self.dir.name)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.server.RequestHandlerClass.board.db.close()

    def tearDown(self):
        self.stop()
        self.dir.cleanup()

    def call(self, path, body=None, token="", **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=20)
        headers = {"Content-Type": "application/json", "Authorization": "Bearer " + token, **headers}
        c.request("POST" if body is not None else "GET", "/api/" + path, json.dumps(body) if body is not None else None, headers)
        r = c.getresponse()
        data = json.loads(r.read())
        c.close()
        return r.status, data

    def ok(self, *a, **k):
        status, data = self.call(*a, **k)
        self.assertEqual(status, 200, data)
        return data

    def no(self, want, *a, **k):
        self.assertEqual(self.call(*a, **k)[0], want)

    def state(self, token):
        return self.ok("state", token=token)

    def join(self, g, nick):
        return self.ok("join", dict(code=self.code.lower(), g=g, nick=nick))["token"]

    def card(self, token, cid):
        return next(c for c in self.state(token)["cards"] if c["id"] == cid)

    def test_student_is_limited_to_own_group(self):
        mine, theirs = self.state(self.s1), self.state(self.s2)
        self.assertEqual({c["g"] for c in mine["cards"]}, {1})
        self.assertNotIn("code", mine)
        self.assertEqual(list(mine["members"]), ["1"])
        other = theirs["cards"][0]["id"]
        for action, extra in [("move", {"from": 0, "st": 1}), ("del", {}), ("ask", {}), ("save", dict(fields=dict(t="x"), base={}))]:
            self.no(404, action, dict(id=other, **extra), self.s1)
        self.ok("add", dict(t="몰래", g=2), self.s1)
        self.assertEqual(len(self.state(self.s2)["cards"]), 5)

    def test_only_teacher_completes(self):
        cid = self.state(self.s1)["cards"][0]["id"]
        self.no(403, "move", {"id": cid, "from": 0, "st": 3}, self.s1)
        self.ok("move", {"id": cid, "from": 0, "st": 2}, self.s1)
        self.ok("move", {"id": cid, "from": 2, "st": 3}, self.t)
        self.no(403, "move", {"id": cid, "from": 3, "st": 0}, self.s1)
        self.no(403, "save", dict(id=cid, fields=dict(t="x"), base={}), self.s1)
        for action in ("all", "code", "clear", "req", "drop", "fb"):
            self.no(403, action, dict(id=cid, t="x", text="x"), self.s1)

    def test_draft_hidden_until_approved(self):
        cid = self.state(self.s1)["cards"][0]["id"]
        self.ok("ask", dict(id=cid), self.s1)
        self.assertIs(self.card(self.s1, cid)["req"], True)
        self.assertIn("\n", self.card(self.t, cid)["req"])
        self.ok("req", dict(id=cid, text="하나\n\n둘"), self.t)
        self.assertEqual([s["t"] for s in self.card(self.s1, cid)["steps"]], ["하나", "둘"])
        self.ok("step", dict(id=cid, i=1, ok=True), self.s1)
        self.assertTrue(self.card(self.t, cid)["steps"][1]["ok"])

    def test_edits_do_not_overwrite_each_other(self):
        s3 = self.join(1, "번개")
        c = self.state(self.s1)["cards"][0]
        self.ok("save", dict(id=c["id"], fields=dict(stuck="도와주세요"), base=c), self.s1)
        self.ok("save", dict(id=c["id"], fields=dict(link="https://example.com/a"), base=c), s3)
        now = self.card(self.t, c["id"])
        self.assertEqual((now["stuck"], now["link"]), ("도와주세요", "https://example.com/a"))
        self.no(409, "save", dict(id=c["id"], fields=dict(stuck="다른 내용"), base=c), s3)
        self.ok("move", {"id": c["id"], "from": 0, "st": 1}, self.s1)
        self.no(409, "move", {"id": c["id"], "from": 0, "st": 2}, s3)

    def test_bad_input(self):
        cid = self.state(self.s1)["cards"][0]["id"]
        for fields in (dict(link="javascript:alert(1)"), dict(due="2026-99-99"), dict(t=" "), dict(t="가" * 61), dict(who=3)):
            self.no(400, "save", dict(id=cid, fields=fields, base=self.card(self.s1, cid)), self.s1)
        self.no(400, "add", ["x"], self.s1)
        self.no(400, "join", dict(code=self.code, g=9, nick="x"))
        self.no(400, "add", dict(t="x"), self.s1, **{"Content-Type": "text/plain"})
        self.no(401, "state")
        self.no(401, "add", dict(t="x"), "wrong")

    def test_entry_rules(self):
        self.no(409, "setup", dict(title="x", groups=1, password=PASSWORD))
        self.no(403, "join", dict(code="WRONG1", g=1, nick="x"))
        for _ in range(8):
            self.no(403, "login", dict(password="wrong"))
        self.no(429, "login", dict(password=PASSWORD))

    def test_setup_only_on_this_computer(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as other:
            old, self.server = self.server, make_server("127.0.0.1", 0, other)
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
            self.no(403, "setup", dict(title="x", groups=1, password=PASSWORD), Host="evil.example:80")
            self.stop()
            self.server = old

    def test_new_code_and_clear(self):
        self.ok("code", {}, self.t)
        self.no(401, "state", token=self.s1)
        self.no(403, "join", dict(code=self.code, g=1, nick="x"))
        self.ok("clear", {}, self.t)
        self.assertEqual((self.state(self.t)["cards"], self.state(self.t)["members"]), ([], {}))

    def test_delete_restore_and_restart(self):
        cid = self.state(self.s1)["cards"][0]["id"]
        self.ok("del", dict(id=cid), self.s1)
        self.assertEqual(len(self.state(self.s1)["cards"]), 4)
        self.ok("restore", dict(id=cid), self.s1)
        self.stop()
        self.start()
        self.assertEqual(len(self.state(self.s1)["cards"]), 5)
        self.ok("login", dict(password=PASSWORD))

    def test_thirty_students_at_once(self):
        def one(i):
            token = self.join(i % 3 + 1, f"별명{i}")
            for n in range(5):
                self.ok("add", dict(t=f"{i}-{n}"), token)
                self.state(token)
        began = time.time()
        with ThreadPoolExecutor(30) as pool:
            list(pool.map(one, range(30)))
        print(f"\n30명 x 추가 5회와 조회 5회: {time.time() - began:.1f}초")
        titles = [c["t"] for c in self.state(self.t)["cards"]]
        self.assertEqual(len(titles), 15 + 150)
        self.assertEqual(len({t for t in titles if "-" in t}), 150)


if __name__ == "__main__":
    unittest.main()
