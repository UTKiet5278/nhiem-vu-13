"""Giao diện và API cục bộ cho hai agent lập báo cáo tuần."""

import argparse
import fcntl
import json
import logging
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from bao_cao_tuan import (
    DEFAULT_MODEL, DEFAULT_TIMEOUT, MAX_LOG_LENGTH, AgentError, Ollama,
    format_facts, parse_log, run_agents,
)

BASE = Path(__file__).resolve().parent
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}
JOB_URL = re.compile(r"/api/runs/([0-9a-f]{32})(?:/(bao-cao\.md|du-kien\.json))?")
ACTIVE = ("extracting", "writing")
MAX_REQUEST = 40_000


class BusyError(Exception):
    pass


def dumps(value):
    return json.dumps(value, ensure_ascii=False)


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Runs:
    def __init__(self, path, model, timeout, client_factory=Ollama):
        self.path = path
        self.model = model
        self.timeout = timeout
        self.client_factory = client_factory
        self.executor = ThreadPoolExecutor(max_workers=1)
        with closing(self.connect()) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, created TEXT NOT NULL, model TEXT NOT NULL,
                    status TEXT NOT NULL, line_count INTEGER NOT NULL, fact_count INTEGER NOT NULL DEFAULT 0,
                    error TEXT, result TEXT
                )
            """)
            db.execute("""UPDATE runs SET status = 'failed', error = ?
                          WHERE status IN ('extracting', 'writing')""",
                       ("Máy chủ đã khởi động lại giữa lượt chạy. Hãy tạo lại báo cáo.",))

    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    def start(self, lines):
        run_id = uuid4().hex
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM runs WHERE status IN (?, ?)", ACTIVE).fetchone():
                raise BusyError("Đang có một lượt xử lý. Hãy đợi lượt đó hoàn tất.")
            db.execute(
                "INSERT INTO runs (id, created, model, status, line_count) VALUES (?, ?, ?, ?, ?)",
                (run_id, timestamp(), self.model, "extracting", len(lines)),
            )
        self.executor.submit(self.process, run_id, lines)
        return run_id

    def process(self, run_id, lines):
        def record_handoff(count):
            with closing(self.connect()) as db, db:
                db.execute("UPDATE runs SET status = 'writing', fact_count = ? WHERE id = ?", (count, run_id))

        try:
            client = self.client_factory(self.model, self.timeout)
            data = run_agents(client, lines, record_handoff)
            with closing(self.connect()) as db, db:
                db.execute("UPDATE runs SET status = 'done', result = ? WHERE id = ?",
                           (dumps(data), run_id))
            return
        except AgentError as exc:
            error = str(exc)
        except Exception:
            logging.exception("Xử lý lượt %s thất bại", run_id)
            error = "Không lưu được kết quả. Hãy kiểm tra cửa sổ Terminal và thử lại."
        with closing(self.connect()) as db, db:
            db.execute("UPDATE runs SET status = 'failed', error = ? WHERE id = ?", (error, run_id))

    def history(self):
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute("""
                SELECT id, created, model, status, line_count, fact_count, error
                FROM runs ORDER BY rowid DESC LIMIT 20
            """)]

    def get(self, run_id):
        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            return None
        data = dict(row)
        if data["result"]:
            data["result"] = json.loads(data["result"])
        return data


class LocalServer(ThreadingHTTPServer):
    def __init__(self, address, runs):
        self.runs = runs
        self.sample = {
            "log": (BASE / "vi-du" / "nhat-ky.txt").read_text(encoding="utf-8-sig"),
            "model": runs.model,
            "limit": MAX_LOG_LENGTH,
        }
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(12)

    def log_message(self, format, *args):
        logging.debug(format, *args)

    def reply(self, status, payload, content_type, download=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{download}"')
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def json(self, status, data):
        self.reply(status, dumps(data).encode(), "application/json; charset=utf-8")

    def error(self, status, message):
        self.json(status, {"error": message})

    def local(self):
        port = self.server.server_port
        host = self.headers.get("Host")
        if host not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
            self.error(403, "Ứng dụng chỉ phục vụ trên máy này.")
            return False
        origin = self.headers.get("Origin")
        if origin and origin != f"http://{host}":
            self.error(403, "Nguồn yêu cầu không hợp lệ.")
            return False
        return True

    def do_GET(self):
        if not self.local():
            return
        path = urlsplit(self.path).path
        if path in STATIC:
            file, mimetype = STATIC[path]
            self.reply(200, (BASE / "giao-dien" / file).read_bytes(), mimetype)
        elif path == "/api/sample":
            self.json(200, self.server.sample)
        elif path == "/api/runs":
            self.json(200, {"runs": self.server.runs.history()})
        elif match := JOB_URL.fullmatch(path):
            run = self.server.runs.get(match[1])
            if run is None:
                self.error(404, "Không tìm thấy lượt chạy.")
            elif not match[2]:
                self.json(200, run)
            elif run["status"] != "done":
                self.error(409, "Kết quả chưa sẵn sàng.")
            else:
                result = run["result"]
                if match[2] == "bao-cao.md":
                    content, kind = result["markdown"], "text/markdown; charset=utf-8"
                else:
                    content = format_facts(result["facts"])
                    kind = "application/json; charset=utf-8"
                self.reply(200, content.encode(), kind, download=match[2])
        else:
            self.error(404, "Không tìm thấy nội dung.")

    def do_POST(self):
        if not self.local():
            return
        if urlsplit(self.path).path != "/api/runs":
            self.error(404, "Không tìm thấy chức năng.")
            return
        if self.headers.get_content_type() != "application/json":
            self.error(415, "Yêu cầu phải có nội dung JSON.")
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size <= 0:
                raise ValueError
            if size > MAX_REQUEST:
                self.error(413, "Nội dung gửi lên quá lớn.")
                return
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError
            run_id = self.server.runs.start(parse_log(data.get("log")))
        except (ValueError, TimeoutError):
            self.error(400, "Không đọc được nhật ký gửi lên.")
        except AgentError as exc:
            self.error(400, str(exc))
        except BusyError as exc:
            self.error(409, str(exc))
        else:
            self.json(HTTPStatus.ACCEPTED, {"id": run_id})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8013)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    parser.add_argument("--data-dir", type=Path, default=BASE / "du-lieu-app")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535 or args.timeout < 1:
        parser.error("Cổng hoặc thời gian chờ không hợp lệ.")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        args.data_dir.mkdir(parents=True, exist_ok=True)
        with (args.data_dir / ".server.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                parser.exit(1, "Thư mục dữ liệu đang được một máy chủ khác sử dụng.\n")
            runs = Runs(args.data_dir / "bao-cao.sqlite3", args.model, args.timeout)
            with LocalServer(("127.0.0.1", args.port), runs) as server:
                print(f"Mở http://127.0.0.1:{server.server_port} trên trình duyệt.", flush=True)
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
                finally:
                    runs.executor.shutdown()
    except OSError as exc:
        parser.exit(1, f"Không khởi động được máy chủ: {exc}\n")


if __name__ == "__main__":
    main()
