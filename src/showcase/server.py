"""Serve the showcase page on localhost.

    .venv/bin/python -m src.showcase                 # http://127.0.0.1:8050
    .venv/bin/python -m src.showcase --port 9000 --open

Binds to 127.0.0.1 only, serves a fixed list of static files plus /api/stats, and
reads local files only. Stats are built once at start; /api/stats?refresh=1 rebuilds
them after a new run or backtest.
"""

from __future__ import annotations

import argparse
import json
import logging
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from src.showcase.stats import ROOT, build_stats

HOST = "127.0.0.1"
DEFAULT_PORT = 8050
STATIC_DIR = Path(__file__).resolve().parent / "static"
# Only these files are served. Nothing else on disk is reachable through the server.
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/static/style.css": ("style.css", "text/css; charset=utf-8"),
    "/static/charts.js": ("charts.js", "text/javascript; charset=utf-8"),
    "/static/app.js": ("app.js", "text/javascript; charset=utf-8"),
}

logger = logging.getLogger(__name__)


class StatsCache:
    """Builds the stats once and on request, never two builds at a time."""

    def __init__(self, root: Path = ROOT, builder=build_stats):
        self.root = root
        self.builder = builder
        self._lock = threading.Lock()
        self._body: bytes | None = None

    def get(self, refresh: bool = False) -> bytes:
        with self._lock:
            if self._body is None or refresh:
                stats = self.builder(self.root)
                self._body = json.dumps(stats, allow_nan=False, separators=(",", ":")).encode("utf-8")
            return self._body


def make_handler(cache: StatsCache, static_dir: Path = STATIC_DIR):
    class Handler(BaseHTTPRequestHandler):
        server_version = "ai-hedgefund-showcase"

        def do_GET(self) -> None:  # noqa: N802 (http.server naming)
            url = urlsplit(self.path)
            if url.path == "/api/stats":
                refresh = parse_qs(url.query).get("refresh", ["0"])[0] == "1"
                try:
                    body = cache.get(refresh)
                except Exception as exc:  # report the failure on the page instead of a dropped connection
                    logger.exception("Stats build failed")
                    message = {"error": f"Stats could not be built: {type(exc).__name__}: {exc}"}
                    self.send(HTTPStatus.INTERNAL_SERVER_ERROR, json.dumps(message).encode(), "application/json")
                    return
                self.send(HTTPStatus.OK, body, "application/json")
                return
            if url.path in STATIC_FILES:
                name, content_type = STATIC_FILES[url.path]
                self.send(HTTPStatus.OK, (static_dir / name).read_bytes(), content_type)
                return
            self.send(HTTPStatus.NOT_FOUND, b"Not found", "text/plain; charset=utf-8")

        def send(self, status: HTTPStatus, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args) -> None:  # noqa: A002 (http.server signature)
            logger.debug("%s %s", self.address_string(), format % args)

    return Handler


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Serve the project showcase page on localhost.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--open", action="store_true", help="open the page in your browser")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    cache = StatsCache()
    logger.info("Building stats from local files...")
    cache.get()
    server = ThreadingHTTPServer((HOST, args.port), make_handler(cache))
    url = f"http://{HOST}:{args.port}/"
    logger.info("Showcase running at %s (Ctrl+C to stop). Model output for research, not investment advice.", url)
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
