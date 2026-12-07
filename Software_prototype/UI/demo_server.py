#!/usr/bin/env python3
"""Локальний демо-сервер: веб-сторінка + запуск qa_audit.py.

Сторінка відправляє CSV на /api/analyze. Сервер зберігає його у тимчасовий файл,
запускає командою `python qa_audit.py <файл> --output-dir <каталог> --as-of <дата>`
і повертає вміст results.csv, summary.txt, quality_distribution.svg та вивід консолі.
Результати останнього запуску також зберігаються у папку output поруч із demo_server.py
(кожен новий запуск перезаписує її вміст).
Усі обчислення виконує qa_audit.py. Потрібен лише Python 3 зі стандартною бібліотекою.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROTOTYPE = HERE / "qa_audit.py"
HOST, PORT = "127.0.0.1", 8765
MAX_BODY = 5 * 1024 * 1024
SAVE_DIR = HERE / "output"  # сюди копіюються результати останнього запуску


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, payload: dict) -> None:
        self._send(code, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self) -> None:
        if self.path in ("/", "/index.html"):
            self._send(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/api/sample":
            sample = HERE / "sample_test_cases.csv"
            self._json(200, {"name": sample.name, "csv": sample.read_text(encoding="utf-8")})
        else:
            self._send(404, b"Not found", "text/plain; charset=utf-8")

    def do_POST(self) -> None:
        if self.path != "/api/analyze":
            self._send(404, b"Not found", "text/plain; charset=utf-8")
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY:
            self._json(413, {"ok": False, "error": "Файл порожній або більший за 5 МБ"})
            return
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            csv_text = str(data["csv"])
            as_of = str(data.get("as_of") or "")
        except (ValueError, KeyError):
            self._json(400, {"ok": False, "error": "Некоректний запит"})
            return
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            src = tmp_dir / "input.csv"
            src.write_bytes(csv_text.encode("utf-8"))
            out = tmp_dir / "output"
            cmd = [sys.executable, str(PROTOTYPE), str(src), "--output-dir", str(out)]
            if as_of:
                cmd += ["--as-of", as_of]
            started = time.perf_counter()
            env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, env=env)
            elapsed = round((time.perf_counter() - started) * 1000)
            shown = "python qa_audit.py input.csv --output-dir output" + (f" --as-of {as_of}" if as_of else "")
            payload = {"ok": proc.returncode == 0, "command": shown, "returncode": proc.returncode,
                       "stdout": proc.stdout.replace(str(out.resolve()), str(SAVE_DIR)), "stderr": proc.stderr, "ms": elapsed}
            if proc.returncode == 0:
                SAVE_DIR.mkdir(exist_ok=True)
                for name in ("results.csv", "summary.txt", "quality_distribution.svg"):
                    shutil.copyfile(out / name, SAVE_DIR / name)
                payload["results_csv"] = (out / "results.csv").read_text(encoding="utf-8-sig")
                payload["summary_txt"] = (out / "summary.txt").read_text(encoding="utf-8")
                payload["chart_svg"] = (out / "quality_distribution.svg").read_text(encoding="utf-8")
            else:
                payload["error"] = proc.stderr.strip() or "Невідома помилка"
            self._json(200, payload)

    def log_message(self, fmt, *args) -> None:  # тихий режим
        pass


def main() -> int:
    if not PROTOTYPE.exists():
        print("Не знайдено qa_audit.py поруч із demo_server.py")
        return 1
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    url = f"http://{HOST}:{PORT}/"
    print(f"Демо працює: {url}   (зупинити: Ctrl+C)")
    threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nЗупинено")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
