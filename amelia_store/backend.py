# SPDX-License-Identifier: BSD-3-Clause
"""Unified multi-provider backend for Amelia Store."""

import concurrent.futures
import hashlib
import json
import os
import threading
import urllib.request
from typing import Callable, Optional

from .models import (
    AppEntry,
    installs_bridge_path,
    media_cache_dir,
    store_index_path,
)
from .providers import PackageProvider, ProviderRegistry, create_default_registry


def _atomic_write_json(path: str, payload: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False)
    os.replace(tmp, path)


class StoreBackend:
    """Routes catalog, install, and media operations across active PackageProviders."""

    def __init__(self, registry: ProviderRegistry | None = None) -> None:
        self._lock = threading.Lock()
        self._install_states: dict[str, dict] = {}
        self._apps: dict[str, AppEntry] = {}
        self._registry = registry or create_default_registry()
        self._media_pool = concurrent.futures.ThreadPoolExecutor(max_workers=8)

    def active_providers(self) -> list[dict[str, str]]:
        return [
            {"id": p.id, "display_name": p.display_name}
            for p in self._registry.active_providers()
        ]

    def load_catalog(self, force_refresh: bool = False) -> list[AppEntry]:
        apps: dict[str, AppEntry] = {}
        for provider in self._registry.active_providers():
            try:
                entries = provider.load_catalog(force_refresh=force_refresh)
                installed = provider.get_installed()
                updates = provider.get_updates()
            except Exception:
                continue
            for entry in entries:
                if entry.app_id in installed or entry.package_name in installed:
                    entry.installed = True
                if entry.app_id in updates or entry.package_name in updates:
                    entry.update_available = True
                if entry.app_id not in apps:
                    apps[entry.app_id] = entry

        self._apps = apps
        ordered = sorted(apps.values(), key=lambda a: a.name.lower())
        self._export_shell_search_index(ordered)
        return ordered

    def get_app(self, app_id: str) -> Optional[AppEntry]:
        return self._apps.get(app_id)

    def _export_shell_search_index(self, apps: list[AppEntry]) -> None:
        payload = {
            "apps": [
                {"id": a.app_id, "name": a.name, "summary": a.summary}
                for a in apps[:2000]
            ]
        }
        try:
            _atomic_write_json(store_index_path(), payload)
        except Exception:
            pass

    def _publish_install_state(
        self, app: AppEntry, status: str, progress: float
    ) -> None:
        with self._lock:
            self._install_states[app.app_id] = {
                "id": app.app_id,
                "name": app.name,
                "status": status,
                "progress": round(max(0.0, min(1.0, progress)), 3),
                "icon_path": app.icon_name
                if os.path.isabs(app.icon_name)
                else "",
            }
            payload = {"items": list(self._install_states.values())}
        try:
            _atomic_write_json(installs_bridge_path(), payload)
        except Exception:
            pass

    def install_app(
        self,
        app: AppEntry,
        on_progress: Callable[[float, str], None],
        on_done: Callable[[bool, str], None],
    ) -> None:
        def worker() -> None:
            self._publish_install_state(app, "pending", 0.0)
            on_progress(0.05, f"Preparing {app.name}…")
            provider: PackageProvider | None = self._registry.get(app.source)
            if provider is None:
                self._publish_install_state(app, "error", 0.0)
                on_done(False, f"Provider '{app.source}' is not available.")
                return

            def forward_progress(frac: float, msg: str) -> None:
                self._publish_install_state(app, "installing", frac)
                on_progress(frac, msg)

            ok, msg = provider.install(app, forward_progress)
            if ok:
                app.installed = True
                app.update_available = False
                self._publish_install_state(app, "ready", 1.0)
            else:
                self._publish_install_state(app, "error", 0.0)
            on_done(ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def uninstall_app(
        self,
        app: AppEntry,
        on_done: Callable[[bool, str], None],
    ) -> None:
        def worker() -> None:
            provider = self._registry.get(app.source)
            if provider is None:
                on_done(False, f"Provider '{app.source}' is not available.")
                return
            ok, msg = provider.uninstall(app)
            if ok:
                app.installed = False
                app.update_available = False
            on_done(ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def launch_app(self, app: AppEntry) -> bool:
        provider = self._registry.get(app.source)
        if provider:
            return provider.launch(app)
        return False

    def fetch_cached_media_sync(self, url: str) -> Optional[str]:
        if not url:
            return None
        os.makedirs(media_cache_dir(), exist_ok=True)
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
        ext = os.path.splitext(url.split("?", 1)[0])[1] or ".png"
        dst = os.path.join(media_cache_dir(), f"{digest}{ext}")
        if os.path.isfile(dst):
            return dst
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "AmeliaStore/0.2"}
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = resp.read()
            tmp = f"{dst}.tmp.{os.getpid()}"
            with open(tmp, "wb") as fh:
                fh.write(data)
            os.replace(tmp, dst)
            return dst
        except Exception:
            return None

    def fetch_cached_media(
        self, url: str, on_ready: Callable[[Optional[str]], None]
    ) -> None:
        if not url:
            on_ready(None)
            return
        self._media_pool.submit(lambda: on_ready(self.fetch_cached_media_sync(url)))
