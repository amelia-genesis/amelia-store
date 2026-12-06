# SPDX-License-Identifier: BSD-3-Clause
"""JSON-RPC 2.0 daemon (amelia-stored) for ChromeOS-MD3-native Amelia Store UI."""

import dataclasses
import json
import os
import signal
import socket
import sys
import threading
from typing import Any

from .backend import StoreBackend
from .models import AppEntry, xdg_cache_home


def store_socket_path() -> str:
    return os.path.join(xdg_cache_home(), "amelia-shell", "store.sock")


def _app_to_dict(app: AppEntry) -> dict[str, Any]:
    return dataclasses.asdict(app)


class StoreRpcHandler:
    """Handles newline-delimited JSON-RPC 2.0 requests."""

    def __init__(self, backend: StoreBackend | None = None) -> None:
        self.backend = backend or StoreBackend()

    def handle_request(
        self, req: dict[str, Any], notify: Any = None
    ) -> dict[str, Any]:
        req_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}

        try:
            if method == "providers.list":
                res = {"providers": self.backend.active_providers()}
            elif method == "catalog.list":
                force = bool(params.get("force_refresh", False))
                apps = self.backend.load_catalog(force_refresh=force)
                res = {
                    "providers": self.backend.active_providers(),
                    "apps": [_app_to_dict(a) for a in apps],
                }
            elif method == "media.fetch":
                path = self.backend.fetch_cached_media_sync(params.get("url", ""))
                res = {"path": path or ""}
            elif method == "app.install":
                app_id = params.get("app_id", "")
                app = self.backend.get_app(app_id)
                if not app:
                    return self._error(req_id, -32602, f"Unknown app_id: {app_id}")
                done_ev = threading.Event()
                outcome: dict[str, Any] = {}

                def on_prog(frac: float, text: str) -> None:
                    if notify:
                        notify("install.progress", {"app_id": app_id, "progress": frac, "text": text})

                def on_done(ok: bool, msg: str) -> None:
                    outcome["ok"] = ok
                    outcome["message"] = msg
                    done_ev.set()

                self.backend.install_app(app, on_prog, on_done)
                done_ev.wait(timeout=300)
                res = {
                    "ok": bool(outcome.get("ok", False)),
                    "message": outcome.get("message", "Timed out"),
                }
            elif method == "app.uninstall":
                app_id = params.get("app_id", "")
                app = self.backend.get_app(app_id)
                if not app:
                    return self._error(req_id, -32602, f"Unknown app_id: {app_id}")
                done_ev = threading.Event()
                outcome = {}

                def on_done(ok: bool, msg: str) -> None:
                    outcome["ok"] = ok
                    outcome["message"] = msg
                    done_ev.set()

                self.backend.uninstall_app(app, on_done)
                done_ev.wait(timeout=120)
                res = {
                    "ok": bool(outcome.get("ok", False)),
                    "message": outcome.get("message", "Timed out"),
                }
            elif method == "app.launch":
                app_id = params.get("app_id", "")
                app = self.backend.get_app(app_id)
                if not app:
                    return self._error(req_id, -32602, f"Unknown app_id: {app_id}")
                res = {"ok": self.backend.launch_app(app)}
            else:
                return self._error(req_id, -32601, f"Method not found: {method}")

            return {"jsonrpc": "2.0", "id": req_id, "result": res}
        except Exception as exc:
            return self._error(req_id, -32000, str(exc))

    @staticmethod
    def _error(req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": code, "message": message},
        }


def _serve_stream(
    rfile, wfile, handler: StoreRpcHandler
) -> None:
    write_lock = threading.Lock()

    def send_json(obj: dict[str, Any]) -> None:
        line = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
        with write_lock:
            wfile.write(line)
            wfile.flush()

    def notify(method: str, params: dict[str, Any]) -> None:
        send_json({"jsonrpc": "2.0", "method": method, "params": params})

    threads: list[threading.Thread] = []
    for raw in rfile:
        text = raw.decode("utf-8", errors="replace").strip()
        if not text:
            continue
        try:
            req = json.loads(text)
        except json.JSONDecodeError:
            send_json(StoreRpcHandler._error(None, -32700, "Parse error"))
            continue

        def _dispatch(r: dict[str, Any] = req) -> None:
            resp = handler.handle_request(r, notify=notify)
            send_json(resp)

        t = threading.Thread(target=_dispatch, daemon=True)
        t.start()
        threads.append(t)

    for t in threads:
        t.join()


def serve_unix_socket(sock_path: str | None = None) -> int:
    path = sock_path or store_socket_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        os.unlink(path)

    handler = StoreRpcHandler()
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    srv.listen(16)

    stop = threading.Event()

    def _on_sig(_signum, _frame) -> None:
        stop.set()
        try:
            srv.close()
        except OSError:
            pass

    signal.signal(signal.SIGINT, _on_sig)
    signal.signal(signal.SIGTERM, _on_sig)

    while not stop.is_set():
        try:
            conn, _ = srv.accept()
        except OSError:
            break

        def _client(c: socket.socket = conn) -> None:
            with c:
                rfile = c.makefile("rb")
                wfile = c.makefile("wb")
                _serve_stream(rfile, wfile, handler)

        threading.Thread(target=_client, daemon=True).start()

    if os.path.exists(path):
        os.unlink(path)
    return 0


def main() -> int:
    if "--stdio" in sys.argv:
        _serve_stream(sys.stdin.buffer, sys.stdout.buffer, StoreRpcHandler())
        return 0
    return serve_unix_socket()


if __name__ == "__main__":
    sys.exit(main())
