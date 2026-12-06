# SPDX-License-Identifier: BSD-3-Clause
"""Unified AppStream, Flatpak, and APT (PackageKit) backend for Amelia Store."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import urllib.request
from typing import Callable, Optional

from .models import (
    AppEntry,
    installs_bridge_path,
    media_cache_dir,
    store_index_path,
)

# Curated fallback catalog shown even when offline or before AppStream metadata
# has finished syncing on a fresh installation.
CURATED_APPS: list[dict] = [
    {
        "id": "org.videolan.VLC",
        "name": "VLC",
        "summary": "Universal multimedia player for video and audio",
        "source": "flatpak",
        "package": "vlc",
        "categories": ["AudioVideo", "Player"],
        "icon": "vlc",
        "developer": "VideoLAN",
    },
    {
        "id": "org.gimp.GIMP",
        "name": "GIMP",
        "summary": "GNU Image Manipulation Program",
        "source": "flatpak",
        "package": "gimp",
        "categories": ["Graphics", "2DGraphics"],
        "icon": "gimp",
        "developer": "GIMP Team",
    },
    {
        "id": "org.mozilla.firefox",
        "name": "Firefox",
        "summary": "Fast, private web browser",
        "source": "apt",
        "package": "firefox-esr",
        "categories": ["Network", "WebBrowser"],
        "icon": "firefox-esr",
        "developer": "Mozilla",
    },
    {
        "id": "org.libreoffice.LibreOffice",
        "name": "LibreOffice",
        "summary": "Complete open-source office suite",
        "source": "flatpak",
        "package": "libreoffice",
        "categories": ["Office"],
        "icon": "libreoffice-startcenter",
        "developer": "The Document Foundation",
    },
    {
        "id": "com.obsproject.Studio",
        "name": "OBS Studio",
        "summary": "Live streaming and screen recording studio",
        "source": "flatpak",
        "package": "obs-studio",
        "categories": ["AudioVideo", "Recorder"],
        "icon": "com.obsproject.Studio",
        "developer": "OBS Project",
    },
    {
        "id": "org.gnome.Calculator",
        "name": "Calculator",
        "summary": "Perform arithmetic, scientific, and financial calculations",
        "source": "apt",
        "package": "gnome-calculator",
        "categories": ["Utility", "Calculator"],
        "icon": "org.gnome.Calculator",
        "developer": "GNOME",
    },
    {
        "id": "org.gnome.Loupe",
        "name": "Image Viewer",
        "summary": "Browse and inspect photos cleanly",
        "source": "apt",
        "package": "loupe",
        "categories": ["Graphics", "Viewer"],
        "icon": "org.gnome.Loupe",
        "developer": "GNOME",
    },
    {
        "id": "org.gnome.TextEditor",
        "name": "Text Editor",
        "summary": "Clean Material-inspired text and code editor",
        "source": "apt",
        "package": "gnome-text-editor",
        "categories": ["Utility", "TextEditor"],
        "icon": "org.gnome.TextEditor",
        "developer": "GNOME",
    },
    {
        "id": "org.supertuxkart.SuperTuxKart",
        "name": "SuperTuxKart",
        "summary": "3D open-source arcade kart racing game",
        "source": "flatpak",
        "package": "supertuxkart",
        "categories": ["Game", "ArcadeGame"],
        "icon": "supertuxkart",
        "developer": "SuperTuxKart Team",
    },
    {
        "id": "org.wesnoth.Wesnoth",
        "name": "Battle for Wesnoth",
        "summary": "Turn-based tactical strategy game",
        "source": "flatpak",
        "package": "wesnoth",
        "categories": ["Game", "StrategyGame"],
        "icon": "wesnoth",
        "developer": "Wesnoth Project",
    },
    {
        "id": "org.godotengine.Godot",
        "name": "Godot Engine",
        "summary": "Cross-platform 2D and 3D game engine",
        "source": "flatpak",
        "package": "godot3",
        "categories": ["Development", "Game"],
        "icon": "org.godotengine.Godot",
        "developer": "Godot Foundation",
    },
    {
        "id": "org.inkscape.Inkscape",
        "name": "Inkscape",
        "summary": "Scalable vector graphics editor",
        "source": "flatpak",
        "package": "inkscape",
        "categories": ["Graphics", "VectorGraphics"],
        "icon": "org.inkscape.Inkscape",
        "developer": "Inkscape Project",
    },
]


def _atomic_write_json(path: str, payload: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False)
    os.replace(tmp, path)


class StoreBackend:
    """Queries AppStream metadata and drives Flatpak + PackageKit installs."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._install_states: dict[str, dict] = {}
        self._apps: dict[str, AppEntry] = {}

    def has_flatpak(self) -> bool:
        return shutil.which("flatpak") is not None

    def has_packagekit(self) -> bool:
        try:
            import gi

            gi.require_version("PackageKitGlib", "1.0")
            from gi.repository import PackageKitGlib  # noqa: F401

            return True
        except Exception:
            return False

    def load_catalog(self) -> list[AppEntry]:
        apps: dict[str, AppEntry] = {}

        # 1. Seed with curated entries so the UI is immediately rich.
        for raw in CURATED_APPS:
            entry = AppEntry(
                app_id=raw["id"],
                name=raw["name"],
                summary=raw["summary"],
                source=raw["source"] if self.has_flatpak() else "apt",
                package_name=raw["package"],
                categories=list(raw["categories"]),
                icon_name=raw["icon"],
                developer=raw.get("developer", ""),
            )
            apps[entry.app_id] = entry

        # 2. Merge system & Flatpak AppStream catalog via gir1.2-appstream-1.0.
        self._load_appstream_components(apps)

        # 3. Detect installed Flatpak apps and APT packages.
        installed_flatpaks = self._get_installed_flatpaks()
        flatpak_updates = self._get_flatpak_updates()
        for app_id in installed_flatpaks:
            if app_id in apps:
                apps[app_id].installed = True
                apps[app_id].source = "flatpak"
                apps[app_id].desktop_id = f"{app_id}.desktop"
                apps[app_id].update_available = app_id in flatpak_updates

        installed_debs = self._get_installed_debs()
        for entry in apps.values():
            if not entry.installed and entry.package_name in installed_debs:
                entry.installed = True
                entry.source = "apt"

        self._apps = apps
        self._export_shell_search_index(list(apps.values()))
        return sorted(apps.values(), key=lambda a: a.name.lower())

    def _load_appstream_components(self, apps: dict[str, AppEntry]) -> None:
        try:
            import gi

            gi.require_version("AppStream", "1.0")
            from gi.repository import AppStream
        except Exception:
            return

        pool = AppStream.Pool()
        try:
            pool.load()
        except Exception:
            return

        components = pool.get_components()
        limit = 350
        for i in range(components.get_size()):
            if len(apps) >= limit:
                break
            comp = components.index_safe(i)
            if comp is None or comp.get_kind() != AppStream.ComponentKind.DESKTOP_APP:
                continue
            cid = comp.get_id() or ""
            name = comp.get_name() or ""
            summary = comp.get_summary() or ""
            if not cid or not name:
                continue

            norm_id = cid[:-8] if cid.endswith(".desktop") else cid
            cats = list(comp.get_categories() or [])
            pkg_names = list(comp.get_pkgnames() or [])
            pkg_name = pkg_names[0] if pkg_names else norm_id.lower()

            icons = list(comp.get_icons() or [])
            icon_name = ""
            icon_url = ""
            for ic in icons:
                kind = ic.get_kind()
                if kind == AppStream.IconKind.STOCK and not icon_name:
                    icon_name = ic.get_name() or ""
                elif kind in (AppStream.IconKind.LOCAL, AppStream.IconKind.CACHED):
                    fn = ic.get_filename() or ""
                    if fn and os.path.isfile(fn):
                        icon_name = fn
                        break
                elif kind == AppStream.IconKind.REMOTE and not icon_url:
                    icon_url = ic.get_url() or ""

            screenshots: list[str] = []
            for sc in list(comp.get_screenshots_all() or [])[:5]:
                for img in list(sc.get_images() or []):
                    url = img.get_url() or ""
                    if url:
                        screenshots.append(url)
                        break

            source = "flatpak" if comp.get_origin() == "flathub" else "apt"
            existing = apps.get(norm_id)
            if existing:
                if not existing.description:
                    existing.description = comp.get_description() or summary
                if not existing.screenshots and screenshots:
                    existing.screenshots = screenshots
                if not existing.icon_url and icon_url:
                    existing.icon_url = icon_url
                if icon_name and os.path.isabs(icon_name):
                    existing.icon_name = icon_name
                if pkg_names:
                    existing.package_name = pkg_name
            else:
                apps[norm_id] = AppEntry(
                    app_id=norm_id,
                    name=name,
                    summary=summary,
                    description=comp.get_description() or summary,
                    developer=comp.get_developer().get_name()
                    if hasattr(comp, "get_developer") and comp.get_developer()
                    else "",
                    source=source,
                    package_name=pkg_name,
                    categories=cats,
                    icon_name=icon_name or norm_id,
                    icon_url=icon_url,
                    screenshots=screenshots,
                    desktop_id=cid if cid.endswith(".desktop") else f"{norm_id}.desktop",
                )

    def _get_installed_flatpaks(self) -> set[str]:
        if not self.has_flatpak():
            return set()
        try:
            res = subprocess.run(
                ["flatpak", "list", "--app", "--columns=application"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if res.returncode == 0:
                return {ln.strip() for ln in res.stdout.splitlines() if ln.strip()}
        except Exception:
            pass
        return set()

    def _get_flatpak_updates(self) -> set[str]:
        if not self.has_flatpak():
            return set()
        try:
            res = subprocess.run(
                ["flatpak", "remote-ls", "--updates", "--app", "--columns=application"],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            if res.returncode == 0:
                return {ln.strip() for ln in res.stdout.splitlines() if ln.strip()}
        except Exception:
            pass
        return set()

    def _get_installed_debs(self) -> set[str]:
        try:
            res = subprocess.run(
                ["dpkg-query", "-W", "-f=${Package}\n"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if res.returncode == 0:
                return {ln.strip() for ln in res.stdout.splitlines() if ln.strip()}
        except Exception:
            pass
        return set()

    def _export_shell_search_index(self, apps: list[AppEntry]) -> None:
        payload = {
            "apps": [
                {"id": a.app_id, "name": a.name, "summary": a.summary}
                for a in apps[:400]
            ]
        }
        try:
            _atomic_write_json(store_index_path(), payload)
        except OSError:
            pass

    def _publish_install_state(
        self, app: AppEntry, status: str, progress: float
    ) -> None:
        with self._lock:
            self._install_states[app.app_id] = {
                "id": app.app_id,
                "name": app.name,
                "status": status,
                "progress": max(0.0, min(1.0, progress)),
                "icon_path": app.icon_name
                if os.path.isabs(app.icon_name) and os.path.isfile(app.icon_name)
                else "",
            }
            payload = {"items": list(self._install_states.values())}
        try:
            _atomic_write_json(installs_bridge_path(), payload)
        except OSError:
            pass

    def install_app(
        self,
        app: AppEntry,
        on_progress: Callable[[float, str], None],
        on_done: Callable[[bool, str], None],
    ) -> None:
        def worker() -> None:
            self._publish_install_state(app, "pending", 0.05)
            on_progress(0.05, "Preparing…")
            if app.source == "flatpak" and self.has_flatpak():
                ok, msg = self._run_flatpak_install(app, on_progress)
            else:
                ok, msg = self._run_apt_install(app, on_progress)

            if ok:
                app.installed = True
                app.update_available = False
                self._publish_install_state(app, "ready", 1.0)
            else:
                self._publish_install_state(app, "error", 0.0)
            on_done(ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _run_flatpak_install(
        self, app: AppEntry, on_progress: Callable[[float, str], None]
    ) -> tuple[bool, str]:
        self._publish_install_state(app, "installing", 0.15)
        on_progress(0.15, "Installing via Flatpak…")
        cmd = [
            "flatpak",
            "install",
            "--noninteractive",
            "-y",
            "flathub",
            app.app_id,
        ]
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        pct_re = re.compile(r"(\d{1,3})%")
        last_lines: list[str] = []
        assert proc.stdout is not None
        for line in proc.stdout:
            last_lines.append(line.strip())
            if len(last_lines) > 8:
                last_lines.pop(0)
            m = pct_re.search(line)
            if m:
                val = min(0.95, max(0.15, int(m.group(1)) / 100.0))
                self._publish_install_state(app, "installing", val)
                on_progress(val, f"Installing… {int(val * 100)}%")
        rc = proc.wait()
        if rc == 0:
            return True, "Installed successfully."
        return False, "\n".join(last_lines) or "Flatpak install failed."

    def _run_apt_install(
        self, app: AppEntry, on_progress: Callable[[float, str], None]
    ) -> tuple[bool, str]:
        pkg = app.package_name or app.app_id.lower()
        self._publish_install_state(app, "installing", 0.25)
        on_progress(0.25, f"Installing {pkg} via PackageKit…")
        if shutil.which("pkcon"):
            res = subprocess.run(
                ["pkcon", "install", "-y", pkg],
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0:
                return True, "Installed successfully."
            return False, (res.stderr or res.stdout).strip() or "pkcon install failed."
        return False, "Neither flatpak nor PackageKit (pkcon) is available."

    def uninstall_app(
        self,
        app: AppEntry,
        on_done: Callable[[bool, str], None],
    ) -> None:
        def worker() -> None:
            if app.source == "flatpak" and self.has_flatpak():
                res = subprocess.run(
                    ["flatpak", "uninstall", "--noninteractive", "-y", app.app_id],
                    capture_output=True,
                    text=True,
                    check=False,
                )
            elif shutil.which("pkcon") and app.package_name:
                res = subprocess.run(
                    ["pkcon", "remove", "-y", app.package_name],
                    capture_output=True,
                    text=True,
                    check=False,
                )
            else:
                on_done(False, "No supported package backend found.")
                return

            if res.returncode == 0:
                app.installed = False
                app.update_available = False
                on_done(True, "Uninstalled.")
            else:
                on_done(False, (res.stderr or res.stdout).strip() or "Uninstall failed.")

        threading.Thread(target=worker, daemon=True).start()

    def launch_app(self, app: AppEntry) -> None:
        if app.desktop_id and shutil.which("gtk-launch"):
            subprocess.Popen(["gtk-launch", app.desktop_id])
            return
        if app.source == "flatpak" and self.has_flatpak():
            subprocess.Popen(["flatpak", "run", app.app_id])
            return
        if app.package_name and shutil.which(app.package_name):
            subprocess.Popen([app.package_name])

    def fetch_cached_media(
        self, url: str, on_ready: Callable[[Optional[str]], None]
    ) -> None:
        if not url:
            on_ready(None)
            return
        os.makedirs(media_cache_dir(), exist_ok=True)
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
        ext = os.path.splitext(url.split("?", 1)[0])[1] or ".png"
        dst = os.path.join(media_cache_dir(), f"{digest}{ext}")
        if os.path.isfile(dst):
            on_ready(dst)
            return

        def worker() -> None:
            try:
                req = urllib.request.Request(
                    url, headers={"User-Agent": "AmeliaStore/0.1"}
                )
                with urllib.request.urlopen(req, timeout=8) as resp:
                    data = resp.read()
                tmp = f"{dst}.tmp.{os.getpid()}"
                with open(tmp, "wb") as fh:
                    fh.write(data)
                os.replace(tmp, dst)
                on_ready(dst)
            except Exception:
                on_ready(None)

        threading.Thread(target=worker, daemon=True).start()
