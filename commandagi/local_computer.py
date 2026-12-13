"""Zero-API-key client for a standalone local ``desktop-vm-runtime`` container.

Drives a locally running desktop runtime over plain HTTP (``GET /health``, ``GET /screenshot``,
``GET /elements``, ``POST /act``) with no ``COMMANDAGI_API_KEY``, no cloud control plane, and no
WebSocket dependency::

    from commandagi import LocalComputer

    with LocalComputer() as computer:       # reads COMMANDAGI_LOCAL_PORT (default 8080)
        print(computer.health())
        png = computer.screenshot()
        computer.click(120, 240)
        computer.type("hello world")
        computer.key("Return")
"""
from __future__ import annotations

import base64
import json
import os
import time
from typing import Any, Dict, Optional, Union

import requests

from . import __version__

ENV_LOCAL_PORT = "COMMANDAGI_LOCAL_PORT"
ENV_LOCAL_URL = "COMMANDAGI_LOCAL_URL"
DEFAULT_LOCAL_HOST = "127.0.0.1"
DEFAULT_LOCAL_PORT = 8080

USER_AGENT = f"commandagi-python/{__version__}"

_UNSET: Any = object()

__all__ = [
    "LocalComputer",
    "LocalComputerError",
    "ENV_LOCAL_PORT",
    "ENV_LOCAL_URL",
    "DEFAULT_LOCAL_HOST",
    "DEFAULT_LOCAL_PORT",
]


class LocalComputerError(RuntimeError):
    """A request to the local desktop runtime failed."""

    def __init__(self, action: str, message: str, *, status: int = 0, detail: Any = None) -> None:
        super().__init__(message)
        self.action = action
        self.status = status
        self.detail = detail


def _prune(d: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in d.items() if v is not None}


def _resolve_base_url(
    url: Optional[str],
    host: str,
    port: Optional[int],
) -> str:
    if url:
        return url.rstrip("/")
    if port is not None:
        return f"http://{host}:{int(port)}"
    env_url = os.environ.get(ENV_LOCAL_URL)
    if env_url:
        return env_url.rstrip("/")
    env_port = os.environ.get(ENV_LOCAL_PORT)
    if env_port:
        try:
            parsed = int(env_port)
        except ValueError as e:
            raise ValueError(f"{ENV_LOCAL_PORT} must be an integer, got {env_port!r}") from e
        return f"http://{host}:{parsed}"
    return f"http://{host}:{DEFAULT_LOCAL_PORT}"


class LocalComputer:
    """Lightweight HTTP client for a standalone local ``desktop-vm-runtime`` container.

    Speaks ``GET /health``, ``GET /screenshot``, ``GET /elements``, and ``POST /act`` directly to
    a local runtime without requiring ``COMMANDAGI_API_KEY``.
    """

    def __init__(
        self,
        url: Optional[str] = None,
        *,
        host: str = DEFAULT_LOCAL_HOST,
        port: Optional[int] = None,
        timeout: Optional[float] = 30.0,
        http: Optional[requests.Session] = None,
    ) -> None:
        self.base_url = _resolve_base_url(url, host, port)
        self.timeout = timeout
        self._owns_http = http is None
        self._http = http or requests.Session()
        self._closed = False

    # ── HTTP transport ───────────────────────────────────────────────────────────────────────────
    def _headers(self, *, json_body: bool = False) -> Dict[str, str]:
        headers = {"user-agent": USER_AGENT}
        if json_body:
            headers["content-type"] = "application/json"
        return headers

    def _request(
        self,
        method: str,
        path: str,
        *,
        op: str,
        body: Optional[Dict[str, Any]] = None,
        timeout: Any = _UNSET,
    ) -> requests.Response:
        wait = self.timeout if timeout is _UNSET else timeout
        url = f"{self.base_url}{path}"
        kwargs: Dict[str, Any] = {
            "headers": self._headers(json_body=body is not None),
            "timeout": wait,
        }
        if body is not None:
            kwargs["data"] = json.dumps(body)
        try:
            response = self._http.request(method, url, **kwargs)
        except requests.exceptions.Timeout as e:
            label = f"{wait:g} s" if isinstance(wait, (int, float)) else str(wait)
            raise LocalComputerError(op, f"{op}: no answer within {label}", status=0) from e
        except requests.exceptions.RequestException as e:
            raise LocalComputerError(op, f"{op}: request failed: {e}", status=0) from e

        if response.status_code >= 400:
            detail: Any = None
            msg = response.text.strip()
            try:
                detail = response.json()
                if isinstance(detail, dict):
                    msg = str(detail.get("error") or detail.get("message") or msg)
            except ValueError:
                detail = msg or None
            suffix = f": {msg}" if msg else ""
            raise LocalComputerError(
                op,
                f"{op}: HTTP {response.status_code}{suffix}",
                status=response.status_code,
                detail=detail,
            )
        return response

    def _json_response(self, response: requests.Response, op: str, *, allow_empty: bool = False) -> Dict[str, Any]:
        if allow_empty and (response.status_code == 204 or not response.content):
            return {"ok": True}
        try:
            data = response.json()
        except ValueError as e:
            raise LocalComputerError(
                op,
                f"{op}: non-JSON response (HTTP {response.status_code})",
                status=response.status_code,
            ) from e
        return data

    # ── inspection & observation ─────────────────────────────────────────────────────────────────
    def health(self, *, timeout: Any = _UNSET) -> Dict[str, Any]:
        """Query ``GET /health`` and return the runtime's health payload."""
        r = self._request("GET", "/health", op="health", timeout=timeout)
        return self._json_response(r, "health")

    def ready(self, *, timeout: float = 30.0, poll: float = 0.25) -> Dict[str, Any]:
        """Block until ``GET /health`` responds cleanly."""
        deadline = time.time() + timeout
        last_error: Optional[Exception] = None
        while True:
            try:
                info = self.health(timeout=min(5.0, max(0.1, deadline - time.time())))
                if not isinstance(info, dict) or info.get("ok") is not False:
                    return info
            except LocalComputerError as e:
                last_error = e
            if time.time() >= deadline:
                detail = f" ({last_error})" if last_error else ""
                raise LocalComputerError("ready", f"local computer at {self.base_url} not ready within {timeout:g}s{detail}")
            time.sleep(poll)

    def screenshot(self, *, timeout: Any = _UNSET) -> bytes:
        """Capture the desktop via ``GET /screenshot`` and return raw image bytes (PNG/JPEG)."""
        r = self._request("GET", "/screenshot", op="screenshot", timeout=timeout)
        content_type = (r.headers.get("content-type") or "").lower()
        if "application/json" in content_type:
            payload = self._json_response(r, "screenshot")
            if isinstance(payload, dict):
                for key in ("image", "png", "jpeg", "data", "url"):
                    val = payload.get(key)
                    if isinstance(val, str):
                        if val.startswith("data:") and "," in val:
                            val = val.split(",", 1)[1]
                        return base64.b64decode(val)
            raise LocalComputerError("screenshot", "screenshot: JSON response contained no image data", status=r.status_code, detail=payload)
        return r.content

    def observe_array(self, *, timeout: Any = _UNSET) -> Any:
        """Capture a screenshot and decode it to a numpy HxWx3 uint8 RGB array (``pip install "commandagi[vision]"``)."""
        try:
            import io

            import numpy as np
            from PIL import Image
        except ImportError as e:  # pragma: no cover
            raise LocalComputerError("observe_array", "observe_array needs `pillow` and `numpy` installed") from e
        return np.asarray(Image.open(io.BytesIO(self.screenshot(timeout=timeout))).convert("RGB"))

    def elements(self, *, timeout: Any = _UNSET) -> Dict[str, Any]:
        """Fetch accessibility / DOM elements via ``GET /elements``."""
        r = self._request("GET", "/elements", op="elements", timeout=timeout)
        return self._json_response(r, "elements")

    # ── actions ──────────────────────────────────────────────────────────────────────────────────
    def act(
        self,
        action: Union[Dict[str, Any], str],
        payload: Optional[Dict[str, Any]] = None,
        *,
        timeout: Any = _UNSET,
    ) -> Dict[str, Any]:
        """Send one action to ``POST /act``.

        Accepts either a full action dict (``{"type": "click", "x": 10, "y": 20}``) or the
        two-argument form matching :meth:`Session.act` (``act("click", {"x": 10, "y": 20})``).
        """
        if isinstance(action, str):
            body: Dict[str, Any] = {"type": action, **(payload or {})}
        elif isinstance(action, dict):
            if payload is not None:
                raise TypeError("act() accepts either an action dict or (action_name, payload), not both")
            body = dict(action)
        else:
            raise TypeError(f"action must be a dict or str, got {type(action).__name__}")

        op = str(body.get("type") or "act")
        r = self._request("POST", "/act", op=op, body=body, timeout=timeout)
        return self._json_response(r, op, allow_empty=True)

    def click(self, x: float, y: float, **extra: Any) -> Dict[str, Any]:
        """Left-click at pixel coordinates ``(x, y)``."""
        return self.act(_prune({"type": "click", "x": x, "y": y, **extra}))

    def double_click(self, x: float, y: float, **extra: Any) -> Dict[str, Any]:
        """Double-click at pixel coordinates ``(x, y)``."""
        return self.act(_prune({"type": "double_click", "x": x, "y": y, **extra}))

    def right_click(self, x: float, y: float, **extra: Any) -> Dict[str, Any]:
        """Right-click at pixel coordinates ``(x, y)``."""
        return self.act(_prune({"type": "right_click", "x": x, "y": y, **extra}))

    def move(self, x: float, y: float, **extra: Any) -> Dict[str, Any]:
        """Move the pointer to pixel coordinates ``(x, y)``."""
        return self.act(_prune({"type": "move", "x": x, "y": y, **extra}))

    def drag(self, x: float, y: float, to_x: float, to_y: float, **extra: Any) -> Dict[str, Any]:
        """Drag the pointer from ``(x, y)`` to ``(to_x, to_y)``."""
        return self.act(_prune({"type": "drag", "x": x, "y": y, "toX": to_x, "toY": to_y, **extra}))

    def scroll(
        self,
        dx: int = 0,
        dy: int = 0,
        x: Optional[float] = None,
        y: Optional[float] = None,
        **extra: Any,
    ) -> Dict[str, Any]:
        """Scroll by ``(dx, dy)``, optionally moving to ``(x, y)`` first."""
        return self.act(_prune({"type": "scroll", "dx": dx, "dy": dy, "x": x, "y": y, **extra}))

    def type(self, text: str, **extra: Any) -> Dict[str, Any]:
        """Type literal text into the focused element."""
        return self.act(_prune({"type": "type", "text": text, **extra}))

    def key(self, key: str, **extra: Any) -> Dict[str, Any]:
        """Press a key or chord (e.g. ``"Return"``, ``"ctrl+c"``)."""
        return self.act(_prune({"type": "key", "key": key, **extra}))

    def wait(self, ms: int = 500) -> Dict[str, Any]:
        """Wait for ``ms`` milliseconds on the runtime."""
        return self.act({"type": "wait", "ms": ms})

    # ── lifecycle ────────────────────────────────────────────────────────────────────────────────
    def close(self) -> None:
        """Close the underlying HTTP session if created by this client."""
        if self._closed:
            return
        self._closed = True
        if self._owns_http:
            self._http.close()

    def __enter__(self) -> "LocalComputer":
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()
