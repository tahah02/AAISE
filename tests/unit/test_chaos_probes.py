import http.server
import threading

import httpx
import pytest

from src.application.agents.chaos_probes import run_chaos_probes


def _start_server(handler_cls):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{port}"


@pytest.mark.asyncio
async def test_chaos_probes_pass_against_resilient_server():
    class ResilientHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/api/items":
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"[]")
            else:
                self.send_response(404)
                self.end_headers()

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            _ = self.rfile.read(length) if length else b""
            self.send_response(400)
            self.end_headers()

        def log_message(self, format, *args):
            pass

    server, base_url = _start_server(ResilientHandler)
    try:
        cases = [
            {"test_key": "IT-01", "http_method": "POST", "endpoint": "/api/items"},
            {"test_key": "IT-02", "http_method": "GET", "endpoint": "/api/items"},
        ]
        async with httpx.AsyncClient(timeout=5.0) as client:
            results = await run_chaos_probes(base_url, cases, client)
        assert [r["test_key"] for r in results] == ["CHAOS-01", "CHAOS-02", "CHAOS-03"]
        assert all(r["status"] == "PASSED" for r in results)
    finally:
        server.shutdown()


@pytest.mark.asyncio
async def test_chaos_probes_detect_500_crash_on_malformed_json():
    class CrashingHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            _ = self.rfile.read(length) if length else b""
            self.send_response(500)
            self.end_headers()

        def log_message(self, format, *args):
            pass

    server, base_url = _start_server(CrashingHandler)
    try:
        cases = [
            {"test_key": "IT-01", "http_method": "POST", "endpoint": "/api/items"},
            {"test_key": "IT-02", "http_method": "GET", "endpoint": "/api/items"},
        ]
        async with httpx.AsyncClient(timeout=5.0) as client:
            results = await run_chaos_probes(base_url, cases, client)
        chaos1 = next(r for r in results if r["test_key"] == "CHAOS-01")
        assert chaos1["status"] == "FAILED"
        assert chaos1["actual_status"] == 500
    finally:
        server.shutdown()
