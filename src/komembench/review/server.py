"""Loopback-only review server with explicit routes and session-protected private APIs."""

import json
import secrets
import sqlite3
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from komembench.review.workflow import ConflictError, ReviewWorkflow, SaveRequest

ASSETS = Path(__file__).parent / "static"


class ReviewServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, workflow: ReviewWorkflow, port: int = 8765):
        if not 0 <= port <= 65535:
            raise ValueError("port must be between 0 and 65535")
        self.workflow = workflow
        self.token = secrets.token_urlsafe(32)
        super().__init__(("127.0.0.1", port), ReviewHandler)
        self.origin = f"http://127.0.0.1:{self.server_port}"

    @property
    def review_url(self) -> str:
        # The fragment isn't transmitted in HTTP requests, logs, or Referrer headers.
        return f"{self.origin}/#session={self.token}"


class ReviewHandler(BaseHTTPRequestHandler):
    server: ReviewServer

    def log_message(self, format: str, *args: Any) -> None:
        # Keep reviewer names, tokens, and question IDs out of access logs.
        pass

    def send(self, status: int, payload: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; "
            "style-src 'self'; connect-src 'self'; img-src 'self' data:; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        )
        self.end_headers()
        self.wfile.write(payload)

    def send_json(self, status: int, payload: Any) -> None:
        self.send(
            status,
            json.dumps(payload, ensure_ascii=False, allow_nan=False).encode(),
            "application/json; charset=utf-8",
        )

    def authorized(self, *, private: bool) -> bool:
        if self.headers.get("Host") != urlsplit(self.server.origin).netloc:
            self.send_json(403, {"error": "허용되지 않은 호스트입니다."})
            return False
        origin = self.headers.get("Origin")
        if origin and origin != self.server.origin:
            self.send_json(403, {"error": "외부 사이트에서는 접근할 수 없습니다."})
            return False
        if private and not secrets.compare_digest(
            self.headers.get("X-Review-Token", ""), self.server.token
        ):
            self.send_json(403, {"error": "터미널에 표시된 검토 주소로 다시 접속해 주세요."})
            return False
        return True

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        if not self.authorized(private=url.path.startswith("/api/")):
            return
        static = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/app.js": ("app.js", "text/javascript; charset=utf-8"),
            "/style.css": ("style.css", "text/css; charset=utf-8"),
        }
        if url.path in static:
            filename, mime = static[url.path]
            self.send(200, (ASSETS / filename).read_bytes(), mime)
            return
        query = parse_qs(url.query)
        reviewer = query.get("reviewer", [""])[0]
        if len(reviewer) > 80:
            self.send_json(400, {"error": "검토자 이름은 80자 이내로 입력해 주세요."})
            return
        try:
            if url.path == "/api/queue":
                mode = query.get("mode", ["pending"])[0]
                seed = int(query.get("seed", ["42"])[0])
                size = int(query.get("size", ["10"])[0])
                if not 1 <= size <= 184:
                    raise ValueError("표본 수는 1~184로 입력해 주세요.")
                self.send_json(
                    200, self.server.workflow.queue(reviewer, mode, seed=seed, sample_size=size)
                )
            elif url.path == "/api/question":
                ident = query.get("id", [""])[0]
                if ident not in self.server.workflow.questions:
                    self.send_json(404, {"error": "문항을 찾을 수 없습니다."})
                else:
                    self.send_json(200, self.server.workflow.detail(ident, reviewer))
            elif url.path == "/api/summary":
                self.send_json(200, self.server.workflow.public_summary(reviewer))
            else:
                self.send_json(404, {"error": "없는 경로입니다."})
        except ValueError as exc:
            self.send_json(400, {"error": str(exc)})

    def do_POST(self) -> None:
        if not self.authorized(private=True):
            return
        if self.path != "/api/review":
            self.send_json(404, {"error": "없는 경로입니다."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 32000 or self.headers.get("Content-Type") != "application/json":
                raise ValueError("검토 내용을 JSON 형식으로 보내 주세요 (최대 32KB).")
            request = SaveRequest.model_validate_json(self.rfile.read(length))
            self.send_json(200, self.server.workflow.save(request))
        except ConflictError as exc:
            self.send_json(409, {"error": str(exc)})
        except ValueError:
            self.send_json(400, {"error": "이름, 메모 길이, 결정 값이 올바른지 확인해 주세요."})
        except (OSError, sqlite3.Error):
            self.send_json(
                500,
                {
                    "error": "저장하지 못했습니다. 디스크 공간과 폴더 권한을 확인하고 다시 저장해 주세요."
                },
            )


def serve(root: Path, *, port: int = 8765, open_browser: bool = True) -> None:
    workflow = ReviewWorkflow.from_repository(root)
    with ReviewServer(workflow, port) as server:
        print(f"Gold 검토 · {len(workflow.questions)}문항 · 로컬 전용", flush=True)
        print(f"브라우저에서 여세요: {server.review_url}", flush=True)
        print("저장 위치: .komembench/gold-review/reviews.sqlite3 · 종료: Ctrl+C", flush=True)
        if open_browser:
            threading.Timer(0.3, webbrowser.open, args=(server.review_url,)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\n검토 기록을 보관했습니다. 같은 명령으로 이어서 검토할 수 있습니다.")
