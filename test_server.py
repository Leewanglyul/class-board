"""임시 폴더와 임시 포트에서 서버를 시험한다. 실제 수업 자료는 건드리지 않는다."""
import http.client
import io
import zipfile
from xml.etree import ElementTree
import gzip
import json
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

import server as app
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
        self.server.door.shutdown()
        self.server.door.server_close()
        self.server.shutdown()
        self.server.server_close()
        self.server.RequestHandlerClass.board.db.close()

    def tearDown(self):
        self.stop()
        self.dir.cleanup()

    def call(self, path, body=None, token="", door=False, **headers):
        c = http.client.HTTPConnection("127.0.0.1", (self.server.door if door else self.server).server_address[1], timeout=20)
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

    def join(self, g, nick, pin="1234"):
        return self.ok("join", dict(code=self.code.lower(), g=g, nick=nick, pin=pin))["token"]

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

    def test_review_result(self):
        cid = self.state(self.s1)["cards"][0]["id"]
        for token in (self.s1, self.t):
            self.no(403, "move", {"id": cid, "from": 0, "st": 3}, token)
        self.no(409, "review", dict(id=cid, res="ok"), self.t)
        self.ok("move", {"id": cid, "from": 0, "st": 2}, self.s1)
        self.no(403, "review", dict(id=cid, res="ok"), self.s1)
        self.no(400, "review", dict(id=cid, res="redo"), self.t)
        self.ok("review", dict(id=cid, res="redo", text="출처를 적어 주세요"), self.t)
        c = self.card(self.s1, cid)
        self.assertEqual((c["st"], c["res"], c["fb"]), (3, "redo", ["출처를 적어 주세요"]))
        # 보완 필요인 카드는 학생이 고치고 다시 요청할 수 있다.
        self.ok("move", {"id": cid, "from": 3, "st": 1}, self.s1)
        self.ok("save", dict(id=cid, fields=dict(link="https://example.com/b"), base=c), self.s1)
        self.ok("move", {"id": cid, "from": 1, "st": 2}, self.s1)
        self.assertEqual(self.card(self.t, cid)["res"], "redo")
        self.ok("review", dict(id=cid, res="ok"), self.t)
        self.assertEqual(self.card(self.s1, cid)["res"], "ok")
        self.no(403, "move", {"id": cid, "from": 3, "st": 0}, self.s1)
        self.no(403, "save", dict(id=cid, fields=dict(t="x"), base={}), self.s1)
        for action in ("all", "code", "clear", "req", "drop", "fb", "review"):
            self.no(403, action, dict(id=cid, t="x", text="x"), self.s1)

    def test_student_edits_only_before_request(self):
        c = self.state(self.s1)["cards"][0]
        cid, save = c["id"], dict(id=c["id"], fields=dict(link="https://example.com/c"), base=c)
        self.ok("move", {"id": cid, "from": 0, "st": 2}, self.s1)
        for action, body in (("save", save), ("del", dict(id=cid)), ("ask", dict(id=cid))):
            self.no(403, action, body, self.s1)
        self.ok("move", {"id": cid, "from": 2, "st": 1}, self.s1)  # 요청 취소
        self.no(409, "review", dict(id=cid, res="ok"), self.t)  # 교사가 보던 중 회수된 경우
        self.ok("save", save, self.s1)
        self.ok("move", {"id": cid, "from": 1, "st": 2}, self.s1)
        self.ok("review", dict(id=cid, res="redo", text="보완"), self.t)
        self.no(403, "save", save, self.s1)
        self.no(403, "move", {"id": cid, "from": 3, "st": 2}, self.s1)  # 고치지 않고 다시 요청
        self.ok("move", {"id": cid, "from": 3, "st": 1}, self.s1)

    def test_change_after_pass_needs_teacher(self):
        cid = self.state(self.s1)["cards"][0]["id"]
        self.no(409, "again", dict(id=cid, text="x"), self.s1)
        self.ok("move", {"id": cid, "from": 0, "st": 2}, self.s1)
        self.ok("review", dict(id=cid, res="ok"), self.t)
        self.no(403, "move", {"id": cid, "from": 3, "st": 1}, self.s1)
        self.no(404, "again", dict(id=cid, text="x"), self.s2)
        self.ok("again", dict(id=cid, text="링크가 틀렸어요"), self.s1)
        self.no(403, "reopen", dict(id=cid, ok=True), self.s1)
        self.ok("again", dict(id=cid, text=""), self.s1)  # 수정 요청 취소
        self.no(409, "reopen", dict(id=cid, ok=True), self.t)
        self.ok("again", dict(id=cid, text="링크가 틀렸어요"), self.s1)
        self.ok("reopen", dict(id=cid, ok=False), self.t)
        self.assertEqual((self.card(self.s1, cid)["st"], self.card(self.s1, cid)["res"]), (3, "ok"))
        self.ok("again", dict(id=cid, text="링크가 틀렸어요"), self.s1)
        self.ok("reopen", dict(id=cid, ok=True), self.t)
        c = self.card(self.s1, cid)
        self.assertEqual((c["st"], c["res"], c["again"]), (1, "", ""))
        self.ok("move", {"id": cid, "from": 1, "st": 2}, self.s1)

    def send_file(self, token, cid, name, data):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=20)
        c.request("POST", "/api/upload", data, {"Authorization": "Bearer " + token, "X-Card": str(cid), "X-File-Name": quote(name)})
        r = c.getresponse()
        r.read()
        c.close()
        return r.status

    def get_file(self, token, fid):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=20)
        c.request("GET", "/api/file?id=" + fid, headers={"Authorization": "Bearer " + token})
        r = c.getresponse()
        out = r.status, r.read(), r.headers
        c.close()
        return out

    def stored(self):
        return sorted(p.name for p in (Path(self.dir.name) / "files").iterdir())

    def test_files(self):
        cid, pdf = self.state(self.s1)["cards"][0]["id"], b"%PDF-1.7 " + b"x" * 200000
        self.assertEqual(self.send_file(self.s1, cid, "../우리 보고서.pdf", pdf), 200)
        f = self.card(self.s1, cid)["files"][0]
        self.assertEqual((f["name"], f["size"], f["by"]), ("_우리 보고서.pdf", len(pdf), "구름"))
        status, data, headers = self.get_file(self.t, f["id"])
        self.assertEqual((status, data), (200, pdf))
        self.assertTrue(headers["Content-Disposition"].startswith("attachment"))
        self.assertEqual(self.get_file(self.s2, f["id"])[0], 404)
        self.assertEqual(self.get_file("wrong", f["id"])[0], 401)
        self.assertEqual(self.get_file(self.t, "../board.sqlite")[0], 404)
        for name, data in (("a.exe", b"MZ123"), ("a.pdf", b"MZ123"), ("a.html", b"<script>"), ("a.svg", b"<svg"), ("a.txt", b"MZ\0\0")):
            self.assertEqual(self.send_file(self.s1, cid, name, data), 400, name)
        self.assertEqual(self.send_file(self.s2, cid, "a.pdf", pdf), 404)
        self.assertEqual(self.send_file("wrong", cid, "a.pdf", pdf), 401)
        self.ok("move", {"id": cid, "from": 0, "st": 2}, self.s1)  # 검토 요청 중에는 바꿀 수 없다.
        self.assertEqual(self.send_file(self.s1, cid, "a.pdf", b"%PDF"), 403)
        self.no(403, "unfile", dict(id=cid, file=f["id"]), self.s1)
        self.ok("move", {"id": cid, "from": 2, "st": 1}, self.s1)
        self.assertEqual(self.stored(), [f["id"]])
        self.ok("unfile", dict(id=cid, file=f["id"]), self.s1)
        self.assertEqual(self.stored(), [])

    def test_file_limits_and_clear(self):
        cid = self.state(self.s1)["cards"][0]["id"]
        old, app.MAX_FILE = app.MAX_FILE, 1000
        try:
            self.assertEqual(self.send_file(self.s1, cid, "a.txt", b"x" * 1001), 413)
        finally:
            app.MAX_FILE = old
        for i in range(5):
            self.assertEqual(self.send_file(self.s1, cid, f"{i}.txt", b"hello"), 200)
        self.assertEqual(self.send_file(self.s1, cid, "6.txt", b"hello"), 400)
        self.assertEqual(len(self.stored()), 5)
        self.ok("clear", {}, self.t)
        self.assertEqual(self.stored(), [])

    def test_nickname_belongs_to_one_student(self):
        entry = dict(code=self.code, g=1, nick="구름")
        for pin in ("9999", "12", "abcd", None, 1234):
            self.assertIn(self.call("join", dict(entry, pin=pin))[0], (400, 403))
        again = self.join(1, "구름")  # 본인은 다른 기기에서도 들어온다.
        self.assertEqual(self.state(again)["nick"], "구름")
        self.join(2, "구름", "5678")  # 다른 모둠의 같은 별명은 다른 학생이다.
        self.assertEqual(len(self.state(self.t)["students"]), 3)
        self.assertNotIn("students", self.state(self.s1))
        for _ in range(10):
            self.call("join", dict(entry, pin="0000"))
        self.no(429, "join", dict(entry, pin="1234"))

    def test_personal_feedback_is_private(self):
        mate = self.join(1, "번개")
        sid = {s["nick"]: s["id"] for s in self.state(self.t)["students"]}
        self.no(403, "sfb", dict(sid=sid["구름"], text="x"), mate)
        self.no(400, "sfb", dict(sid=sid["구름"], text=" "), self.t)
        self.ok("sfb", dict(sid=sid["구름"], text="자료를 꼼꼼히 찾았어요"), self.t)
        self.assertEqual([f["t"] for f in self.state(self.s1)["fb"]], ["자료를 꼼꼼히 찾았어요"])
        self.assertNotIn("꼼꼼히", json.dumps(self.state(mate), ensure_ascii=False))
        self.ok("unsfb", dict(sid=sid["구름"], fid=self.state(self.s1)["fb"][0]["id"]), self.t)
        self.assertEqual(self.state(self.s1)["fb"], [])

    def test_reset_pin_and_remove_student(self):
        sid = next(s["id"] for s in self.state(self.t)["students"] if s["nick"] == "구름")
        self.ok("sfb", dict(sid=sid, text="기록"), self.t)
        self.ok("pin", dict(sid=sid), self.t)
        self.no(401, "state", token=self.s1)
        back = self.join(1, "구름", "7777")
        self.assertEqual(len(self.state(back)["fb"]), 1)
        self.no(403, "join", dict(code=self.code, g=1, nick="구름", pin="1234"))
        self.ok("kick", dict(sid=sid), self.t)
        self.no(401, "state", token=back)
        self.no(404, "sfb", dict(sid=sid, text="x"), self.t)
        self.assertEqual(len(self.state(self.t)["cards"]), 15)

    def test_data_from_older_version(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as old:
            db = sqlite3.connect(Path(old) / "board.sqlite")
            db.execute("CREATE TABLE sessions(token TEXT PRIMARY KEY, role TEXT NOT NULL, g INTEGER NOT NULL, nick TEXT NOT NULL)")
            db.executemany("INSERT INTO sessions VALUES(?,?,?,?)", [("a", "teacher", 0, ""), ("b", "student", 1, "구름")])
            db.commit()
            db.close()
            for _ in range(2):  # 다시 켜도 같은 결과여야 한다.
                board = app.Board(Path(old))
                self.assertEqual(board.db.execute("SELECT role,sid FROM sessions").fetchall(), [("teacher", 0)])
                board.db.close()

    def web(self, path, body=None, token="", ip="203.0.113.1"):
        return self.call(path, body, token, True, **{"CF-Connecting-IP": ip})

    def test_online_door(self):
        entry = dict(code=self.code, g=1, nick="온라인", pin="2468")
        self.assertFalse(self.web("info")[1]["ready"])  # 평소에는 닫혀 있다.
        self.assertEqual((self.web("join", entry)[0], self.web("state", token=self.s1)[0]), (503, 503))
        self.no(400, "url", dict(url="http://a.example.com"), self.t)
        self.ok("url", dict(url="https://board.example.com/"), self.t)
        for action, body in (("online", dict(hours=1)), ("offline", {}), ("url", dict(url=""))):
            self.no(403, action, body, self.s1)
        self.no(400, "online", dict(hours=99), self.t)
        self.ok("online", dict(hours=1), self.t)
        self.assertEqual(self.state(self.t)["online"]["url"], "https://board.example.com")
        status, data = self.web("join", entry)
        self.assertEqual(status, 200)
        self.assertEqual(self.web("state", token=data["token"])[0], 200)
        # 교사 기능은 비밀번호나 교사 토큰이 있어도 온라인에서 쓸 수 없다.
        self.assertEqual(self.web("login", dict(password=PASSWORD))[0], 403)
        self.assertEqual(self.web("setup", dict(title="x", groups=1, password=PASSWORD))[0], 403)
        self.assertEqual(self.web("state", token=self.t)[0], 401)
        self.assertEqual(self.web("clear", {}, self.t)[0], 401)
        self.ok("offline", {}, self.t)
        self.assertEqual(self.web("state", token=data["token"])[0], 503)
        self.ok("state", token=data["token"])  # 교실 네트워크 입구는 그대로 쓴다.

    def test_online_attempts_do_not_lock_others(self):
        self.ok("url", dict(url="https://board.example.com"), self.t)
        self.ok("online", dict(hours=1), self.t)
        for _ in range(30):
            self.assertEqual(self.web("join", dict(code="WRONG1", g=1, nick="x", pin="1111"))[0], 403)
        good = dict(code=self.code, g=1, nick="다른곳", pin="1111")
        self.assertEqual(self.web("join", good)[0], 429)
        self.assertEqual(self.web("join", good, ip="203.0.113.2")[0], 200)
        self.ok("login", dict(password=PASSWORD))

    def test_temporary_tunnel(self):
        online = self.server.RequestHandlerClass.board.online
        fake = "import sys,time;print('INF api.trycloudflare.com https://api.trycloudflare.com',file=sys.stderr);print('INF |  https://rain-map-test.trycloudflare.com  |',file=sys.stderr,flush=True);time.sleep(60)"
        online.program = lambda: "fake"
        online.command = lambda fixed: [sys.executable, "-c", fake]
        self.ok("online", dict(hours=1), self.t)
        for _ in range(100):
            if online.url:
                break
            time.sleep(0.05)
        self.assertEqual(online.url, "https://rain-map-test.trycloudflare.com")
        process = online.process
        self.ok("offline", {}, self.t)
        process.wait(10)
        process.stderr.close()
        self.assertEqual((online.url, online.is_open()), ("", False))
        online.program = lambda: None
        self.no(409, "online", dict(hours=1), self.t)

    def test_blocked_or_broken_tunnel_is_closed(self):
        online = self.server.RequestHandlerClass.board.online
        online.program = lambda: "fake"
        for line, want in (("failed to request quick Tunnel: timeout", "trycloudflare.com"), ("https://a-b.trycloudflare.com", "끊겨서")):
            online.command = lambda fixed: [sys.executable, "-c", f"import sys;print({line!r},file=sys.stderr)"]
            self.ok("online", dict(hours=1), self.t)
            for _ in range(200):
                if not online.is_open():
                    break
                time.sleep(0.05)
            now = self.state(self.t)["online"]
            self.assertEqual((now["open"], now["url"]), (False, ""))
            self.assertIn(want, now["note"])
            self.assertEqual(self.web("state", token=self.s1)[0], 503)

    def test_trash_and_log(self):
        mate = self.join(1, "번개")
        c = self.state(self.s1)["cards"][0]
        self.ok("save", dict(id=c["id"], fields=dict(who="번개"), base=dict(who="")), self.s1)
        self.ok("del", dict(id=c["id"]), mate)
        for token in (self.s1, mate):
            self.assertFalse({"trash", "log", "backup"} & set(self.state(token)))
            self.no(403, "purge", {}, token)
        self.no(403, "restore", dict(id=c["id"]), self.s1)  # 남이 지운 카드는 교사만 되살린다.
        self.ok("restore", dict(id=c["id"]), mate)
        self.ok("del", dict(id=c["id"]), mate)
        now = self.state(self.t)
        self.assertEqual([(x["id"], x["by"]) for x in now["trash"]], [(c["id"], "번개")])
        self.assertEqual([(x["who"], x["what"]) for x in now["log"] if x["id"] == c["id"]][-2:], [("번개", "카드를 지움"), ("구름", "담당을 미정에서 번개(으)로 바꿈")])
        self.ok("restore", dict(id=c["id"]), self.t)
        self.assertNotIn("del", self.card(self.s1, c["id"]))
        self.ok("del", dict(id=c["id"]), self.t)
        self.ok("purge", {}, self.t)
        self.assertEqual(self.state(self.t)["trash"], [])
        self.no(404, "restore", dict(id=c["id"]), self.t)

    def test_backup_and_bring_back(self):
        board, folder = self.server.RequestHandlerClass.board, Path(self.dir.name)
        for day in range(1, 10):
            (folder / "backup" / f"board-2020-01-0{day}.sqlite").write_bytes(b"old")
        board.backup()
        saved = sorted((folder / "backup").glob("board-*.sqlite"))
        self.assertEqual(len(saved), app.KEEP)
        self.assertTrue(self.state(self.t)["backup"]["at"])
        before = board.version
        board.backup()  # 바뀐 것이 없으면 다시 쓰지 않는다.
        self.assertEqual(board.version, before)
        self.ok("add", dict(t="백업 뒤에 만든 카드"), self.s1)
        self.stop()
        (folder / "restore.sqlite").write_bytes(b"not a database")
        with self.assertRaises(sqlite3.Error):
            app.Board(folder)
        (folder / "restore.sqlite").write_bytes(saved[-1].read_bytes())
        self.start()
        self.assertEqual(len(self.state(self.s1)["cards"]), 5)
        self.assertFalse((folder / "restore.sqlite").exists())
        db = sqlite3.connect(folder / "backup" / "before-restore.sqlite")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM cards").fetchone()[0], 16)
        db.close()
        self.ok("clear", {}, self.t)
        self.assertEqual(list((folder / "backup").iterdir()), [])
        self.assertNotIn("구름".encode(), b"".join(p.read_bytes() for p in folder.glob("board.sqlite*")))

    def test_temp_folder_is_noticed(self):
        self.assertTrue(app.in_temp(Path(self.dir.name).resolve()))
        self.assertFalse(app.in_temp(Path.home()))

    def test_waits_until_my_screen_changes(self):
        first = self.state(self.s1)
        path = f"state?h={first['h']}&wait="
        self.assertTrue(self.ok(path + "0", token=self.s1)["same"])
        got = []

        def wait():
            began = time.time()
            got.append((self.ok(path + "3", token=self.s1), time.time() - began))
        for act, same in ((lambda: self.ok("add", dict(t="다른 모둠"), self.s2), True), (lambda: self.ok("add", dict(t="우리 모둠"), self.s1), False)):
            t = threading.Thread(target=wait)
            t.start()
            time.sleep(0.5)
            act()
            t.join()
            data, spent = got.pop()
            self.assertEqual(data.get("same", False), same)
            self.assertTrue(spent > 2.5 if same else spent < 2, spent)
        self.assertEqual(self.server.RequestHandlerClass.board.waiters, 0)

    def test_waiting_ends_when_online_closes(self):
        self.ok("url", dict(url="https://board.example.com"), self.t)
        self.server.RequestHandlerClass.board.online.look = lambda url: "good"
        self.ok("online", dict(hours=1), self.t)
        h, got = self.web("state", token=self.s1)[1]["h"], []
        t = threading.Thread(target=lambda: got.append(self.web(f"state?h={h}&wait=15", token=self.s1)[0]))
        t.start()
        time.sleep(0.5)
        self.ok("offline", {}, self.t)
        t.join(3)
        self.assertEqual(got, [503])

    def test_same_request_is_done_once(self):
        for token, rid in ((self.s1, "same-request-1"), (self.s1, "same-request-1"), (self.s2, "same-request-1"), (self.s1, "same-request-2")):
            self.ok("add", dict(t="한 번만"), token, **{"X-Request": rid})
        self.assertEqual(sorted(c["g"] for c in self.state(self.t)["cards"] if c["t"] == "한 번만"), [1, 1, 2])
        # 거절된 요청은 처리한 것으로 치지 않는다.
        for _ in range(2):
            self.no(400, "add", dict(t=""), self.s1, **{"X-Request": "refused-request"})

    def test_files_are_small_and_reused(self):
        def get(path, **headers):
            c = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10)
            c.request("GET", path, headers=headers)
            r = c.getresponse()
            data = r.read()
            c.close()
            return r, data
        r, raw = get("/app.js")
        z, packed = get("/app.js", **{"Accept-Encoding": "gzip"})
        self.assertEqual(gzip.decompress(packed), raw)
        self.assertLess(len(packed), len(raw) / 2)
        again, empty = get("/app.js", **{"If-None-Match": "W/" + r.getheader("ETag")})
        self.assertEqual((again.status, empty), (304, b""))

    def test_teacher_door_refuses_tunnel(self):
        through = {"CF-Connecting-IP": "203.0.113.5"}
        self.no(403, "login", dict(password=PASSWORD), **through)
        self.no(403, "state", token=self.t, **through)
        self.assertEqual(self.call("info", **through)[0], 200)

    def test_checks_real_address(self):
        board = self.server.RequestHandlerClass.board
        online = board.online
        door, main = (f"http://127.0.0.1:{s.server_address[1]}" for s in (self.server.door, self.server))
        self.assertEqual(online.look(door), "good")
        self.assertEqual(online.look(main), "open")
        self.assertEqual(online.look("http://127.0.0.1:1"), "bad")
        self.assertEqual(online.look(main + "/other"), "wrong")  # 404
        self.assertEqual(online.look(door + "/other"), "bad")  # 503
        board.change(lambda: board.set_meta("url", door))
        self.ok("online", dict(hours=1), self.t)
        for _ in range(60):
            if online.check:
                break
            time.sleep(0.05)
        self.assertEqual(self.state(self.t)["online"]["check"], "good")
        until = online.until
        self.no(403, "extend", {}, self.s1)
        self.ok("extend", {}, self.t)
        self.assertAlmostEqual(online.until - until, 3600, delta=5)
        board.change(lambda: board.set_meta("url", main))  # 교사 입구로 잘못 연결하면 저절로 닫는다.
        self.ok("online", dict(hours=1), self.t)
        for _ in range(60):
            if not online.is_open():
                break
            time.sleep(0.05)
        self.assertIn("교사 화면", self.state(self.t)["online"]["note"])

    def test_fixed_tunnel_is_joined_again(self):
        board, home = self.server.RequestHandlerClass.board, app.HOME
        online, app.HOME = board.online, Path(self.dir.name)
        try:
            (app.HOME / "tunnel-token.txt").write_text("not-a-real-token")
            online.program, online.look, online.wait = lambda: "fake", lambda url: "good", 0.05
            self.assertIn("--token-file", online.command("https://board.example.com"))
            self.assertNotIn("not-a-real-token", " ".join(online.command("https://board.example.com")))
            self.ok("url", dict(url="https://board.example.com"), self.t)
            online.command = lambda fixed: [sys.executable, "-c", "import time;time.sleep(60)"]
            self.ok("online", dict(hours=1), self.t)
            first = online.process
            first.kill()
            for _ in range(100):
                if online.process is not first:
                    break
                time.sleep(0.05)
            second = online.process
            self.assertIsNot(second, first)
            self.assertEqual((online.is_open(), online.url), (True, "https://board.example.com"))
            online.command = lambda fixed: [sys.executable, "-c", "import sys;print('Provided Tunnel token is not valid.',file=sys.stderr)"]
            second.kill()
            for _ in range(100):
                if not online.is_open():
                    break
                time.sleep(0.05)
            self.assertIn("토큰", self.state(self.t)["online"]["note"])
        finally:
            app.HOME = home

    def test_waiting_times(self):
        c = self.state(self.s1)["cards"][0]
        cid, began = c["id"], int(time.time())
        self.assertEqual((c["stuck_at"], c["asked_at"]), (0, 0))
        self.ok("save", dict(id=cid, fields=dict(stuck="모르겠어요"), base=dict(stuck="")), self.s1)
        at = self.card(self.t, cid)["stuck_at"]
        self.assertGreaterEqual(at, began)
        time.sleep(1.1)
        self.ok("save", dict(id=cid, fields=dict(stuck="아직 모르겠어요"), base=dict(stuck="모르겠어요")), self.s1)
        self.assertEqual(self.card(self.t, cid)["stuck_at"], at)  # 글만 고치면 처음 막힌 때부터 센다.
        self.ok("fb", dict(id=cid, text="지도를 먼저 보세요"), self.t)
        self.assertGreater(self.card(self.t, cid)["helped_at"], 0)
        self.ok("save", dict(id=cid, fields=dict(stuck="그래도 모르겠어요"), base=dict(stuck="아직 모르겠어요")), self.s1)
        self.assertEqual(self.card(self.t, cid)["helped_at"], 0)
        self.ok("save", dict(id=cid, fields=dict(stuck=""), base=dict(stuck="그래도 모르겠어요")), self.s1)
        self.assertEqual(self.card(self.t, cid)["stuck_at"], 0)
        self.ok("move", {"id": cid, "from": 0, "st": 2}, self.s1)
        self.assertGreater(self.card(self.t, cid)["asked_at"], at)
        self.ok("review", dict(id=cid, res="ok", text=""), self.t)
        self.assertEqual(self.card(self.t, cid)["asked_at"], 0)

    def test_group_activity_is_for_teacher(self):
        board = self.server.RequestHandlerClass.board
        board.change(lambda: board.set_meta("act", {"1": 5, "2": 5}))
        self.ok("add", dict(t="교사가 추가", g=1), self.t)
        self.assertEqual(self.state(self.t)["act"], {"1": 5, "2": 5})  # 교사의 일은 모둠의 움직임이 아니다.
        self.ok("add", dict(t="학생이 추가"), self.s1)
        act = self.state(self.t)["act"]
        self.assertGreater(act["1"], 5)
        self.assertEqual(act["2"], 5)
        self.no(400, "add", dict(t=""), self.s2)
        self.assertEqual(self.state(self.t)["act"]["2"], 5)
        self.assertFalse({"act", "phrases"} & set(self.state(self.s1)))

    def test_saved_phrases(self):
        self.no(403, "phrase", dict(text="x"), self.s1)
        first = len(self.state(self.t)["phrases"])
        for _ in range(2):  # 같은 문구는 한 번만 저장한다.
            self.ok("phrase", dict(text="출처를 적어 주세요."), self.t)
        self.assertEqual(len(self.state(self.t)["phrases"]), first + 1)
        self.no(400, "phrase", dict(text="가" * 201), self.t)
        for i in range(app.MAX_PHRASES - first - 1):
            self.ok("phrase", dict(text=f"문구 {i}"), self.t)
        self.no(400, "phrase", dict(text="하나 더"), self.t)
        self.ok("unphrase", dict(text="출처를 적어 주세요."), self.t)
        self.assertNotIn("출처를 적어 주세요.", self.state(self.t)["phrases"])
        self.ok("clear", {}, self.t)  # 문구는 교사의 것이라 수업 자료를 지워도 남긴다.
        self.assertEqual(len(self.state(self.t)["phrases"]), app.MAX_PHRASES - 1)

    def book(self, token, sid=0, door=False):
        """내보낸 엑셀 파일을 {시트 이름: 줄 목록}으로 읽는다."""
        c = http.client.HTTPConnection("127.0.0.1", (self.server.door if door else self.server).server_address[1], timeout=20)
        c.request("GET", f"/api/export?sid={sid}", headers={"Authorization": "Bearer " + token})
        r = c.getresponse()
        raw = r.read()
        c.close()
        if r.status != 200:
            return r.status
        n = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            names = [s.get("name") for s in ElementTree.fromstring(z.read("xl/workbook.xml")).iter(n + "sheet")]
            self.assertNotIn(b"<f>", b"".join(z.read(x) for x in z.namelist()))
            return {name: [["".join(c.itertext()) for c in row] for row in ElementTree.fromstring(z.read(f"xl/worksheets/sheet{i}.xml")).iter(n + "row")] for i, name in enumerate(names, 1)}

    def test_reflection(self):
        note = dict(did="지도를 그렸어요", hard="축척", next="색칠")
        self.no(409, "reflect", note, self.s1)  # 선생님이 열기 전
        self.no(403, "wrap", dict(on=True), self.s1)
        self.ok("wrap", dict(on=True), self.t)
        self.assertTrue(self.state(self.s1)["wrap"])
        self.no(400, "reflect", dict(did=" ", hard="x"), self.s1)
        self.no(403, "reflect", note, self.t)
        self.ok("reflect", note, self.s1)
        self.ok("reflect", dict(note, hard="기호"), self.s1)  # 같은 날에는 고쳐 쓴다.
        mine = self.state(self.s1)["notes"]
        self.assertEqual([(n["did"], n["hard"]) for n in mine], [("지도를 그렸어요", "기호")])
        friend = self.join(1, "바람")
        self.assertNotIn("기호", json.dumps(self.state(friend), ensure_ascii=False))  # 같은 모둠도 볼 수 없다.
        self.ok("wrap", dict(on=False), self.t)
        self.assertFalse(self.state(friend)["wrap"])
        self.ok("reflect", note, friend)  # 닫은 뒤에도 쓰던 글은 보낼 수 있다.
        board = self.server.RequestHandlerClass.board
        board.change(lambda: board.set_meta("wrap", dict(d="2020-01-01", on=True)))
        self.assertFalse(self.state(self.s1)["wrap"])  # 날이 바뀌면 저절로 닫힌다.
        self.no(409, "reflect", note, self.s1)
        self.ok("clear", {}, self.t)
        self.assertEqual(self.state(self.t)["students"], [])

    def test_export(self):
        a, b = [c["id"] for c in self.state(self.s1)["cards"]][:2]
        self.ok("save", dict(id=a, fields=dict(who="구름", t="=1+1 <표> & \"값\""), base=dict(who="", t=self.card(self.s1, a)["t"])), self.s1)
        self.ok("move", {"id": a, "from": 0, "st": 2}, self.s1)
        self.ok("review", dict(id=a, res="redo", text="근거를 더 적어 주세요"), self.t)
        self.ok("move", {"id": a, "from": 3, "st": 1}, self.s1)
        self.ok("move", {"id": a, "from": 1, "st": 2}, self.s1)
        self.ok("review", dict(id=a, res="ok", text=""), self.t)
        self.ok("fb", dict(id=b, text="모둠에게"), self.t)
        for s in self.state(self.t)["students"]:
            self.ok("sfb", dict(sid=s["id"], text=s["nick"] + "에게만"), self.t)
        self.ok("wrap", dict(on=True), self.t)
        self.ok("reflect", dict(did="구름의 글\x07", hard="", next=""), self.s1)
        self.ok("reflect", dict(did="우산의 글", hard="", next=""), self.s2)
        self.assertNotIn("hist", self.state(self.t)["cards"][0])
        self.assertEqual(self.book(self.s1), 403)
        self.assertEqual(self.book(""), 401)
        self.ok("url", dict(url="https://board.example.com"), self.t)
        self.ok("online", dict(hours=1), self.t)
        self.assertEqual(self.book(self.t, door=True), 401)  # 온라인으로는 교사도 받을 수 없다.
        x = self.book(self.t)
        self.assertEqual(x["학생별 요약"][1], ["1모둠", "구름", "1", "1", "0", "0", "0", "0", "1", "0", "1", "1"])
        self.assertEqual(x["과제"][1][2], "=1+1 <표> & \"값\"")
        self.assertEqual(len(x["과제"]), 1 + len(self.state(self.t)["cards"]))
        steps = [r[3] for r in x["피드백과 보완 과정"] if r[1] == "구름"]
        self.assertEqual(steps, ["개인 피드백", "검토 요청", "보완 필요", "다시 검토 요청", "통과"])
        self.assertEqual([r[1:2] + r[3:4] for r in x["수업 성찰"][1:]], [["구름", "구름의 글"], ["우산", "우산의 글"]])
        sid = next(s["id"] for s in self.state(self.t)["students"] if s["nick"] == "구름")
        one = json.dumps(self.book(self.t, sid), ensure_ascii=False)
        self.assertIn("구름의 글", one)
        for other in ("우산", "모둠에게", "담당 미정"):
            self.assertNotIn(other, one)
        self.assertEqual(self.book(self.t, 999), 404)

    def test_export_old_feedback(self):
        """이력을 남기기 전 버전의 피드백도 날짜 없이 한 번만 나온다."""
        board, cid = self.server.RequestHandlerClass.board, self.state(self.s1)["cards"][0]["id"]
        raw = json.loads(board.db.execute("SELECT body FROM cards WHERE id=?", (cid,)).fetchone()[0])
        raw.pop("hist", None)
        raw["fb"] = ["예전 피드백"]
        board.change(lambda: board.db.execute("UPDATE cards SET body=? WHERE id=?", (json.dumps(raw), cid)))
        self.ok("fb", dict(id=cid, text="새 피드백"), self.t)
        rows = [(bool(r[2]), r[5]) for r in self.book(self.t)["피드백과 보완 과정"][1:]]
        self.assertEqual(rows, [(False, "예전 피드백"), (True, "새 피드백")])

    def test_online_closes_by_itself(self):
        online = self.server.RequestHandlerClass.board.online
        self.ok("url", dict(url="https://board.example.com"), self.t)
        self.ok("online", dict(hours=1), self.t)
        online.until = time.time() - 1
        self.assertEqual(self.web("state", token=self.s1)[0], 503)
        online.expire()
        self.assertFalse(self.state(self.t)["online"]["open"])

    def test_old_finished_card_counts_as_passed(self):
        db = self.server.RequestHandlerClass.board.db
        cid, raw = db.execute("SELECT id,body FROM cards LIMIT 1").fetchone()
        old = json.loads(raw)
        del old["res"], old["again"], old["files"]
        db.execute("UPDATE cards SET body=? WHERE id=?", (json.dumps(dict(old, st=3)), cid))
        self.assertEqual(self.card(self.t, cid)["res"], "ok")
        self.no(403, "move", {"id": cid, "from": 3, "st": 1}, self.s1)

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
