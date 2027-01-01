"""모둠 프로젝트 보드 공유 서버. 표준 라이브러리만 사용한다.

실행: python server.py [--port 8010] [--host 0.0.0.0] [--data 폴더]
"""
import argparse
import gzip
import hashlib
import hmac
import io
import json
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from collections import OrderedDict
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit
from xml.sax.saxutils import escape

FROZEN = getattr(sys, "frozen", False)  # PyInstaller로 묶은 exe인지
# exe일 때 화면 파일은 exe 안에서 읽고, 수업 자료는 exe 옆의 data 폴더에 둔다.
WEB = Path(sys._MEIPASS if FROZEN else Path(__file__).resolve().parent) / "web"
HOME = Path(sys.executable if FROZEN else __file__).resolve().parent
FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/qr.js": ("qr.js", "text/javascript"), "/style.css": ("style.css", "text/css")}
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
MAX_STUDENTS = 500
MAX_LOG = 500
MAX_PHRASES = 20
PHRASES = ["근거를 한 가지 더 적어 주세요.", "사진이나 그림을 함께 올려 주세요.", "핵심을 한 문장으로 정리해 주세요.", "설명이 구체적이라 이해하기 쉬워요."]
MAX_HIST = 60  # 카드마다 남기는 검토와 피드백 이력 수
MAX_NOTES = 100  # 학생마다 남기는 성찰 수(하루에 하나)
MAX_WAIT = 25  # 바뀐 것이 없을 때 답을 미루는 가장 긴 시간(초)
MAX_WAITERS = 400
KEEP = 7  # 남겨 두는 자동 백업 수
STAGES = ("할 일", "작업 중", "검토 요청", "검토 결과")
FIELDS = dict(t="과제 이름", who="담당", due="마감일", link="결과물 링크", stuck="막힌 점")
MAX_FILE = 30 * 1024 * 1024
MAX_FILES = 5  # 카드 한 장에 붙일 수 있는 수
MAX_TOTAL = 3 * 1024**3
ZIP, OLE = (b"PK\x03\x04",), (b"\xd0\xcf\x11\xe0",)
# 허용하는 형식과 파일 첫 부분. 이름만 바꾼 실행 파일을 거른다.
KINDS = {
    "pdf": (b"%PDF",), "jpg": (b"\xff\xd8\xff",), "jpeg": (b"\xff\xd8\xff",), "png": (b"\x89PNG",), "gif": (b"GIF8",), "webp": (b"RIFF",),
    "hwp": OLE, "doc": OLE, "ppt": OLE, "xls": OLE, "hwpx": ZIP, "docx": ZIP, "pptx": ZIP, "xlsx": ZIP,
    "mp3": (b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"), "heic": None, "mp4": None, "mov": None, "m4a": None, "txt": "text", "csv": "text",
}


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


def check_file(name, head):
    kind = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if kind not in KINDS:
        raise Refuse(400, "올릴 수 없는 형식이에요. 사진, 영상, 소리, PDF, 한글, 워드, 파워포인트, 엑셀 파일만 올릴 수 있어요.")
    want = KINDS[kind]
    if want == "text":
        ok = b"\0" not in head or head[:2] in (b"\xff\xfe", b"\xfe\xff")
    elif want is None:
        ok = head[4:8] in (b"ftyp", b"moov", b"wide", b"mdat", b"free")
    else:
        ok = head.startswith(want)
    if not ok:
        raise Refuse(400, "파일 내용이 형식과 맞지 않아요. 원래 파일을 다시 골라 주세요.")


def check_editable(card, teacher, action="", to=None):
    """학생은 '할 일'과 '작업 중'에서만 고친다. 교사가 보는 결과물이 검토 도중 바뀌지 않게 한다."""
    if teacher or card["st"] < 2 or action in ("restore", "again"):
        return
    if card["st"] == 3 and card["res"] == "ok":
        raise Refuse(403, "통과한 카드예요. 고치려면 수정 요청을 보내 주세요.")
    if action != "move":
        raise Refuse(403, "검토를 요청한 카드예요. 요청을 취소한 뒤 고쳐 주세요." if card["st"] == 2 else "보완 시작하기를 누른 뒤 고쳐 주세요.")
    if card["st"] == 3 and to != 1:
        raise Refuse(403, "보완 시작하기를 눌러 고친 뒤 다시 요청해 주세요.")


def load_card(raw):
    """카드를 읽는다. st: 0 할 일, 1 작업 중, 2 검토 요청, 3 검토 결과. res: "", ok 통과, redo 보완 필요."""
    card = json.loads(raw)
    card.setdefault("files", [])
    card.setdefault("hist", [])  # 검토와 피드백 이력. 내보낼 때만 쓰고 화면에는 보내지 않는다.
    for key in ("stuck_at", "asked_at", "again_at", "req_at", "helped_at"):  # 기다리기 시작한 시각. 0이면 모름
        card.setdefault(key, 0)
    card.setdefault("again", "")  # 통과한 뒤 학생이 보낸 수정 요청의 이유
    card.setdefault("res", "ok" if card["st"] == 3 else "")  # v0.1.0의 '완료'는 통과로 본다.
    return card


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


def sheet_file(sheets):
    """엑셀 파일(.xlsx)을 만든다. sheets: [(이름, 열 너비, 줄 목록)]. 첫 줄은 제목 줄이다.

    글은 모두 글자로만 넣으므로 =로 시작하는 글도 수식으로 실행되지 않는다.
    """
    def cell(value, style):
        if isinstance(value, int):
            return f'<c s="{style}"><v>{value}</v></c>'
        value = re.sub(r"[^\t\n\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "", value)[:32000]
        return f'<c s="{style}" t="inlineStr"><is><t xml:space="preserve">{escape(value)}</t></is></c>'

    main, rel = "http://schemas.openxmlformats.org/spreadsheetml/2006/main", "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    top, package = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>', "http://schemas.openxmlformats.org/package/2006/"
    kind = "application/vnd.openxmlformats-officedocument.spreadsheetml."
    order = range(1, len(sheets) + 1)
    out = {
        "[Content_Types].xml": f'<Types xmlns="{package}content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="{kind}sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="{kind}styles+xml"/>' + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="{kind}worksheet+xml"/>' for i in order) + "</Types>",
        "_rels/.rels": f'<Relationships xmlns="{package}relationships"><Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets>' + "".join(f'<sheet name="{escape(s[0])}" sheetId="{i}" r:id="rId{i}"/>' for i, s in zip(order, sheets)) + "</sheets></workbook>",
        "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{package}relationships">' + "".join(f'<Relationship Id="rId{i}" Type="{rel}/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in order) + f'<Relationship Id="rId{len(sheets) + 1}" Type="{rel}/styles" Target="styles.xml"/></Relationships>',
        "xl/styles.xml": f'<styleSheet xmlns="{main}"><fonts count="2"><font><sz val="11"/><name val="맑은 고딕"/></font><font><b/><sz val="11"/><name val="맑은 고딕"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FFE8ECFF"/></patternFill></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="2"><xf fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf><xf fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf></cellXfs></styleSheet>',
    }
    for i, (_, widths, rows) in zip(order, sheets):
        cols = "".join(f'<col min="{n}" max="{n}" width="{w}" customWidth="1"/>' for n, w in enumerate(widths, 1))
        body = "".join("<row>" + "".join(cell(v, int(n == 0)) for v in row) + "</row>" for n, row in enumerate(rows))
        out[f"xl/worksheets/sheet{i}.xml"] = f'<worksheet xmlns="{main}"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols>{cols}</cols><sheetData>{body}</sheetData><autoFilter ref="A1:{chr(64 + len(widths))}{len(rows)}"/></worksheet>'
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in out.items():
            z.writestr(name, top + data)
    return raw.getvalue()


class Online:
    """교사가 연 시간에만 열리는 온라인 입구.

    고정 주소와 토큰 파일이 있으면 이 프로그램이 cloudflared를 켜고, 끊기면 다시 잇는다.
    고정 주소만 있으면 교사가 따로 켜 둔 Tunnel을 쓰고, 둘 다 없으면 임시 주소를 만든다.
    """

    def __init__(self, board):
        self.board, self.port = board, None
        self.until, self.url, self.note, self.process, self.timer = 0, "", "", None, None
        self.check, self.turn, self.wait = "", 0, 2

    def is_open(self):
        return time.time() < self.until

    def program(self):
        beside = HOME / "cloudflared.exe"
        return str(beside) if beside.exists() else shutil.which("cloudflared")

    def token_file(self):
        path = HOME / "tunnel-token.txt"
        return path if path.exists() else None

    def command(self, fixed):
        start = [self.program(), "tunnel", "--no-autoupdate"]
        # 토큰은 명령줄에 쓰면 다른 프로그램에 보이므로 파일 위치만 넘긴다.
        return start + (["run", "--token-file", str(self.token_file())] if fixed else ["--url", f"http://127.0.0.1:{self.port}"])

    def open(self, hours, fixed):
        if not self.port:
            raise Refuse(409, "온라인 입구를 준비하지 못했어요. 프로그램을 껐다가 다시 켜 주세요.")
        if (not fixed or self.token_file()) and not self.program():
            raise Refuse(409, "cloudflared 프로그램이 없어요. 사용안내의 온라인 접속 부분을 봐 주세요.")
        self.close()
        self.url = fixed
        if not fixed or self.token_file():
            self.note = "" if fixed else "온라인 주소를 만들고 있어요."
            self.launch(fixed)
        self.until = time.time() + hours * 3600
        self.set_timer()
        threading.Thread(target=self.keep_checking, args=(self.turn,), daemon=True).start()

    def launch(self, fixed):
        try:
            self.process = subprocess.Popen(self.command(fixed), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
        except OSError:
            self.note = ""
            raise Refuse(500, "cloudflared를 실행하지 못했어요. 백신이나 학교 보안 설정이 막았는지 확인해 주세요.") from None
        threading.Thread(target=self.watch, args=(self.process, fixed), daemon=True).start()

    def extend(self):
        if not self.is_open():
            raise Refuse(409, "온라인 접속이 이미 닫혔어요. 다시 열어 주세요.")
        self.until = min(self.until + 3600, time.time() + 8 * 3600)
        self.set_timer()

    def set_timer(self):
        if self.timer:
            self.timer.cancel()
        self.timer = threading.Timer(max(0, self.until - time.time()), self.expire)
        self.timer.daemon = True
        self.timer.start()

    def watch(self, process, fixed):
        blocked, began = False, time.time()
        for line in process.stderr:
            blocked = blocked or "failed to request quick Tunnel" in line or "token is not valid" in line
            found = None if fixed else re.search(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com", line)
            if found:
                self.update(process, found[0], "")
        process.wait()
        process.stderr.close()
        if not fixed:
            return self.update(process, "", "임시 주소를 만들지 못했어요. 이 네트워크나 보안 프로그램이 trycloudflare.com을 막았을 수 있어요. 전산 담당자에게 확인하거나 고정 주소를 써 주세요." if blocked else "온라인 연결이 끊겨서 닫았어요. 다시 열어 주세요.")
        if blocked:
            return self.update(process, "", "연결 토큰이 맞지 않아 닫았어요. tunnel-token.txt의 내용을 확인해 주세요.")
        # 고정 주소는 그대로이므로 다시 이으면 학생은 하던 화면에서 이어진다.
        self.wait = 2 if time.time() - began > 60 else min(self.wait * 2, 30)
        self.update(process, fixed, "연결 프로그램이 멈춰 다시 잇고 있어요.")
        time.sleep(self.wait)
        with self.board.lock:
            if self.process is process and self.is_open():
                try:
                    self.launch(fixed)
                except Refuse as e:
                    self.close()
                    self.note = e.message
                    self.board.bump()

    def update(self, process, url, note):
        with self.board.lock:
            if self.process is process:
                if not url:  # 연결 프로그램이 끝났으면 열려 있다고 보이지 않게 닫는다.
                    self.close()
                self.url, self.note = url, note
                self.board.bump()

    # ---- 실제 인터넷 주소로 들어와지는지 확인 ----
    def look(self, url):
        """학생처럼 인터넷 주소로 들어가 본다. 결과: good, slow, wrong(다른 곳으로 연결), open(교사 입구로 연결), bad."""
        began = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(url + "/api/info", headers={"User-Agent": "ClassBoard"}), timeout=10) as r:
                info = json.loads(r.read(5000))
        except urllib.error.HTTPError as e:
            e.close()
            return "bad" if e.code >= 500 else "wrong"  # 5xx는 Tunnel이 아직 이어지지 않은 때에도 나온다.
        except ValueError:
            return "wrong"
        except OSError:
            return "bad"
        if not isinstance(info, dict) or info.get("id") != self.board.id:
            return "wrong"
        return "open" if not info.get("online") else "slow" if time.time() - began > 1.5 else "good"

    def keep_checking(self, turn, pause=30):
        misses = 0
        while True:
            with self.board.lock:
                url = self.url if self.turn == turn and self.is_open() else None
            if url is None:
                return
            found = self.look(url) if url else ""
            misses = 0 if found in ("good", "slow") else misses + 1
            with self.board.lock:
                if self.turn != turn:
                    return
                if found == "open":
                    self.close()
                    self.note = f"고정 주소가 교사 화면까지 인터넷에 열고 있어서 닫았어요. Cloudflare 설정에서 연결할 곳을 http://127.0.0.1:{self.port}(으)로 바꿔 주세요."
                    return self.board.bump()
                if found in ("good", "slow") and self.note:
                    self.note = ""
                    self.board.bump()
                if found != self.check and (found in ("good", "slow") or misses > 2):
                    self.check = found
                    self.board.bump()
            time.sleep(pause if found in ("good", "slow") else 3)

    def expire(self):
        with self.board.lock:
            if not self.is_open():
                self.close()
                self.board.bump()

    def close(self):
        process, self.process = self.process, None
        if self.timer:
            self.timer.cancel()
        self.until, self.url, self.note, self.timer, self.check = 0, "", "", None, ""
        self.turn += 1
        if process and process.poll() is None:
            process.terminate()

    def state(self, fixed):
        return dict(open=self.is_open(), until=time.strftime("%H:%M", time.localtime(self.until)) if self.until else "", url=self.url, note=self.note, check=self.check, fixed=fixed, auto=bool(self.token_file()), port=self.port, ready=bool(fixed and not self.token_file() or self.program()))


class Board:
    def __init__(self, folder):
        folder.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.changed = threading.Condition(self.lock)
        self.waiters, self.done, self.id = 0, OrderedDict(), secrets.token_hex(8)
        self.backups = folder / "backup"
        self.backups.mkdir(exist_ok=True)
        self.bring_back(folder)
        self.db = sqlite3.connect(folder / "board.sqlite", check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA secure_delete=ON")  # 지운 별명과 카드가 파일에 남지 않게 한다.
        self.db.executescript(
            "CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT NOT NULL);"
            "CREATE TABLE IF NOT EXISTS cards(id INTEGER PRIMARY KEY AUTOINCREMENT, g INTEGER NOT NULL, gone INTEGER NOT NULL DEFAULT 0, body TEXT NOT NULL);"
            "CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, role TEXT NOT NULL, g INTEGER NOT NULL, nick TEXT NOT NULL);"
            # pin이 비어 있으면 다음에 들어올 때 새 개인 번호를 정한다. fb는 본인과 교사만 본다.
            "CREATE TABLE IF NOT EXISTS students(id INTEGER PRIMARY KEY AUTOINCREMENT, g INTEGER NOT NULL, nick TEXT NOT NULL, pin TEXT NOT NULL, fb TEXT NOT NULL DEFAULT '[]', notes TEXT NOT NULL DEFAULT '[]', UNIQUE(g,nick));"
            "CREATE TABLE IF NOT EXISTS log(id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, g INTEGER NOT NULL, cid INTEGER NOT NULL, t TEXT NOT NULL, who TEXT NOT NULL, what TEXT NOT NULL);"
        )
        if "sid" not in [c[1] for c in self.db.execute("PRAGMA table_info(sessions)")]:
            # v0.2.0까지는 개인 번호가 없었으므로 학생은 한 번 다시 들어와야 한다.
            self.db.execute("ALTER TABLE sessions ADD COLUMN sid INTEGER NOT NULL DEFAULT 0")
            self.db.execute("DELETE FROM sessions WHERE role='student'")
        if "notes" not in [c[1] for c in self.db.execute("PRAGMA table_info(students)")]:
            self.db.execute("ALTER TABLE students ADD COLUMN notes TEXT NOT NULL DEFAULT '[]'")  # v0.6.0까지는 성찰이 없었다.
        # 서버를 다시 켜도 화면이 옛 번호와 헷갈리지 않도록 시각에서 시작한다.
        self.version = int(time.time() * 1000)
        self.fails = {}
        self.online = Online(self)
        self.files = folder / "files"
        self.files.mkdir(exist_ok=True)
        for left in self.files.glob("*.part"):
            left.unlink(missing_ok=True)
        self.sweep()
        self.saved, self.saved_at, self.saved_error, self.temp = None, "", False, False

    # ---- 백업 ----
    def bring_back(self, folder):
        """data 폴더에 restore.sqlite가 있으면 그 자료로 바꾼다. 쓰던 자료는 백업 폴더에 남긴다."""
        source, now = folder / "restore.sqlite", folder / "board.sqlite"
        if not source.exists():
            return
        db = sqlite3.connect(source)
        try:
            good = db.execute("PRAGMA quick_check").fetchone()[0] == "ok" and db.execute("SELECT 1 FROM meta WHERE k='password'").fetchone()
        except sqlite3.Error:
            good = False
        finally:
            db.close()
        if not good:
            raise sqlite3.DatabaseError("restore.sqlite가 수업 보드의 백업 파일이 아닙니다. 이 파일을 data 폴더에서 빼고 다시 켜세요.")
        if now.exists():
            kept = self.backups / "before-restore.sqlite"
            fresh = kept.with_suffix(".part")
            fresh.unlink(missing_ok=True)
            db = sqlite3.connect(now)
            try:
                db.execute("VACUUM INTO ?", (str(fresh),))
            except sqlite3.Error:
                fresh.unlink(missing_ok=True)  # 망가진 자료는 옮기지 못하므로 원본을 그대로 남긴다.
            finally:
                db.close()
            if fresh.exists():
                now.unlink()  # 다른 보드가 쓰고 있으면 여기서 멈추고 아무것도 바꾸지 않는다.
                fresh.replace(kept)
            else:
                now.replace(folder / f"broken-{int(time.time())}.sqlite")
            for tail in ("-wal", "-shm"):
                Path(str(now) + tail).unlink(missing_ok=True)
        source.replace(now)

    def backup(self):
        """바뀐 것이 있으면 오늘 백업을 새로 쓴다. 첨부 파일은 넣지 않는다."""
        with self.lock:
            if self.saved == self.version or not self.meta("password"):
                return
            part = self.backups / "new.part"
            try:
                part.unlink(missing_ok=True)
                self.db.execute("VACUUM INTO ?", (str(part),))
                part.replace(self.backups / f"board-{date.today().isoformat()}.sqlite")
                for old in sorted(self.backups.glob("board-*.sqlite"))[:-KEEP]:
                    old.unlink()
                self.saved_at, self.saved_error = time.strftime("%Y-%m-%d %H:%M"), False
            except (OSError, sqlite3.Error):
                self.saved_error = True
            self.bump()
            self.saved = self.version

    def backup_often(self):
        while True:
            self.backup()
            time.sleep(600)

    def wipe(self):
        """모두 지울 때 백업과 저장 기록에도 남지 않게 한다."""
        for path in self.backups.iterdir():
            path.unlink(missing_ok=True)
        self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.saved_at = ""
        self.sweep()

    def touch(self, g):
        """모둠이 마지막으로 보드를 움직인 시각."""
        self.set_meta("act", dict(self.meta("act", {}), **{str(g): int(time.time())}))

    def log(self, who, what, cid=0, g=0, title=""):
        self.db.execute("INSERT INTO log(at,g,cid,t,who,what) VALUES(?,?,?,?,?,?)", (time.strftime("%Y-%m-%d %H:%M"), g, cid, title, who, what))
        self.db.execute("DELETE FROM log WHERE id<=(SELECT MAX(id) FROM log)-?", (MAX_LOG,))

    # ---- 저장소 ----
    def meta(self, key, default=None):
        row = self.db.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_meta(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, json.dumps(value, ensure_ascii=False)))

    def add_card(self, g, title, who="", days=7):
        if self.db.execute("SELECT COUNT(*) FROM cards").fetchone()[0] >= MAX_CARDS:
            raise Refuse(400, "카드가 너무 많아요. 선생님이 휴지통을 비우면 더 만들 수 있어요.")
        body = dict(t=title, who=who, st=0, due=(date.today() + timedelta(days=days)).isoformat(), link="", stuck="", res="", again="", files=[], fb=[], steps=[], req="")
        return self.db.execute("INSERT INTO cards(g,body) VALUES(?,?)", (g, json.dumps(body, ensure_ascii=False))).lastrowid

    def new_session(self, role, g=0, nick="", sid=0):
        token = secrets.token_urlsafe(32)
        self.db.execute("INSERT INTO sessions(token,role,g,nick,sid) VALUES(?,?,?,?,?)", (digest(token), role, g, nick, sid))
        return token

    def new_code(self):
        self.set_meta("code", "".join(secrets.choice(LETTERS) for _ in range(6)))

    def session(self, token):
        row = self.db.execute("SELECT role,g,nick,sid FROM sessions WHERE token=?", (digest(token),)).fetchone() if token else None
        if not row:
            raise Refuse(401, "다시 들어와 주세요.")
        return dict(role=row[0], g=row[1], nick=row[2], sid=row[3], token=digest(token))

    # ---- 잘못된 시도 제한 ----
    def throttle(self, kind, ip, limit):
        now = time.time()
        recent = [t for t in self.fails.get((kind, ip), []) if now - t < 300]
        self.fails[(kind, ip)] = recent
        if len(recent) >= limit:
            raise Refuse(429, "여러 번 틀렸어요. 5분 뒤에 다시 해 주세요.")

    def failed(self, kind, ip, message):
        if len(self.fails) > 5000:  # 오래된 기록이 끝없이 쌓이지 않게 한다.
            self.fails = {k: v for k, v in self.fails.items() if v and time.time() - v[-1] < 300}
        self.fails.setdefault((kind, ip), []).append(time.time())
        raise Refuse(403, message)

    # ---- 첨부 파일 ----
    def sweep(self):
        """어느 카드에도 없는 파일을 디스크에서 지운다."""
        rows = self.db.execute("SELECT body FROM cards").fetchall()
        kept = self.backups / "before-restore.sqlite"
        if kept.exists():  # 백업을 잘못 골랐을 때 돌아갈 수 있게 그 자료의 파일도 남긴다.
            db = sqlite3.connect(kept)
            try:
                rows += db.execute("SELECT body FROM cards").fetchall()
            except sqlite3.Error:
                return
            finally:
                db.close()
        used = {f["id"] for (raw,) in rows for f in load_card(raw)["files"]}
        for path in self.files.iterdir():
            if path.suffix != ".part" and path.name not in used:
                try:
                    path.unlink()
                except OSError:
                    pass  # 누가 내려받는 중이면 다음에 지운다.

    def file_card(self, who, cid):
        row = self.db.execute("SELECT g,body FROM cards WHERE id=? AND gone=0", (cid,)).fetchone()
        if not row or (who["role"] != "teacher" and row[0] != who["g"]):
            raise Refuse(404, "카드가 없어요. 다른 사람이 지웠을 수 있어요.")
        card = load_card(row[1])
        check_editable(card, who["role"] == "teacher")
        if len(card["files"]) >= MAX_FILES:
            raise Refuse(400, f"파일은 카드마다 {MAX_FILES}개까지 올릴 수 있어요.")
        return card

    def attach(self, who, cid, name, size, part):
        card = self.file_card(who, cid)  # 올리는 동안 상태가 바뀌었을 수 있어 다시 확인한다.
        fid = part.stem
        card["files"].append(dict(id=fid, name=name, size=size, by=who["nick"]))
        if who["role"] == "student":
            self.touch(who["g"])
        self.log(who["nick"] or "선생님", f"파일을 올림: {name}", cid, self.db.execute("SELECT g FROM cards WHERE id=?", (cid,)).fetchone()[0], card["t"])
        self.db.execute("UPDATE cards SET body=? WHERE id=?", (json.dumps(card, ensure_ascii=False), cid))
        part.replace(self.files / fid)

    def find_file(self, who, fid):
        for g, raw in self.db.execute("SELECT g,body FROM cards WHERE gone=0"):
            for f in load_card(raw)["files"]:
                if f["id"] == fid and (who["role"] == "teacher" or g == who["g"]):
                    return f
        raise Refuse(404, "파일이 없어요. 다른 사람이 지웠을 수 있어요.")

    # ---- 화면에 보낼 상태 ----
    def state(self, who):
        teacher = who["role"] == "teacher"
        rows = self.db.execute("SELECT id,g,body FROM cards WHERE gone=0" + ("" if teacher else " AND g=?") + " ORDER BY id", () if teacher else (who["g"],))
        cards = []
        for cid, g, body in rows:
            card = dict(load_card(body), id=cid, g=g)
            del card["hist"]
            if not teacher:
                card["req"] = bool(card["req"])  # 승인 전 초안은 학생에게 보내지 않는다.
            cards.append(card)
        members = {}
        for g, nick in self.db.execute("SELECT g,nick FROM students ORDER BY g,nick"):
            if teacher or g == who["g"]:
                members.setdefault(g, []).append(nick)
        out = dict(v=self.version, role=who["role"], g=who["g"], nick=who["nick"], title=self.meta("title"), groups=self.meta("groups"), today=date.today().isoformat(), cards=cards, members=members, wrap=self.wrap()["on"])
        if teacher:
            out.update(code=self.meta("code"), urls=self.urls, online=self.online.state(self.meta("url", "")))
            out["students"] = [dict(id=i, g=g, nick=n, fb=json.loads(fb), pin=bool(pin), notes=json.loads(notes)) for i, g, n, fb, pin, notes in self.db.execute("SELECT id,g,nick,fb,pin,notes FROM students ORDER BY g,nick")]
            out["trash"] = [dict(id=i, g=g, t=c["t"], files=len(c["files"]), **c.get("del", dict(by="", at=""))) for i, g, c in ((i, g, load_card(raw)) for i, g, raw in self.db.execute("SELECT id,g,body FROM cards WHERE gone=1 ORDER BY id DESC"))]
            out["log"] = [dict(at=at, g=g, id=cid, t=t, who=w, what=what) for at, g, cid, t, w, what in self.db.execute("SELECT at,g,cid,t,who,what FROM log ORDER BY id DESC LIMIT 200")]
            out["act"], out["phrases"] = self.meta("act", {}), self.meta("phrases", PHRASES)
            out["backup"] = dict(at=self.saved_at, error=self.saved_error, temp=self.temp)
        else:
            row = self.db.execute("SELECT fb,notes FROM students WHERE id=?", (who["sid"],)).fetchone()
            out["fb"], out["notes"] = (json.loads(row[0]), json.loads(row[1])) if row else ([], [])
        return out

    # ---- 수업 마무리와 기록 ----
    def wrap(self):
        """오늘 수업 마무리를 열었는지(today)와 지금도 열려 있는지(on). 날이 바뀌면 저절로 닫힌다."""
        w = self.meta("wrap", {})
        today = w.get("d") == date.today().isoformat()
        return dict(today=today, on=today and w["on"])

    def reflect(self, body, who):
        if who["role"] != "student":
            raise Refuse(403, "성찰은 학생만 적을 수 있어요.")
        if not self.wrap()["today"]:  # 선생님이 닫은 뒤에도 쓰던 글은 그날 안에 보낼 수 있다.
            raise Refuse(409, "지금은 수업 마무리 시간이 아니에요.")
        note = dict(d=date.today().isoformat(), did=text(body, "did", 300, True), hard=text(body, "hard", 300), next=text(body, "next", 300))
        row = self.db.execute("SELECT notes FROM students WHERE id=?", (who["sid"],)).fetchone()
        if not row:
            raise Refuse(401, "다시 들어와 주세요.")
        notes = [n for n in json.loads(row[0]) if n["d"] != note["d"]] + [note]
        self.db.execute("UPDATE students SET notes=? WHERE id=?", (json.dumps(notes[-MAX_NOTES:], ensure_ascii=False), who["sid"]))

    def export(self, who, sid=0):
        """학생별 기록을 엑셀 파일로 만든다. sid가 있으면 그 학생의 것만 담는다."""
        if who["role"] != "teacher":
            raise Refuse(403, "선생님만 할 수 있어요.")
        students = [(g, n, json.loads(fb), json.loads(notes)) for i, g, n, fb, notes in self.db.execute("SELECT id,g,nick,fb,notes FROM students ORDER BY g,nick") if sid in (0, i)]
        if sid and not students:
            raise Refuse(404, "학생이 없어요. 이미 내보냈을 수 있어요.")
        only = {(g, n) for g, n, _, _ in students} if sid else None
        keep = lambda g, n: only is None or (g, n) in only
        cards = [(g, load_card(raw)) for g, raw in self.db.execute("SELECT g,body FROM cards WHERE gone=0 ORDER BY g,id")]
        today, done = date.today().isoformat(), lambda c: c["st"] == 3 and c["res"] == "ok"
        redos = lambda c, n=None: sum(h["w"] == "보완 필요" and n in (None, h["who"]) for h in c["hist"])
        total, tasks, story = [], [], []
        for g, nick, fb, notes in students:
            own = [c for cg, c in cards if cg == g and c["who"] == nick]
            total.append([f"{g}모둠", nick, len(own), sum(map(done, own)), sum(c["st"] == 2 for c in own), sum(not done(c) and c["res"] == "redo" for c in own),
                          sum(bool(c["stuck"]) and not done(c) for c in own), sum(not done(c) and bool(c["due"]) and c["due"] < today for c in own),
                          sum(redos(c, nick) for cg, c in cards if cg == g), sum(f["by"] == nick for cg, c in cards if cg == g for f in c["files"]), len(fb), len(notes)])
            story += [[f"{g}모둠", nick, f["d"], "개인 피드백", "", f["t"]] for f in fb]
        for g, c in cards:
            if keep(g, c["who"]):
                result = "통과" if done(c) else "보완 필요" if c["st"] == 3 else "보완하는 중" if c["res"] == "redo" else ""
                tasks.append([f"{g}모둠", c["who"] or "담당 미정", c["t"], STAGES[c["st"]], result, c["due"], redos(c), c["stuck"], c["link"], "\n".join(f["name"] for f in c["files"])])
            known = sum(bool(h["t"]) for h in c["hist"])
            old = [dict(at="", who=c["who"], w="피드백", t=t) for t in c["fb"][:max(len(c["fb"]) - known, 0)]]  # 이력을 남기기 전의 피드백
            story += [[f"{g}모둠", h["who"] or "담당 미정", h["at"], h["w"], c["t"], h["t"]] for h in old + c["hist"] if keep(g, h["who"])]
        story.sort(key=lambda r: (int(r[0][:-2]), r[1], r[2]))
        return sheet_file([
            ("학생별 요약", (9, 14, 10, 8, 10, 10, 8, 10, 10, 10, 12, 10), [["모둠", "학생", "맡은 과제", "통과", "검토 중", "보완 중", "막힘", "마감 지남", "보완 횟수", "올린 파일", "개인 피드백", "성찰"]] + total),
            ("과제", (9, 14, 30, 12, 12, 13, 10, 30, 36, 30), [["모둠", "담당", "과제", "단계", "결과", "마감일", "보완 횟수", "막힌 점", "결과물 링크", "올린 파일"]] + tasks),
            ("피드백과 보완 과정", (9, 14, 18, 16, 30, 60), [["모둠", "학생", "날짜", "구분", "과제", "내용"]] + story),
            ("수업 성찰", (9, 14, 13, 40, 40, 40), [["모둠", "학생", "날짜", "오늘 한 일", "어려웠던 점", "다음에 할 일"]] + [[f"{g}모둠", n, x["d"], x["did"], x["hard"], x["next"]] for g, n, _, notes in students for x in notes]),
            ("안내", (100,), [["읽어 주세요"], [f"수업: {self.meta('title')}"], [f"내보낸 때: {time.strftime('%Y-%m-%d %H:%M')}"],
                             ["카드의 담당으로 정한 과제만 셉니다. 같은 모둠 학생끼리 담당과 내용을 바꿀 수 있으니 평가의 근거가 아니라 참고 자료로만 쓰세요."],
                             ["보완 횟수와 날짜는 v0.7.0부터 기록합니다. 그 전의 피드백은 날짜가 비어 있고, 그 전의 보완은 횟수에 들어가지 않습니다."],
                             ["휴지통에 있는 카드와 내보낸 학생의 개인 피드백, 성찰은 들어 있지 않습니다."]]),
        ])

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
        return self.enter_student(number(body, "g", 1, self.meta("groups")), text(body, "nick", 10, True), body.get("pin"))

    def enter_student(self, g, nick, pin):
        if not isinstance(pin, str) or not re.fullmatch(r"[0-9]{4}", pin):
            raise Refuse(400, "개인 번호는 숫자 4자리로 적어 주세요.")
        self.touch(g)  # 거절되면 함께 되돌려진다.
        row = self.db.execute("SELECT id,pin FROM students WHERE g=? AND nick=?", (g, nick)).fetchone()
        if row and row[1]:
            self.throttle("pin", row[0], 10)
            salt, want = json.loads(row[1])
            if not hmac.compare_digest(hash_password(pin, salt), want):
                self.failed("pin", row[0], "이미 쓰고 있는 별명이에요. 본인이면 개인 번호를 확인하고, 처음이면 다른 별명을 써 주세요.")
            return self.new_session("student", g, nick, row[0])
        salt = secrets.token_hex(16)
        saved = json.dumps([salt, hash_password(pin, salt)])
        if row:
            self.db.execute("UPDATE students SET pin=? WHERE id=?", (saved, row[0]))
            return self.new_session("student", g, nick, row[0])
        if self.db.execute("SELECT COUNT(*) FROM students").fetchone()[0] >= MAX_STUDENTS:
            raise Refuse(400, "학생이 너무 많아요. 선생님에게 알려 주세요.")
        sid = self.db.execute("INSERT INTO students(g,nick,pin) VALUES(?,?,?)", (g, nick, saved)).lastrowid
        return self.new_session("student", g, nick, sid)

    def act_student(self, action, body):
        """교사가 학생 한 명에게 하는 일."""
        sid = number(body, "sid", 1, 2**53)
        row = self.db.execute("SELECT fb FROM students WHERE id=?", (sid,)).fetchone()
        if not row:
            raise Refuse(404, "학생이 없어요. 이미 내보냈을 수 있어요.")
        fb = json.loads(row[0])
        if action == "sfb":
            fb = (fb + [dict(id=secrets.token_hex(8), t=text(body, "text", 500, True), d=date.today().isoformat())])[-50:]
        elif action == "unsfb":
            fb = [f for f in fb if f["id"] != body.get("fid")]
        else:
            self.db.execute("DELETE FROM sessions WHERE sid=?", (sid,))
            if action == "pin":
                self.db.execute("UPDATE students SET pin='' WHERE id=?", (sid,))
            else:
                self.db.execute("DELETE FROM students WHERE id=?", (sid,))
            return
        self.db.execute("UPDATE students SET fb=? WHERE id=?", (json.dumps(fb, ensure_ascii=False), sid))

    # ---- 보드 바꾸기 ----
    def act(self, action, body, who):
        teacher = who["role"] == "teacher"
        me = "선생님" if teacher else who["nick"]
        if action == "leave":
            self.db.execute("DELETE FROM sessions WHERE token=?", (who["token"],))
            return
        now = int(time.time())
        if not teacher:
            self.touch(who["g"])
        if action == "reflect":
            return self.reflect(body, who)
        if action == "add":
            g = number(body, "g", 1, self.meta("groups")) if teacher else who["g"]
            title = text(body, "t", 60, True)
            return self.log(me, "카드를 추가함", self.add_card(g, title, who["nick"]), g, title)
        if action in ("all", "code", "clear", "req", "drop", "fb", "review", "reopen", "sfb", "unsfb", "pin", "kick", "online", "offline", "extend", "url", "purge", "phrase", "unphrase", "wrap") and not teacher:
            raise Refuse(403, "선생님만 할 수 있어요.")
        if action in ("sfb", "unsfb", "pin", "kick"):
            return self.act_student(action, body)
        if action == "wrap":
            return self.set_meta("wrap", dict(d=date.today().isoformat(), on=body.get("on") is True))
        if action == "online":
            return self.online.open(number(body, "hours", 1, 8), self.meta("url", ""))
        if action == "extend":
            return self.online.extend()
        if action == "offline":
            return self.online.close()
        if action == "url":
            url = text(body, "url", 200).rstrip("/")
            if url and not re.fullmatch(r"https://[A-Za-z0-9.-]+\.[A-Za-z]{2,}", url):
                raise Refuse(400, "https://로 시작하는 주소만 적어 주세요. 뒤에 다른 경로는 붙이지 않아요.")
            self.online.close()
            return self.set_meta("url", url)
        if action == "all":
            title = text(body, "t", 60, True)
            for g in range(1, self.meta("groups") + 1):
                self.add_card(g, title)
            return self.log(me, "모든 모둠에 카드를 추가함", title=title)
        if action in ("phrase", "unphrase"):
            line, lines = text(body, "text", 200, True), self.meta("phrases", PHRASES)
            lines = [x for x in lines if x != line]
            if action == "phrase":
                if len(lines) >= MAX_PHRASES:
                    raise Refuse(400, f"문구는 {MAX_PHRASES}개까지 저장할 수 있어요. 쓰지 않는 문구를 지워 주세요.")
                lines.append(line)
            return self.set_meta("phrases", lines)
        if action == "purge":
            self.db.execute("DELETE FROM cards WHERE gone=1")
            return self.log(me, "휴지통을 비움")
        if action in ("code", "clear"):
            if action == "clear":
                self.db.execute("DELETE FROM cards")
                self.db.execute("DELETE FROM students")
                self.db.execute("DELETE FROM log")
                self.set_meta("act", {})
                self.set_meta("wrap", {})
            self.db.execute("DELETE FROM sessions WHERE role='student'")
            return self.new_code()

        cid = number(body, "id", 1, 2**53)
        row = self.db.execute("SELECT g,gone,body FROM cards WHERE id=?", (cid,)).fetchone()
        if not row or (not teacher and row[0] != who["g"]) or (row[1] and action != "restore"):
            raise Refuse(404, "카드가 없어요. 다른 사람이 지웠을 수 있어요.")
        card = load_card(row[2])
        check_editable(card, teacher, action, body.get("st"))

        if action in ("del", "restore"):
            if action == "del":
                card["del"] = dict(by=me, at=time.strftime("%Y-%m-%d %H:%M"))
            elif not teacher and card.get("del", {}).get("by") != me:
                raise Refuse(403, "다른 사람이 지운 카드는 선생님만 되살릴 수 있어요.")
            else:
                card.pop("del", None)
            self.db.execute("UPDATE cards SET gone=?, body=? WHERE id=?", (int(action == "del"), json.dumps(card, ensure_ascii=False), cid))
            return self.log(me, "카드를 지움" if action == "del" else "카드를 되살림", cid, row[0], card["t"])
        what = ""

        def keep(w, t=""):
            card["hist"] = (card["hist"] + [dict(at=time.strftime("%Y-%m-%d %H:%M"), who=card["who"], w=w, t=t)])[-MAX_HIST:]
        if action == "move":
            to = number(body, "st", 0, 3)
            if to == 3:
                raise Refuse(403, "검토 결과는 선생님이 통과나 보완 필요를 정하면 나타나요.")
            if card["st"] != number(body, "from", 0, 3):
                raise Refuse(409, "다른 사람이 먼저 옮긴 카드예요. 지금 위치를 확인해 주세요.")
            what = f"{STAGES[card['st']]}에서 {STAGES[to]}(으)로 옮김"
            card["st"] = to
            card["asked_at"] = now if to == 2 else 0
            if to == 2 and not teacher:
                keep("다시 검토 요청" if card["res"] == "redo" else "검토 요청")
            card["again"] = ""
            if card["res"] == "ok":
                card["res"] = ""  # 교사가 통과를 거둔 경우. 보완 필요는 다시 검토받을 때까지 남긴다.
        elif action == "review":
            if card["st"] not in (2, 3):
                raise Refuse(409, "학생이 검토 요청을 취소했어요. 카드를 다시 확인해 주세요.")
            res, note = body.get("res"), text(body, "text", 500)
            if res not in ("ok", "redo"):
                raise Refuse(400, "입력 형식이 맞지 않아요.")
            if res == "redo" and not note:
                raise Refuse(400, "무엇을 보완하면 되는지 피드백에 적어 주세요.")
            card["st"], card["res"], card["again"], card["asked_at"] = 3, res, "", 0
            keep("통과" if res == "ok" else "보완 필요", note)
            what = "통과로 정함" if res == "ok" else "보완 필요로 정함"
            if note:
                card["fb"] = (card["fb"] + [note])[-30:]
            if res == "ok":
                card["stuck"] = card["req"] = ""
        elif action == "unfile":
            what = "".join(f"파일을 지움: {f['name']}" for f in card["files"] if f["id"] == body.get("file"))
            card["files"] = [f for f in card["files"] if f["id"] != body.get("file")]
        elif action == "again":
            if teacher or card["st"] != 3 or card["res"] != "ok":
                raise Refuse(409, "통과한 카드만 수정 요청을 보낼 수 있어요.")
            card["again"] = text(body, "text", 100)  # 빈 글이면 요청을 취소한다.
            card["again_at"] = now if card["again"] else 0
            what = "수정을 요청함" if card["again"] else "수정 요청을 취소함"
        elif action == "reopen":
            if not card["again"]:
                raise Refuse(409, "학생이 수정 요청을 취소했거나 이미 처리했어요.")
            card["again"] = ""
            what = "수정을 허락함" if body.get("ok") is True else "통과를 유지함"
            if body.get("ok") is True:
                card["st"], card["res"] = 1, ""
                keep("통과 후 수정 허락")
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
                if card[key] != value:
                    what += (", " if what else "") + (f"담당을 {card[key] or '미정'}에서 {value or '미정'}(으)로 바꿈" if key == "who" else f"{FIELDS[key]} 고침")
                if key == "stuck" and bool(card[key]) != bool(value):  # 글만 고치면 기다린 시간은 이어진다.
                    card["stuck_at"] = now if value else 0
                if key == "stuck" and card[key] != value:
                    card["helped_at"] = 0  # 막힌 점을 고쳐 쓰면 다시 도움이 필요한 것으로 본다.
                card[key] = value
        elif action == "step":
            i = number(body, "i", 0, max(len(card["steps"]) - 1, 0))
            if not card["steps"]:
                raise Refuse(409, "단계가 바뀌었어요. 다시 확인해 주세요.")
            card["steps"][i]["ok"] = body.get("ok") is True
        elif action == "ask":
            if not card["req"]:
                card["req_at"] = now
                card["req"] = "\n".join(next(steps for pattern, steps in DRAFTS if re.search(pattern, card["t"])))
        elif action == "req":
            steps = [line.strip() for line in text(body, "text", 1000, True).splitlines() if line.strip()]
            if not card["req"]:
                raise Refuse(409, "이미 처리한 초안이에요.")
            card["steps"], card["req"] = [dict(t=s, ok=False) for s in steps[:20]], ""
        elif action == "drop":
            card["req"] = ""
        elif action == "fb":
            note = text(body, "text", 500, True)
            card["fb"] = (card["fb"] + [note])[-30:]
            keep("피드백", note)
            if card["stuck"]:
                card["helped_at"] = now
        else:
            raise Refuse(404, "없는 기능이에요.")
        self.db.execute("UPDATE cards SET body=? WHERE id=?", (json.dumps(card, ensure_ascii=False), cid))
        if what:
            self.log(me, what, cid, row[0], card["t"])

    def bump(self):
        """바뀌었음을 알리고, 기다리던 화면을 깨운다. lock을 잡고 부른다."""
        self.version += 1
        self.changed.notify_all()

    def look(self, who, seen, wait):
        """화면이 가진 것(seen)과 달라질 때까지 최대 wait초 기다렸다가 상태를 돌려준다.

        다른 모둠의 일처럼 이 사람에게 보이지 않는 변화에는 답하지 않는다.
        """
        end, waiting = time.time() + min(wait, MAX_WAIT), False
        with self.lock:
            try:
                while True:
                    data = self.state(who())
                    v = data.pop("v")
                    raw = json.dumps(data, ensure_ascii=False)
                    h = hashlib.sha256(raw.encode()).hexdigest()[:16]
                    if h != seen:
                        return dict(data, v=v, h=h, now=int(time.time()))
                    left = end - time.time()
                    if left <= 0 or (not waiting and self.waiters >= MAX_WAITERS):
                        return dict(same=True)
                    if not waiting:
                        waiting = True
                        self.waiters += 1
                    self.changed.wait(left)
            finally:
                self.waiters -= waiting

    def once(self, key, work):
        """같은 요청이 다시 오면(답이 중간에 사라져 화면이 다시 보낸 경우) 두 번 처리하지 않는다."""
        with self.lock:
            if key and key in self.done:
                return
            self.change(work)
            if key:
                self.done[key] = True
                while len(self.done) > 3000:
                    self.done.popitem(last=False)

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
            self.bump()
            return result


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version, sys_version = "ClassBoard", ""
    timeout = 20
    board = None
    online = False  # 인터넷용 입구인지. 이 입구로는 교사 기능을 쓸 수 없다.

    def log_message(self, *args):
        pass  # 접속 기록을 남기지 않는다.

    def reply(self, status, data, kind="application/json", tag=""):
        raw = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
        packed = len(raw) > 600 and "gzip" in self.headers.get("Accept-Encoding", "")
        if packed:
            raw = gzip.compress(raw, 5)
        self.send_response(status)
        if packed:
            self.send_header("Content-Encoding", "gzip")
        if tag:  # 화면 파일은 바뀌지 않았으면 다시 보내지 않는다.
            self.send_header("ETag", tag)
            self.send_header("Vary", "Accept-Encoding")
        for key, value in {
            "Content-Type": kind + "; charset=utf-8", **({} if status == 304 else {"Content-Length": str(len(raw))}), "Cache-Control": "no-cache" if tag else "no-store",
            "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data: blob:; form-action 'none'; base-uri 'none'; frame-ancestors 'none'",
        }.items():
            self.send_header(key, value)
        if self.online:
            self.send_header("Strict-Transport-Security", "max-age=86400")
        self.end_headers()
        self.wfile.write(raw)

    def who(self):
        who = self.board.session(self.token())
        if self.online and who["role"] == "teacher":
            raise Refuse(401, "선생님 화면은 온라인에서 열 수 없어요.")
        return who

    def check_open(self):
        if self.online and not self.board.online.is_open():
            self.close_connection = True
            raise Refuse(503, "지금은 온라인 수업 시간이 아니에요.")
        if not self.online and self.headers.get("CF-Connecting-IP") and self.path != "/api/info":
            # Tunnel을 교사용 입구에 잘못 연결한 경우. 비밀번호를 알아도 들어올 수 없게 한다.
            self.close_connection = True
            raise Refuse(403, "이 주소는 온라인으로 쓸 수 없어요.")

    def address(self):
        # 온라인 입구에는 이 PC의 cloudflared만 연결하므로 Cloudflare가 알려 준 주소를 쓴다.
        return "online:" + self.headers.get("CF-Connecting-IP", "")[:45] if self.online else self.client_address[0]

    def token(self):
        value = self.headers.get("Authorization", "")
        return value[7:] if value.startswith("Bearer ") else ""

    def local(self):
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return not self.online and self.client_address[0] == "127.0.0.1" and host in ("127.0.0.1", "localhost")

    def request_key(self):
        rid = self.headers.get("X-Request", "")
        return (digest(self.token()), self.path, rid) if re.fullmatch(r"[A-Za-z0-9-]{8,40}", rid) else None

    def do_GET(self):
        url = urlsplit(self.path)
        try:
            if not self.online:
                self.check_open()
            if url.path in FILES:
                name, kind = FILES[url.path]
                raw = (WEB / name).read_bytes()
                tag = f'"{hashlib.sha256(raw).hexdigest()[:16]}"'
                same = tag in self.headers.get("If-None-Match", "")
                return self.reply(304 if same else 200, b"" if same else raw, kind, tag)
            if url.path == "/api/info" and self.online and not self.board.online.is_open():
                return self.reply(200, dict(ready=False, local=False, online=True, title="", groups=1, id=self.board.id))
            self.check_open()
            if url.path == "/api/info":
                with self.board.lock:
                    return self.reply(200, dict(ready=bool(self.board.meta("password")), local=self.local(), online=self.online, title=self.board.meta("title"), groups=self.board.meta("groups", 5), id=self.board.id))
            if url.path == "/api/state":
                query = parse_qs(url.query)
                wait = query.get("wait", ["0"])[0]

                def who():  # 기다리는 동안 내보내지거나 온라인 시간이 끝났는지도 다시 본다.
                    self.check_open()
                    return self.who()
                return self.reply(200, self.board.look(who, query.get("h", [""])[0], int(wait) if re.fullmatch(r"[0-9]{1,3}", wait) else 0))
            if url.path == "/api/export":
                sid = (parse_qs(url.query).get("sid") or ["0"])[0]
                with self.board.lock:
                    raw = self.board.export(self.who(), int(sid) if re.fullmatch(r"[0-9]{1,15}", sid) else -1)
                return self.reply(200, raw, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            if url.path == "/api/file":
                return self.download((parse_qs(url.query).get("id") or [""])[0])
            raise Refuse(404, "없는 주소예요.")
        except Refuse as e:
            self.reply(e.status, dict(error=e.message))

    def upload(self):
        self.close_connection = True  # 거절할 때 남은 내용을 읽지 않고 끊는다.
        board, part = self.board, None
        try:
            size, cid = int(self.headers.get("Content-Length") or 0), int(self.headers.get("X-Card") or 0)
            name = re.sub(r'[\x00-\x1f<>:"/\\|?*\u202a-\u202e\u2066-\u2069]', "_", unquote(self.headers.get("X-File-Name") or "")).strip(" .")[-100:]
            if not name or size <= 0:
                raise Refuse(400, "빈 파일은 올릴 수 없어요.")
            if size > MAX_FILE:
                raise Refuse(413, f"파일은 {MAX_FILE // 1024**2}MB까지 올릴 수 있어요.")
            with board.lock:
                who = self.who()
                board.file_card(who, cid)
                if size + sum(p.stat().st_size for p in board.files.iterdir()) > MAX_TOTAL:
                    raise Refuse(400, "저장 공간이 가득 찼어요. 선생님에게 알려 주세요.")
            head = self.rfile.read(min(size, 65536))
            check_file(name, head)
            part, left = board.files / (secrets.token_hex(16) + ".part"), size - len(head)
            with part.open("wb") as out:
                out.write(head)
                while left:
                    chunk = self.rfile.read(min(left, 65536))
                    if not chunk:
                        raise Refuse(400, "올리는 중에 연결이 끊겼어요.")
                    out.write(chunk)
                    left -= len(chunk)
            board.once(self.request_key(), lambda: board.attach(self.who(), cid, name, size, part))
            self.reply(200, dict(ok=True))
        finally:
            if part:
                part.unlink(missing_ok=True)

    def download(self, fid):
        with self.board.lock:
            f = self.board.find_file(self.who(), fid)
            try:
                source = (self.board.files / f["id"]).open("rb")
            except OSError:
                raise Refuse(404, "파일을 찾을 수 없어요.") from None
        with source:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(f["size"]))
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(f["name"]))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            while chunk := source.read(65536):
                self.wfile.write(chunk)

    def do_POST(self):
        try:
            self.check_open()
            if self.path == "/api/upload":
                return self.upload()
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
            if self.online and action in ("setup", "login"):
                raise Refuse(403, "선생님 화면은 온라인에서 열 수 없어요.")
            if action in ("setup", "login", "join"):
                token = board.change(lambda: board.enter(action, body, self.address(), self.local()))
                return self.reply(200, dict(token=token))
            board.once(self.request_key(), lambda: board.act(action, body, self.who()))
            if action in ("unfile", "purge", "clear"):
                with board.lock:
                    board.wipe() if action == "clear" else board.sweep()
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


def make_server(host, port, folder, online_port=0):
    board = Board(Path(folder))
    server = Server((host, port), type("BoardHandler", (Handler,), {"board": board}))
    try:  # 온라인 입구는 이 PC 안에서만 열고, 밖으로는 cloudflared가 연결한다.
        server.door = Server(("127.0.0.1", online_port), type("OnlineHandler", (Handler,), {"board": board, "online": True}))
        board.online.port = server.door.server_address[1]
        threading.Thread(target=server.door.serve_forever, daemon=True).start()
    except OSError:
        server.door = None
    board.urls = lan_urls(server.server_address[1]) if host == "0.0.0.0" else []
    return server


def in_temp(folder):
    """압축 프로그램 안에서 바로 실행하면 임시 폴더에 풀려, 자료가 곧 지워질 수 있다."""
    return folder.is_relative_to(Path(tempfile.gettempdir()).resolve())


def stay_awake():
    """보드가 켜져 있는 동안 컴퓨터가 저절로 절전에 들어가지 않게 한다. 화면은 꺼질 수 있다."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)


def give_up(message):
    print(message, flush=True)
    if FROZEN and sys.stdin and sys.stdin.isatty():
        try:
            input("Enter를 누르면 닫힙니다.")
        except EOFError:
            pass
    raise SystemExit(1)


def main():
    for stream in (sys.stdout, sys.stderr):
        if stream:
            stream.reconfigure(errors="replace")
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8010)
    p.add_argument("--online-port", type=int, default=8020, help="Tunnel을 연결할 이 PC 안의 포트")
    p.add_argument("--data", default=str(HOME / "data"))
    p.add_argument("--open", action=argparse.BooleanOptionalAction, default=FROZEN, help="브라우저에서 교사 화면 열기")
    a = p.parse_args()
    temp = FROZEN and Path(a.data) == HOME / "data" and in_temp(HOME)
    if temp and not (HOME / "data" / "board.sqlite").exists():
        give_up("압축 파일 안에서 바로 실행하면 수업 자료가 사라질 수 있어 켜지 않았습니다.\n압축을 문서 같은 폴더에 모두 푼 다음, 그 폴더의 ClassBoard.exe를 실행하세요.")
    try:
        server = make_server(a.host, a.port, a.data, a.online_port)
    except (OSError, sqlite3.Error) as e:
        give_up(f"수업 보드를 켜지 못했습니다. 이미 켜져 있는지, 이 폴더에 저장할 수 있는지 확인하세요.\n({e})")
    board = server.RequestHandlerClass.board
    board.temp = temp
    threading.Thread(target=board.backup_often, daemon=True).start()
    stay_awake()
    port = server.server_address[1]
    print(f"선생님 화면: http://localhost:{port}/#teacher", flush=True)
    for url in board.urls:
        print(f"학생 주소:   {url}", flush=True)
    print("이 창을 닫으면 수업 보드가 꺼집니다.", flush=True)
    if a.open:
        import webbrowser
        webbrowser.open(f"http://localhost:{port}/#teacher")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        board.online.close()
        board.backup()


if __name__ == "__main__":
    main()
