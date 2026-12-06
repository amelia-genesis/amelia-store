# SPDX-License-Identifier: BSD-3-Clause
"""Canonical Snapd universal package provider (/run/snapd.socket + snap CLI)."""

import http.client
import json
import os
import shutil
import socket
import subprocess
import time
import urllib.parse
from typing import Callable

from ..models import AppEntry
from .base import PackageProvider

SNAPD_SOCKET = "/run/snapd.socket"

SNAP_SECTION_MAP = {
    "games": ["Game"],
    "art-and-design": ["Graphics"],
    "photo-and-video": ["AudioVideo", "Graphics"],
    "music-and-audio": ["AudioVideo"],
    "productivity": ["Office", "Utility"],
    "development": ["Development"],
    "utilities": ["Utility"],
    "education": ["Education"],
    "science": ["Science"],
    "social": ["Network"],
}


class _UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, socket_path: str, timeout: float = 10.0) -> None:
        super().__init__("localhost", timeout=timeout)
        self._socket_path = socket_path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self._socket_path)
        self.sock = sock


class SnapdProvider(PackageProvider):
    """Queries Canonical snapd REST API over /run/snapd.socket."""

    id = "snap"
    display_name = "Snap"
    priority = 20

    def is_available(self) -> bool:
        return os.path.exists(SNAPD_SOCKET) or shutil.which("snap") is not None

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        if not os.path.exists(SNAPD_SOCKET):
            return {}
        conn = _UnixHTTPConnection(SNAPD_SOCKET, timeout=10.0)
        try:
            headers = {"Host": "localhost"}
            payload = None
            if body is not None:
                payload = json.dumps(body).encode("utf-8")
                headers["Content-Type"] = "application/json"
            conn.request(method, path, body=payload, headers=headers)
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw else {}
        except Exception:
            return {}
        finally:
            conn.close()

    def load_catalog(self, force_refresh: bool = False) -> list[AppEntry]:
        apps: dict[str, AppEntry] = {}

        # Query featured/wide sections from snapd REST API.
        for section in ("featured", "productivity", "development", "games", "art-and-design", "utilities"):
            q = urllib.parse.urlencode({"section": section, "scope": "wide"})
            data = self._request("GET", f"/v2/find?{q}")
            for item in data.get("result") or []:
                name = item.get("name") or ""
                if not name or item.get("type") not in (None, "app"):
                    continue
                if f"snap:{name}" in apps:
                    continue
                screenshots = [
                    m.get("url")
                    for m in (item.get("media") or [])
                    if m.get("type") == "screenshot" and m.get("url")
                ][:4]
                icon_url = item.get("icon") or ""
                if not icon_url:
                    for m in item.get("media") or []:
                        if m.get("type") == "icon" and m.get("url"):
                            icon_url = m["url"]
                            break
                pub = item.get("publisher") or {}
                apps[f"snap:{name}"] = AppEntry(
                    app_id=f"snap:{name}",
                    name=item.get("title") or name.replace("-", " ").title(),
                    summary=item.get("summary") or "",
                    description=item.get("description") or item.get("summary") or "",
                    developer=pub.get("display-name") or pub.get("username") or "",
                    source=self.id,
                    package_name=name,
                    categories=SNAP_SECTION_MAP.get(section, ["Utility"]),
                    icon_name=name,
                    icon_url=icon_url,
                    screenshots=screenshots,
                    version=item.get("version") or "",
                    desktop_id=f"{name}_{name}.desktop",
                )

        # Also merge currently installed snaps.
        for snap_id in self.get_installed():
            key = f"snap:{snap_id}"
            if key in apps:
                apps[key].installed = True
            else:
                apps[key] = AppEntry(
                    app_id=key,
                    name=snap_id.replace("-", " ").title(),
                    summary="Installed Snap package",
                    source=self.id,
                    package_name=snap_id,
                    categories=["Utility"],
                    icon_name=snap_id,
                    installed=True,
                )

        return list(apps.values())

    def get_installed(self) -> set[str]:
        data = self._request("GET", "/v2/snaps")
        result = data.get("result")
        if isinstance(result, list):
            return {
                item.get("name", "")
                for item in result
                if item.get("name") and item.get("type") in (None, "app")
            }
        if shutil.which("snap"):
            res = subprocess.run(
                ["snap", "list"], capture_output=True, text=True, timeout=5, check=False
            )
            if res.returncode == 0:
                lines = res.stdout.splitlines()[1:]
                return {ln.split()[0] for ln in lines if ln.strip()}
        return set()

    def install(
        self, app: AppEntry, on_progress: Callable[[float, str], None]
    ) -> tuple[bool, str]:
        pkg = app.package_name or app.app_id.removeprefix("snap:")
        on_progress(0.15, f"Installing {pkg} via snapd…")
        resp = self._request("POST", f"/v2/snaps/{pkg}", {"action": "install"})
        change_id = resp.get("change")
        if change_id:
            for _ in range(180):
                st = self._request("GET", f"/v2/changes/{change_id}").get("result") or {}
                status = st.get("status")
                tasks = st.get("tasks") or []
                if tasks:
                    done = sum(1 for t in tasks if t.get("status") == "Done")
                    frac = min(0.95, max(0.15, done / max(1, len(tasks))))
                    on_progress(frac, f"Installing… {int(frac * 100)}%")
                if status == "Done":
                    return True, "Installed via snapd."
                if status in ("Error", "Abort", "Hold"):
                    return False, st.get("err") or f"snapd status: {status}"
                time.sleep(1.0)

        if shutil.which("snap"):
            res = subprocess.run(
                ["snap", "install", pkg],
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0:
                return True, "Installed via snap."
            return False, (res.stderr or res.stdout).strip() or "snap install failed."
        return False, "snapd is unavailable or permission denied."

    def uninstall(self, app: AppEntry) -> tuple[bool, str]:
        pkg = app.package_name or app.app_id.removeprefix("snap:")
        resp = self._request("POST", f"/v2/snaps/{pkg}", {"action": "remove"})
        if resp.get("change"):
            return True, "Snap removal queued."
        if shutil.which("snap"):
            res = subprocess.run(
                ["snap", "remove", pkg],
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0:
                return True, "Uninstalled."
            return False, (res.stderr or res.stdout).strip() or "snap remove failed."
        return False, "snapd is unavailable."

    def launch(self, app: AppEntry) -> bool:
        pkg = app.package_name or app.app_id.removeprefix("snap:")
        if shutil.which("snap"):
            subprocess.Popen(["snap", "run", pkg])
            return True
        return False
