"""모둠 프로젝트 보드 공유 서버. 표준 라이브러리만 사용한다.

실행: python server.py [--port 8010] [--host 0.0.0.0] [--data 폴더]
"""
import argparse
import hashlib
import hmac
import json
import re
import secrets
import socket
import sqlite3
import sys
import threading
import time
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

FROZEN = getattr(sys, "frozen", False)  # PyInstaller로 묶은 exe인지
# exe일 때 화면 파일은 exe 안에서 읽고, 수업 자료는 exe 옆의 data 폴더에 둔다.
WEB = Path(sys._MEIPASS if FROZEN else Path(__file__).resolve().parent) / "web"
HOME = Path(sys.executable if FROZEN else __file__).resolve().parent
FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/style.css": ("style.css", "text/css")}
LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
SAMPLE = ["조사할 골목 정하기", "빗물받이 위치 조사하기", "빗물 지도 밑그림 그리기", "개선 아이디어 세 가지 쓰기", "발표 자료 만들기"]
# 실제 AI 대신 낱말에 맞춰 고르는 예시 문구
DRAFTS = [
    (r"발표", ["전할 내용 한 문장으로 쓰기", "사진이나 지도 두 장 고르기", "슬라이드 순서 정하기", "모둠 친구에게 보여 주고 고치기"]),
    (r"지도|그리", ["지도에 넣을 범위 정하기", "기호와 색의 뜻 정하기", "큰길과 학교 먼저 그리기", "조사한 곳 표시하기"]),
    (r"인터뷰|질문", ["만날 사람 두 명 정하기", "꼭 알고 싶은 것 세 가지 쓰기", "질문을 짧은 문장으로 바꾸기", "친구에게 먼저 연습하기"]),
    (r"자료|조사|기록|정리|사진", ["알고 싶은 질문 한 가지 정하기", "믿을 만한 자료 두 개만 고르기", "필요한 내용 표로 정리하기", "자료 출처 적기"]),
    (r"", ["끝났을 때의 모습 한 문장으로 쓰기", "가장 먼저 할 일 하나 정하기", "20분 동안 해 보기", "모둠 친구와 확인하기"]),
]
MAX_CARDS = 1000


class Refuse(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def text(body, key, limit, required=False):
    value = body.get(key, "")
    if not isinstance(value, str):
        raise Refuse(400, "입력 형식이 맞지 않아요.")
    value = value.strip()
    if required and not value:
        raise Refuse(400, "내용을 입력해 주세요.")
    if len(value) > limit:
        raise Refuse(400, f"{limit}자까지 쓸 수 있어요.")
    return value


def number(body, key, low, high):
    value = body.get(key)
    if type(value) is not int or not low <= value <= high:
        raise Refuse(400, "입력 형식이 맞지 않아요.")
    return value


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def hash_password(password, salt):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()


def check_link(value):
    if not value:
        return
    try:
        parts = urlsplit(value)
        ok = parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        ok = False
    if not ok:
        raise Refuse(400, "링크는 https://로 시작하는 주소로 적어 주세요.")


def check_due(value):
    if value:
        try:
            date.fromisoformat(value)
        except ValueError:
            raise Refuse(400, "마감일이 올바르지 않아요.") from None


class Board:
    def __init__(self, folder):
        folder.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(folder / "board.sqlite", check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA secure_delete=ON")  # 지운 별명과 카드가 파일에 남지 않게 한다.
        self.db.executescript(
            "CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT NOT NULL);"
            "CREATE TABLE IF NOT EXISTS cards(id INTEGER PRIMARY KEY AUTOINCREMENT, g INTEGER NOT NULL, gone INTEGER NOT NULL DEFAULT 0, body TEXT NOT NULL);"
            "CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, role TEXT NOT NULL, g INTEGER NOT NULL, nick TEXT NOT NULL);"
        )
        # 서버를 다시 켜도 화면이 옛 번호와 헷갈리지 않도록 시각에서 시작한다.
        self.version = int(time.time() * 1000)
        self.fails = {}

    # ---- 저장소 ----
    def meta(self, key, default=None):
        row = self.db.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_meta(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, json.dumps(value, ensure_ascii=False)))

    def add_card(self, g, title, who="", days=7):
        if self.db.execute("SELECT COUNT(*) FROM cards").fetchone()[0] >= MAX_CARDS:
            raise Refuse(400, "카드가 너무 많아요. 선생님에게 알려 주세요.")
        body = dict(t=title, who=who, st=0, due=(date.today() + timedelta(days=days)).isoformat(), link="", stuck="", fb=[], steps=[], req="")
        self.db.execute("INSERT INTO cards(g,body) VALUES(?,?)", (g, json.dumps(body, ensure_ascii=False)))

    def new_session(self, role, g=0, nick=""):
        token = secrets.token_urlsafe(32)
        self.db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest(token), role, g, nick))
        return token

    def new_code(self):
        self.set_meta("code", "".join(secrets.choice(LETTERS) for _ in range(6)))

    def session(self, token):
        row = self.db.execute("SELECT role,g,nick FROM sessions WHERE token=?", (digest(token),)).fetchone() if token else None
        if not row:
            raise Refuse(401, "다시 들어와 주세요.")
        return dict(role=row[0], g=row[1], nick=row[2], token=digest(token))

    # ---- 잘못된 시도 제한 ----
    def throttle(self, kind, ip, limit):
        now = time.time()
        recent = [t for t in self.fails.get((kind, ip), []) if now - t < 300]
        self.fails[(kind, ip)] = recent
        if len(recent) >= limit:
            raise Refuse(429, "여러 번 틀렸어요. 5분 뒤에 다시 해 주세요.")

    def failed(self, kind, ip, message):
        self.fails.setdefault((kind, ip), []).append(time.time())
        raise Refuse(403, message)

    # ---- 화면에 보낼 상태 ----
    def state(self, who):
        teacher = who["role"] == "teacher"
        rows = self.db.execute("SELECT id,g,body FROM cards WHERE gone=0" + ("" if teacher else " AND g=?") + " ORDER BY id", () if teacher else (who["g"],))
        cards = []
        for cid, g, body in rows:
            card = dict(json.loads(body), id=cid, g=g)
            if not teacher:
                card["req"] = bool(card["req"])  # 승인 전 초안은 학생에게 보내지 않는다.
            cards.append(card)
        members = {}
        for g, nick in self.db.execute("SELECT DISTINCT g,nick FROM sessions WHERE role='student' ORDER BY g,nick"):
            if teacher or g == who["g"]:
                members.setdefault(g, []).append(nick)
        out = dict(v=self.version, role=who["role"], g=who["g"], nick=who["nick"], title=self.meta("title"), groups=self.meta("groups"), today=date.today().isoformat(), cards=cards, members=members)
        if teacher:
            out.update(code=self.meta("code"), urls=self.urls)
        return out

    # ---- 들어가기 ----
    def enter(self, action, body, ip, local):
        ready = self.meta("password")
        if action == "setup":
            if not local:
                raise Refuse(403, "처음 설정은 서버를 켠 컴퓨터에서만 할 수 있어요.")
            if ready:
                raise Refuse(409, "이미 설정했어요. 비밀번호로 들어와 주세요.")
            password = body.get("password")
            if not isinstance(password, str) or not 8 <= len(password) <= 100:
                raise Refuse(400, "비밀번호는 8자 이상으로 정해 주세요.")
            title, groups = text(body, "title", 40, True), number(body, "groups", 1, 10)
            salt = secrets.token_hex(16)
            self.set_meta("title", title)
            self.set_meta("groups", groups)
            self.new_code()
            if body.get("sample") is True:
                for g in range(1, groups + 1):
                    for i, item in enumerate(SAMPLE):
                        self.add_card(g, item, days=i + 1)
            self.set_meta("password", [salt, hash_password(password, salt)])
            return self.new_session("teacher")
        if not ready:
            raise Refuse(409, "선생님이 아직 수업을 준비하지 않았어요.")
        if action == "login":
            self.throttle("login", ip, 8)
            password = body.get("password")
            if not isinstance(password, str) or len(password) > 100 or not hmac.compare_digest(hash_password(password, ready[0]), ready[1]):
                self.failed("login", ip, "비밀번호가 맞지 않아요.")
            return self.new_session("teacher")
        self.throttle("join", ip, 30)
        code = text(body, "code", 20).upper()
        if not hmac.compare_digest(code.encode(), self.meta("code").encode()):
            self.failed("join", ip, "수업 코드가 맞지 않아요. 다시 확인해 주세요.")
        return self.new_session("student", number(body, "g", 1, self.meta("groups")), text(body, "nick", 10, True))

    # ---- 보드 바꾸기 ----
    def act(self, action, body, who):
        teacher = who["role"] == "teacher"
        if action == "leave":
            self.db.execute("DELETE FROM sessions WHERE token=?", (who["token"],))
            return
        if action == "add":
            g = number(body, "g", 1, self.meta("groups")) if teacher else who["g"]
            return self.add_card(g, text(body, "t", 60, True), who["nick"])
        if action in ("all", "code", "clear", "req", "drop", "fb") and not teacher:
            raise Refuse(403, "선생님만 할 수 있어요.")
        if action == "all":
            title = text(body, "t", 60, True)
            for g in range(1, self.meta("groups") + 1):
                self.add_card(g, title)
            return
        if action in ("code", "clear"):
            if action == "clear":
                self.db.execute("DELETE FROM cards")
            self.db.execute("DELETE FROM sessions WHERE role='student'")
            return self.new_code()

        cid = number(body, "id", 1, 2**53)
        row = self.db.execute("SELECT g,gone,body FROM cards WHERE id=?", (cid,)).fetchone()
        if not row or (not teacher and row[0] != who["g"]) or (row[1] and action != "restore"):
            raise Refuse(404, "카드가 없어요. 다른 사람이 지웠을 수 있어요.")
        card = json.loads(row[2])
        if not teacher and card["st"] == 3:
            raise Refuse(403, "완료 확인을 받은 카드는 바꿀 수 없어요.")

        if action in ("del", "restore"):
            self.db.execute("UPDATE cards SET gone=? WHERE id=?", (int(action == "del"), cid))
            return
        if action == "move":
            to = number(body, "st", 0, 3)
            if not teacher and to == 3:
                raise Refuse(403, "완료는 선생님이 결과물을 확인한 뒤 바뀌어요.")
            if card["st"] != number(body, "from", 0, 3):
                raise Refuse(409, "다른 사람이 먼저 옮긴 카드예요. 지금 위치를 확인해 주세요.")
            card["st"] = to
            if to == 3:
                card["stuck"] = card["req"] = ""
        elif action == "save":
            fields, base = body.get("fields"), body.get("base")
            if not isinstance(fields, dict) or not isinstance(base, dict):
                raise Refuse(400, "입력 형식이 맞지 않아요.")
            for key, limit in dict(t=60, who=10, due=10, link=500, stuck=100).items():
                if key not in fields:
                    continue
                value = text(fields, key, limit, key == "t")
                if key == "link":
                    check_link(value)
                if key == "due":
                    check_due(value)
                if card[key] not in (base.get(key), value):
                    raise Refuse(409, "그 사이 다른 사람이 같은 칸을 고쳤어요. 카드를 닫았다가 다시 열어 확인해 주세요.")
                card[key] = value
        elif action == "step":
            i = number(body, "i", 0, max(len(card["steps"]) - 1, 0))
            if not card["steps"]:
                raise Refuse(409, "단계가 바뀌었어요. 다시 확인해 주세요.")
            card["steps"][i]["ok"] = body.get("ok") is True
        elif action == "ask":
            if not card["req"]:
                card["req"] = "\n".join(next(steps for pattern, steps in DRAFTS if re.search(pattern, card["t"])))
        elif action == "req":
            steps = [line.strip() for line in text(body, "text", 1000, True).splitlines() if line.strip()]
            if not card["req"]:
                raise Refuse(409, "이미 처리한 초안이에요.")
            card["steps"], card["req"] = [dict(t=s, ok=False) for s in steps[:20]], ""
        elif action == "drop":
            card["req"] = ""
        elif action == "fb":
            card["fb"] = (card["fb"] + [text(body, "text", 500, True)])[-30:]
        else:
            raise Refuse(404, "없는 기능이에요.")
        self.db.execute("UPDATE cards SET body=? WHERE id=?", (json.dumps(card, ensure_ascii=False), cid))

    def change(self, work):
        """한 번에 하나씩 처리하고, 중간에 실패하면 전부 되돌린다."""
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                result = work()
                self.db.execute("COMMIT")
            except BaseException:
                self.db.execute("ROLLBACK")
                raise
            self.version += 1
            return result


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version, sys_version = "ClassBoard", ""
    timeout = 20
    board = None

    def log_message(self, *args):
        pass  # 접속 기록을 남기지 않는다.

    def reply(self, status, data, kind="application/json"):
        raw = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        for key, value in {
            "Content-Type": kind + "; charset=utf-8", "Content-Length": str(len(raw)), "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; form-action 'none'; base-uri 'none'; frame-ancestors 'none'",
        }.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(raw)

    def token(self):
        value = self.headers.get("Authorization", "")
        return value[7:] if value.startswith("Bearer ") else ""

    def local(self):
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return self.client_address[0] == "127.0.0.1" and host in ("127.0.0.1", "localhost")

    def do_GET(self):
        url = urlsplit(self.path)
        try:
            if url.path in FILES:
                name, kind = FILES[url.path]
                return self.reply(200, (WEB / name).read_bytes(), kind)
            if url.path == "/api/info":
                with self.board.lock:
                    return self.reply(200, dict(ready=bool(self.board.meta("password")), local=self.local(), title=self.board.meta("title"), groups=self.board.meta("groups", 5)))
            if url.path == "/api/state":
                with self.board.lock:
                    who = self.board.session(self.token())
                    same = parse_qs(url.query).get("v") == [str(self.board.version)]
                    data = dict(same=True) if same else self.board.state(who)
                return self.reply(200, data)
            raise Refuse(404, "없는 주소예요.")
        except Refuse as e:
            self.reply(e.status, dict(error=e.message))

    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if not 0 < size <= 20000 or self.headers.get_content_type() != "application/json":
                self.close_connection = True
                raise Refuse(400, "입력 형식이 맞지 않아요.")
            try:
                body = json.loads(self.rfile.read(size))
            except ValueError:
                body = None
            if not isinstance(body, dict):
                raise Refuse(400, "입력 형식이 맞지 않아요.")
            action, board = self.path.removeprefix("/api/"), self.board
            if action in ("setup", "login", "join"):
                token = board.change(lambda: board.enter(action, body, self.client_address[0], self.local()))
                return self.reply(200, dict(token=token))
            board.change(lambda: board.act(action, body, board.session(self.token())))
            self.reply(200, dict(ok=True))
        except Refuse as e:
            self.reply(e.status, dict(error=e.message))
        except ValueError:
            self.close_connection = True
            self.reply(400, dict(error="입력 형식이 맞지 않아요."))


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # Windows에서 같은 포트에 두 번 켜지는 것을 막는다.
    request_queue_size = 64

    def handle_error(self, request, client_address):
        pass  # 학생이 창을 닫아 끊긴 연결은 무시한다.


def lan_urls(port):
    try:
        found = {i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        found = set()
    return [f"http://{ip}:{port}" for ip in sorted(found) if not ip.startswith(("127.", "169.254."))]


def make_server(host, port, folder):
    board = Board(Path(folder))
    server = Server((host, port), type("BoardHandler", (Handler,), {"board": board}))
    board.urls = lan_urls(server.server_address[1]) if host == "0.0.0.0" else []
    return server


def main():
    for stream in (sys.stdout, sys.stderr):
        if stream:
            stream.reconfigure(errors="replace")
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8010)
    p.add_argument("--data", default=str(HOME / "data"))
    p.add_argument("--open", action=argparse.BooleanOptionalAction, default=FROZEN, help="브라우저에서 교사 화면 열기")
    a = p.parse_args()
    try:
        server = make_server(a.host, a.port, a.data)
    except (OSError, sqlite3.Error) as e:
        print(f"수업 보드를 켜지 못했습니다. 이미 켜져 있는지, 이 폴더에 저장할 수 있는지 확인하세요.\n({e})", flush=True)
        if FROZEN and sys.stdin and sys.stdin.isatty():
            try:
                input("Enter를 누르면 닫힙니다.")
            except EOFError:
                pass
        raise SystemExit(1) from None
    port = server.server_address[1]
    print(f"선생님 화면: http://localhost:{port}/#teacher", flush=True)
    for url in server.RequestHandlerClass.board.urls:
        print(f"학생 주소:   {url}", flush=True)
    print("이 창을 닫으면 수업 보드가 꺼집니다.", flush=True)
    if a.open:
        import webbrowser
        webbrowser.open(f"http://localhost:{port}/#teacher")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
