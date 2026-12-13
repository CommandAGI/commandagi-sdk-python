"""Unit tests for LocalComputer against an ephemeral localhost ThreadingHTTPServer.

Run: python3 -m unittest discover -s tests
"""
from __future__ import annotations

import base64
import http.server
import json
import os
import struct
import threading
import unittest
import zlib
from unittest import mock

import commandagi
from commandagi import ENV_LOCAL_PORT, LocalComputer, LocalComputerError


def _make_png(width: int = 2, height: int = 2, rgb: tuple[int, int, int] = (20, 140, 220)) -> bytes:
    """Build a minimal valid RGB PNG using stdlib only."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    raw_rows = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw_rows))
        + chunk(b"IEND", b"")
    )


class _StubRuntimeServer:
    """In-process HTTP server speaking the desktop-vm-runtime local contract."""

    def __init__(self, *, png_bytes: bytes | None = None, json_screenshot: bool = False) -> None:
        self.png_bytes = png_bytes if png_bytes is not None else _make_png()
        self.json_screenshot = json_screenshot
        self.requests: list[dict] = []
        self.actions: list[dict] = []
        self.fail_next: tuple[int, dict] | None = None

        parent = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _record(self, body=None):
                parent.requests.append({
                    "method": self.command,
                    "path": self.path,
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "body": body,
                })

            def _send_json(self, status: int, payload: dict) -> None:
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _maybe_fail(self) -> bool:
                if parent.fail_next is not None:
                    status, payload = parent.fail_next
                    parent.fail_next = None
                    self._send_json(status, payload)
                    return True
                return False

            def do_GET(self):
                self._record()
                if self._maybe_fail():
                    return
                if self.path == "/health":
                    self._send_json(200, {"ok": True, "display": ":99", "width": 1280, "height": 800})
                elif self.path == "/screenshot":
                    if parent.json_screenshot:
                        b64 = base64.b64encode(parent.png_bytes).decode("ascii")
                        self._send_json(200, {"image": f"data:image/png;base64,{b64}"})
                    else:
                        self.send_response(200)
                        self.send_header("content-type", "image/png")
                        self.send_header("content-length", str(len(parent.png_bytes)))
                        self.end_headers()
                        self.wfile.write(parent.png_bytes)
                elif self.path == "/elements":
                    self._send_json(200, {
                        "elements": [
                            {"id": "el_1", "role": "button", "name": "Submit", "bounds": [10, 20, 80, 32]},
                        ],
                        "count": 1,
                    })
                else:
                    self._send_json(404, {"error": f"not found: {self.path}"})

            def do_POST(self):
                length = int(self.headers.get("content-length", "0"))
                raw = self.rfile.read(length) if length else b""
                body = json.loads(raw.decode("utf-8")) if raw else {}
                self._record(body=body)
                if self._maybe_fail():
                    return
                if self.path == "/act":
                    parent.actions.append(body)
                    self._send_json(200, {"ok": True, "executed": body.get("type")})
                else:
                    self._send_json(404, {"error": f"not found: {self.path}"})

            def log_message(self, *_args):
                pass

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


class LocalComputerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.runtime = _StubRuntimeServer()

    def tearDown(self) -> None:
        self.runtime.close()

    def test_zero_api_key_required_and_env_port_resolution(self) -> None:
        with mock.patch.dict(os.environ, {ENV_LOCAL_PORT: str(self.runtime.port)}, clear=True):
            with LocalComputer() as pc:
                self.assertEqual(pc.base_url, f"http://127.0.0.1:{self.runtime.port}")
                health = pc.health()
                self.assertEqual(health, {"ok": True, "display": ":99", "width": 1280, "height": 800})

        self.assertEqual(len(self.runtime.requests), 1)
        headers = self.runtime.requests[0]["headers"]
        self.assertNotIn("authorization", headers)
        self.assertEqual(headers["user-agent"], f"commandagi-python/{commandagi.__version__}")

    def test_constructor_resolution_precedence_and_validation(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(LocalComputer().base_url, "http://127.0.0.1:8080")
            self.assertEqual(LocalComputer(port=9123).base_url, "http://127.0.0.1:9123")
            self.assertEqual(LocalComputer("http://localhost:7777/").base_url, "http://localhost:7777")

        with mock.patch.dict(os.environ, {"COMMANDAGI_LOCAL_URL": "http://127.0.0.1:9999/"}, clear=True):
            self.assertEqual(LocalComputer().base_url, "http://127.0.0.1:9999")

        with mock.patch.dict(os.environ, {ENV_LOCAL_PORT: "not-a-port"}, clear=True):
            with self.assertRaises(ValueError):
                LocalComputer()

    def test_health_ready_screenshot_and_elements(self) -> None:
        with LocalComputer(port=self.runtime.port) as pc:
            self.assertTrue(pc.health()["ok"])
            self.assertTrue(pc.ready()["ok"])

            png = pc.screenshot()
            self.assertIsInstance(png, bytes)
            self.assertEqual(png, self.runtime.png_bytes)
            self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))

            els = pc.elements()
            self.assertEqual(els["count"], 1)
            self.assertEqual(els["elements"][0]["name"], "Submit")

    def test_json_wrapped_screenshot_is_decoded(self) -> None:
        json_runtime = _StubRuntimeServer(json_screenshot=True)
        try:
            with LocalComputer(url=json_runtime.url) as pc:
                self.assertEqual(pc.screenshot(), json_runtime.png_bytes)
        finally:
            json_runtime.close()

    def test_observe_array_decodes_rgb_when_vision_deps_present(self) -> None:
        try:
            import numpy  # noqa: F401
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("pillow and numpy are not installed")

        with LocalComputer(port=self.runtime.port) as pc:
            arr = pc.observe_array()
            self.assertEqual(arr.shape, (2, 2, 3))
            self.assertEqual(str(arr.dtype), "uint8")
            self.assertEqual(tuple(int(c) for c in arr[0, 0]), (20, 140, 220))

    def test_pointer_keyboard_and_act_methods(self) -> None:
        with LocalComputer(port=self.runtime.port) as pc:
            self.assertEqual(pc.click(100, 200)["executed"], "click")
            self.assertEqual(pc.double_click(110, 210)["executed"], "double_click")
            self.assertEqual(pc.right_click(120, 220)["executed"], "right_click")
            self.assertEqual(pc.move(300, 400)["executed"], "move")
            self.assertEqual(pc.drag(10, 20, 300, 400)["executed"], "drag")
            self.assertEqual(pc.scroll(0, -5)["executed"], "scroll")
            self.assertEqual(pc.scroll(2, 4, x=50, y=60)["executed"], "scroll")
            self.assertEqual(pc.type("hello world")["executed"], "type")
            self.assertEqual(pc.key("Return")["executed"], "key")
            self.assertEqual(pc.wait(250)["executed"], "wait")
            self.assertEqual(pc.act({"type": "click", "x": 7, "y": 8})["executed"], "click")
            self.assertEqual(pc.act("key", {"key": "ctrl+c"})["executed"], "key")

        self.assertEqual(self.runtime.actions, [
            {"type": "click", "x": 100, "y": 200},
            {"type": "double_click", "x": 110, "y": 210},
            {"type": "right_click", "x": 120, "y": 220},
            {"type": "move", "x": 300, "y": 400},
            {"type": "drag", "x": 10, "y": 20, "toX": 300, "toY": 400},
            {"type": "scroll", "dx": 0, "dy": -5},
            {"type": "scroll", "dx": 2, "dy": 4, "x": 50, "y": 60},
            {"type": "type", "text": "hello world"},
            {"type": "key", "key": "Return"},
            {"type": "wait", "ms": 250},
            {"type": "click", "x": 7, "y": 8},
            {"type": "key", "key": "ctrl+c"},
        ])

    def test_context_manager_closes_owned_session_only(self) -> None:
        with LocalComputer(port=self.runtime.port) as pc:
            owned_http = pc._http
            owned_http.close = mock.Mock(wraps=owned_http.close)
            pc.health()
        owned_http.close.assert_called_once()
        self.assertTrue(pc._closed)

        import requests

        external_http = requests.Session()
        try:
            external_http.close = mock.Mock(wraps=external_http.close)
            with LocalComputer(port=self.runtime.port, http=external_http) as pc:
                pc.health()
            external_http.close.assert_not_called()
        finally:
            external_http.close()

    def test_http_errors_raise_local_computer_error(self) -> None:
        self.runtime.fail_next = (400, {"error": "unknown action: bogus"})
        with LocalComputer(port=self.runtime.port) as pc:
            with self.assertRaises(LocalComputerError) as caught:
                pc.act({"type": "bogus"})
        self.assertEqual(caught.exception.action, "bogus")
        self.assertEqual(caught.exception.status, 400)
        self.assertEqual(caught.exception.detail, {"error": "unknown action: bogus"})
        self.assertIn("unknown action: bogus", str(caught.exception))

    def test_act_rejects_invalid_arguments(self) -> None:
        with LocalComputer(port=self.runtime.port) as pc:
            with self.assertRaises(TypeError):
                pc.act({"type": "click", "x": 1, "y": 2}, {"x": 3})
            with self.assertRaises(TypeError):
                pc.act(123)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
