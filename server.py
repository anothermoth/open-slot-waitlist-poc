#!/usr/bin/env python3
"""Offline demo server: Python stdlib HTTP + SQLite + a small JavaScript dashboard."""
from __future__ import annotations

import argparse
import json
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from waitlist.db import connect, seed_demo
from waitlist.engine import WaitlistError, WaitlistService
from waitlist.ehr import EHRError

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
DB_PATH = ROOT / "demo.sqlite"


def build_service(reset: bool) -> WaitlistService:
    if reset and DB_PATH.exists():
        DB_PATH.unlink()
    conn = connect(DB_PATH)
    seed_demo(conn)
    return WaitlistService(conn)


class Handler(SimpleHTTPRequestHandler):
    service: WaitlistService

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(STATIC), **kwargs)

    def log_message(self, fmt: str, *args) -> None:
        print(f"[demo] {self.address_string()} {fmt % args}")

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/state":
            return self._json(HTTPStatus.OK, self.service.snapshot())
        if path == "/":
            self.path = "/index.html"
        return super().do_GET()

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            if path.startswith("/api/cancel/"):
                appt_id = path.rsplit("/", 1)[-1]
                offers = self.service.cancel_and_offer(appt_id)
                return self._json(HTTPStatus.OK, {"offers": offers, "state": self.service.snapshot()})
            if path.startswith("/api/confirm/"):
                booked = self.service.confirm(path.rsplit("/", 1)[-1])
                return self._json(HTTPStatus.OK, {"appointment": booked, "state": self.service.snapshot()})
            if path.startswith("/api/decline/"):
                offers = self.service.decline(path.rsplit("/", 1)[-1])
                return self._json(HTTPStatus.OK, {"offers": offers, "state": self.service.snapshot()})
            if path == "/api/expire":
                offers = self.service.expire_due()
                return self._json(HTTPStatus.OK, {"offers": offers, "state": self.service.snapshot()})
            if path == "/api/reset":
                Handler.service = build_service(reset=True)
                self.service = Handler.service
                return self._json(HTTPStatus.OK, {"state": self.service.snapshot()})
        except (WaitlistError, EHRError) as exc:
            return self._json(HTTPStatus.CONFLICT, {"error": str(exc)})
        self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})

    def _json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, indent=2).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the offline waitlist demo")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--reset", action="store_true", help="reseed the demo database")
    args = parser.parse_args()
    Handler.service = build_service(reset=args.reset)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Waitlist demo at http://127.0.0.1:{args.port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("
Stopped")


if __name__ == "__main__":
    main()
