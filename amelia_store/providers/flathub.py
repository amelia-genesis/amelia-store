# SPDX-License-Identifier: BSD-3-Clause
"""Flathub + Flatpak universal package provider."""

import gzip
import os
import re
import shutil
import subprocess
import time
import urllib.request
import xml.etree.ElementTree as ET
from typing import Callable

from ..models import AppEntry, media_cache_dir
from .base import PackageProvider

FLATHUB_APPSTREAM_URL = "https://dl.flathub.org/repo/appstream/x86_64/appstream.xml.gz"
FLATHUB_ICON_CDN = "https://dl.flathub.org/repo/appstream/x86_64/icons/128x128"


class FlathubProvider(PackageProvider):
    """Browses Flathub AppStream catalog and installs via flatpak."""

    id = "flatpak"
    display_name = "Flatpak"
    priority = 10

    def is_available(self) -> bool:
        # Catalog is always browsable via Flathub AppStream; install checks flatpak CLI.
        return True

    def load_catalog(self, force_refresh: bool = False) -> list[AppEntry]:
        cache_dir = os.path.dirname(media_cache_dir())
        os.makedirs(cache_dir, exist_ok=True)
        cache_path = os.path.join(cache_dir, "flathub-appstream.xml.gz")

        need_fetch = force_refresh or not os.path.isfile(cache_path)
        if not need_fetch and (time.time() - os.path.getmtime(cache_path) > 86400):
            need_fetch = True

        if need_fetch:
            try:
                req = urllib.request.Request(
                    FLATHUB_APPSTREAM_URL,
                    headers={"User-Agent": "AmeliaStore/0.2"},
                )
                with urllib.request.urlopen(req, timeout=15) as resp:
                    data = resp.read()
                tmp = f"{cache_path}.tmp.{os.getpid()}"
                with open(tmp, "wb") as fh:
                    fh.write(data)
                os.replace(tmp, cache_path)
            except Exception:
                if not os.path.isfile(cache_path):
                    return []

        try:
            with gzip.open(cache_path, "rb") as fh:
                root = ET.parse(fh).getroot()
        except Exception:
            return []

        entries: list[AppEntry] = []
        for comp in root.findall("component"):
            ctype = comp.attrib.get("type", "")
            if ctype not in ("desktop-application", "desktop"):
                continue
            cid = (comp.findtext("id") or "").strip()
            name = (comp.findtext("name") or "").strip()
            if not cid or not name:
                continue
            norm_id = cid[:-8] if cid.endswith(".desktop") else cid
            summary = (comp.findtext("summary") or "").strip()
            dev = (
                comp.findtext("developer/name")
                or comp.findtext("developer_name")
                or ""
            ).strip()

            desc_el = comp.find("description")
            desc = ""
            if desc_el is not None:
                desc = " ".join("".join(desc_el.itertext()).split())

            cats = [
                c.text.strip()
                for c in comp.findall("categories/category")
                if c.text and c.text.strip()
            ]

            icon_url = ""
            for ic in comp.findall("icon"):
                itype = ic.attrib.get("type", "")
                val = (ic.text or "").strip()
                if not val:
                    continue
                if itype == "remote" and val.startswith("http"):
                    icon_url = val
                    if "128x128" in val:
                        break
                elif itype == "cached" and not icon_url:
                    icon_url = f"{FLATHUB_ICON_CDN}/{val}"

            screenshots: list[str] = []
            for sc in comp.findall("screenshots/screenshot")[:4]:
                best = ""
                for img in sc.findall("image"):
                    u = (img.text or "").strip()
                    if not u:
                        continue
                    best = u
                    if "752x" in u or "1248x" in u:
                        break
                if best:
                    screenshots.append(best)

            entries.append(
                AppEntry(
                    app_id=norm_id,
                    name=name,
                    summary=summary,
                    description=desc or summary,
                    developer=dev,
                    source=self.id,
                    package_name=norm_id.split(".")[-1].lower(),
                    categories=cats,
                    icon_name=norm_id,
                    icon_url=icon_url,
                    screenshots=screenshots,
                    desktop_id=f"{norm_id}.desktop",
                )
            )
        return entries

    def get_installed(self) -> set[str]:
        if not shutil.which("flatpak"):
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

    def get_updates(self) -> set[str]:
        if not shutil.which("flatpak"):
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

    def install(
        self, app: AppEntry, on_progress: Callable[[float, str], None]
    ) -> tuple[bool, str]:
        if not shutil.which("flatpak"):
            return False, "flatpak is not installed on this system."

        on_progress(0.1, "Ensuring Flathub remote…")
        subprocess.run(
            [
                "flatpak",
                "remote-add",
                "--if-not-exists",
                "--user",
                "flathub",
                "https://dl.flathub.org/repo/flathub.flatpakrepo",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        on_progress(0.2, f"Installing {app.name} via Flatpak…")
        proc = subprocess.Popen(
            [
                "flatpak",
                "install",
                "--user",
                "--noninteractive",
                "-y",
                "flathub",
                app.app_id,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        pct_re = re.compile(r"(\d{1,3})%")
        tail: list[str] = []
        assert proc.stdout is not None
        for line in proc.stdout:
            tail.append(line.strip())
            if len(tail) > 8:
                tail.pop(0)
            m = pct_re.search(line)
            if m:
                val = min(0.95, max(0.2, int(m.group(1)) / 100.0))
                on_progress(val, f"Installing… {int(val * 100)}%")
        rc = proc.wait()
        if rc == 0:
            return True, "Installed via Flatpak."
        return False, "\n".join(tail) or "Flatpak install failed."

    def uninstall(self, app: AppEntry) -> tuple[bool, str]:
        if not shutil.which("flatpak"):
            return False, "flatpak is not installed."
        res = subprocess.run(
            ["flatpak", "uninstall", "--noninteractive", "-y", app.app_id],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            return True, "Uninstalled."
        return False, (res.stderr or res.stdout).strip() or "Flatpak uninstall failed."

    def launch(self, app: AppEntry) -> bool:
        if shutil.which("flatpak"):
            subprocess.Popen(["flatpak", "run", app.app_id])
            return True
        return False
