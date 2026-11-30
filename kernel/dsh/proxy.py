"""Phase 2: Ephemeral Credential Proxy (`dsh/proxy.py`).

Routes outbound worker LLM calls through a local authenticating proxy on the
Compute Node so the `bwrap` worker never holds raw master API keys (`OPENAI_API_KEY`,
`DEEPSEEK_API_KEY`, `ANTHROPIC_API_KEY`), nor mounts `~/.codex`.

Instead, the worker receives:
- `DUNGEON_ROOM_TOKEN`: single-room, time-bounded HMAC/ephemeral bearer token
- `OPENAI_BASE_URL` / `ANTHROPIC_BASE_URL`: pointing to the node's local proxy
"""

from __future__ import annotations

import hashlib
import hmac
import http.server
import json
import secrets
import socketserver
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class RoomLease:
    room_id: str
    token: str
    expires_at: float
    upstream_base_url: str
    upstream_api_key: str
    max_requests: int = 64


class _ThreadedHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class EphemeralCredentialProxy:
    """Local HTTP proxy on the Compute Node that exchanges room tokens for real upstream headers."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 0,
        upstream_handler: Callable[[str, bytes, dict[str, str]], tuple[int, bytes]] | None = None,
    ) -> None:
        self.host = host
        self._requested_port = port
        self._secret = secrets.token_bytes(32)
        self._leases: dict[str, RoomLease] = {}
        self._request_counts: dict[str, int] = {}
        self._lock = threading.Lock()
        self._upstream_handler = upstream_handler
        self._server: _ThreadedHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        if self._server is None:
            raise RuntimeError("Proxy server is not running")
        addr, port = self._server.server_address[:2]
        return f"http://{addr}:{port}"

    def mint_room_lease(
        self,
        room_id: str,
        upstream_base_url: str,
        upstream_api_key: str,
        ttl_sec: int = 300,
        max_requests: int = 64,
    ) -> RoomLease:
        """Issue a single-room ephemeral token valid only for `ttl_sec`."""
        nonce = secrets.token_hex(16)
        sig = hmac.new(
            self._secret, f"{room_id}:{nonce}".encode("utf-8"), hashlib.sha256
        ).hexdigest()
        token = f"dsh_room_{room_id}_{nonce}_{sig[:24]}"
        lease = RoomLease(
            room_id=room_id,
            token=token,
            expires_at=time.time() + ttl_sec,
            upstream_base_url=upstream_base_url.rstrip("/"),
            upstream_api_key=upstream_api_key,
            max_requests=max_requests,
        )
        with self._lock:
            self._leases[token] = lease
            self._request_counts[token] = 0
        return lease

    def revoke_room_lease(self, token: str) -> None:
        """Immediately revoke the room's token on encounter teardown."""
        with self._lock:
            self._leases.pop(token, None)
            self._request_counts.pop(token, None)

    def start(self) -> str:
        proxy = self

        class _ProxyHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                pass  # Silence stdout noise during tests

            def do_POST(self) -> None:
                auth = self.headers.get("Authorization", "")
                if not auth.startswith("Bearer "):
                    self._send_json(401, {"error": "Missing Bearer token"})
                    return
                token = auth[len("Bearer ") :].strip()

                with proxy._lock:
                    lease = proxy._leases.get(token)
                    if lease is None:
                        self._send_json(403, {"error": "Invalid or revoked room token"})
                        return
                    if time.time() > lease.expires_at:
                        proxy._leases.pop(token, None)
                        self._send_json(403, {"error": "Expired room token"})
                        return
                    count = proxy._request_counts.get(token, 0)
                    if count >= lease.max_requests:
                        self._send_json(429, {"error": "Room request budget exhausted"})
                        return
                    proxy._request_counts[token] = count + 1

                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length) if length > 0 else b""

                if proxy._upstream_handler is not None:
                    status, resp_bytes = proxy._upstream_handler(
                        self.path,
                        body,
                        {
                            "Authorization": f"Bearer {lease.upstream_api_key}",
                            "X-Dungeon-Room": lease.room_id,
                        },
                    )
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(resp_bytes)))
                    self.end_headers()
                    self.wfile.write(resp_bytes)
                    return

                target_url = f"{lease.upstream_base_url}{self.path}"
                req = urllib.request.Request(
                    target_url,
                    data=body,
                    method="POST",
                    headers={
                        "Authorization": f"Bearer {lease.upstream_api_key}",
                        "Content-Type": self.headers.get(
                            "Content-Type", "application/json"
                        ),
                    },
                )
                try:
                    with urllib.request.urlopen(req, timeout=30) as resp:
                        resp_body = resp.read()
                        self.send_response(resp.status)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(resp_body)))
                        self.end_headers()
                        self.wfile.write(resp_body)
                except urllib.error.HTTPError as e:
                    err_body = e.read()
                    self.send_response(e.code)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(err_body)))
                    self.end_headers()
                    self.wfile.write(err_body)

            def _send_json(self, status: int, payload: dict[str, object]) -> None:
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self._server = _ThreadedHTTPServer(
            (self.host, self._requested_port), _ProxyHandler
        )
        self._thread = threading.Thread(
            target=self._server.serve_forever, daemon=True
        )
        self._thread.start()
        return self.base_url

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
