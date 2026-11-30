from __future__ import annotations

import argparse
import json
import mimetypes
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from dashboard.api import DashboardAPI
from dashboard.build import DEFAULT_CACHE, DEFAULT_SOURCE, build_dashboard

STATIC = Path(__file__).resolve().parent / "static"
BUILD_LOCK = threading.Lock()


class DashboardServer(ThreadingHTTPServer):
    def __init__(self, address, handler, api: DashboardAPI) -> None:
        super().__init__(address, handler)
        self.api = api


class Handler(BaseHTTPRequestHandler):
    server: DashboardServer

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            self._api(parsed.path, parse_qs(parsed.query))
        else:
            self._static(parsed.path)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path != "/api/refresh":
            self._json({"error": "Маршрут не найден"}, 404)
            return
        try:
            with BUILD_LOCK:
                changed = build_dashboard(
                    self.server.api.source, self.server.api.cache, force=False
                )
            self._json({"changed": changed, "meta": self.server.api.meta()})
        except Exception as error:
            self._json({"error": str(error)}, 500)

    def _api(self, path: str, query: dict[str, list[str]]) -> None:
        params = {key: values[-1] for key, values in query.items() if values}
        api = self.server.api
        try:
            if path == "/api/meta":
                data = api.meta()
            elif path == "/api/clubs":
                data = api.clubs(params.get("search", ""), int(params.get("limit", 30)))
            elif path == "/api/athletes":
                data = api.athletes(params.get("search", ""), int(params.get("limit", 30)))
            elif path == "/api/overview":
                data = api.overview(params)
            elif path == "/api/club":
                data = api.club(self._required(params, "id"), params)
            elif path == "/api/compare":
                data = api.compare(
                    self._required(params, "a"), self._required(params, "b"), params
                )
            elif path == "/api/athlete":
                data = api.athlete(self._required(params, "id"), params)
            elif path == "/api/splits":
                data = api.splits(int(self._required(params, "result_id")))
            else:
                self._json({"error": "Маршрут не найден"}, 404)
                return
            self._json(data)
        except KeyError as error:
            self._json({"error": error.args[0]}, 404)
        except (ValueError, TypeError) as error:
            self._json({"error": str(error)}, 400)
        except Exception as error:
            self._json({"error": str(error)}, 500)

    def _static(self, request_path: str) -> None:
        relative = "index.html" if request_path in {"", "/"} else unquote(request_path).lstrip("/")
        target = (STATIC / relative).resolve()
        try:
            target.relative_to(STATIC.resolve())
        except ValueError:
            self.send_error(403)
            return
        if not target.is_file():
            self.send_error(404)
            return
        content = target.read_bytes()
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if target.suffix == ".js":
            content_type = "text/javascript"
        self.send_response(200)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-cache" if target.suffix == ".html" else "public, max-age=3600")
        self.end_headers()
        self.wfile.write(content)

    def _json(self, data: object, status: int = 200) -> None:
        content = json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, format: str, *args) -> None:
        if args and isinstance(args[0], str) and args[0].startswith("GET /api/"):
            return
        super().log_message(format, *args)

    @staticmethod
    def _required(params: dict, key: str) -> str:
        value = params.get(key)
        if not value:
            raise ValueError(f"Не указан параметр {key}")
        return value


def main() -> None:
    parser = argparse.ArgumentParser(description="Локальный сайт аналитики беговых клубов")
    parser.add_argument("--db", type=Path, default=DEFAULT_SOURCE, help="Исходная SQLite-база")
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE, help="Аналитическая витрина")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="Открыть сайт в браузере")
    args = parser.parse_args()
    with BUILD_LOCK:
        build_dashboard(args.db, args.cache)
    server = DashboardServer((args.host, args.port), Handler, DashboardAPI(args.db, args.cache))
    url = f"http://{args.host}:{args.port}"
    print(f"Дашборд запущен: {url}", flush=True)
    if args.open:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nДашборд остановлен")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
