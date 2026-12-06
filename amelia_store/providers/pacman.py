# SPDX-License-Identifier: BSD-3-Clause
"""Arch / Manjaro Pacman + AUR (paru/yay) package provider."""

import os
import shutil
import subprocess
from typing import Callable

from ..models import AppEntry
from .base import PackageProvider


class PacmanProvider(PackageProvider):
    """Queries Arch sync DBs via pacman and optionally installs AUR via paru/yay."""

    id = "pacman"
    display_name = "Pacman"
    priority = 30

    def _aur_helper(self) -> str | None:
        return shutil.which("paru") or shutil.which("yay")

    def is_available(self) -> bool:
        return shutil.which("pacman") is not None

    def load_catalog(self, force_refresh: bool = False) -> list[AppEntry]:
        try:
            res = subprocess.run(
                ["pacman", "-Sl"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except Exception:
            return []
        if res.returncode != 0:
            return []

        entries: list[AppEntry] = []
        seen: set[str] = set()
        for line in res.stdout.splitlines():
            parts = line.split()
            if len(parts) < 3:
                continue
            repo, pkg, ver = parts[0], parts[1], parts[2]
            if pkg in seen or pkg.startswith("lib") or pkg.endswith(("-docs", "-debug")):
                continue
            seen.add(pkg)
            entries.append(
                AppEntry(
                    app_id=f"pacman:{pkg}",
                    name=pkg.replace("-", " ").title(),
                    summary=f"Arch {repo} package ({pkg} {ver})",
                    description=f"Repository: {repo}, Version: {ver}",
                    source=self.id,
                    package_name=pkg,
                    categories=["Utility"],
                    icon_name=pkg,
                    version=ver,
                    desktop_id=f"{pkg}.desktop",
                )
            )
            if len(entries) >= 3000:
                break
        return entries

    def get_installed(self) -> set[str]:
        try:
            res = subprocess.run(
                ["pacman", "-Qq"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if res.returncode == 0:
                return {f"pacman:{ln.strip()}" for ln in res.stdout.splitlines() if ln.strip()}
        except Exception:
            pass
        return set()

    def get_updates(self) -> set[str]:
        try:
            res = subprocess.run(
                ["pacman", "-Quq"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if res.returncode == 0:
                return {f"pacman:{ln.strip()}" for ln in res.stdout.splitlines() if ln.strip()}
        except Exception:
            pass
        return set()

    def install(
        self, app: AppEntry, on_progress: Callable[[float, str], None]
    ) -> tuple[bool, str]:
        pkg = app.package_name or app.app_id.removeprefix("pacman:")
        helper = self._aur_helper()
        if helper:
            on_progress(0.25, f"Installing {pkg} via {os.path.basename(helper)}…")
            res = subprocess.run(
                [helper, "-S", "--noconfirm", "--needed", pkg],
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0:
                return True, f"Installed via {os.path.basename(helper)}."
            return False, (res.stderr or res.stdout).strip() or "AUR helper failed."

        on_progress(0.25, f"Installing {pkg} via PackageKit/Pacman…")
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
        return False, "Neither paru/yay nor PackageKit (pkcon) is available."

    def uninstall(self, app: AppEntry) -> tuple[bool, str]:
        pkg = app.package_name or app.app_id.removeprefix("pacman:")
        helper = self._aur_helper()
        if helper:
            res = subprocess.run(
                [helper, "-Rns", "--noconfirm", pkg],
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0:
                return True, "Uninstalled."
            return False, (res.stderr or res.stdout).strip() or "Uninstall failed."
        if shutil.which("pkcon"):
            res = subprocess.run(
                ["pkcon", "remove", "-y", pkg],
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0:
                return True, "Uninstalled."
            return False, (res.stderr or res.stdout).strip() or "pkcon remove failed."
        return False, "No uninstaller available."

    def launch(self, app: AppEntry) -> bool:
        if app.package_name and shutil.which(app.package_name):
            subprocess.Popen([app.package_name])
            return True
        return False
