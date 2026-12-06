# SPDX-License-Identifier: BSD-3-Clause
"""Fedora / RHEL DNF + PackageKit package provider."""

import shutil
import subprocess
from typing import Callable

from ..models import AppEntry
from .base import PackageProvider


class DnfProvider(PackageProvider):
    """Discovers and manages RPM packages on Fedora/RHEL systems."""

    id = "dnf"
    display_name = "DNF"
    priority = 30

    def _dnf_bin(self) -> str | None:
        return shutil.which("dnf5") or shutil.which("dnf")

    def is_available(self) -> bool:
        return self._dnf_bin() is not None and shutil.which("rpm") is not None

    def load_catalog(self, force_refresh: bool = False) -> list[AppEntry]:
        dnf = self._dnf_bin()
        if not dnf:
            return []
        try:
            res = subprocess.run(
                [dnf, "repoquery", "--qf", "%{name}\t%{version}\t%{summary}", "--available"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
        except Exception:
            return []
        if res.returncode != 0:
            return []

        entries: list[AppEntry] = []
        for line in res.stdout.splitlines():
            parts = line.split("\t", 2)
            if len(parts) < 3:
                continue
            pkg, ver, summary = parts
            if pkg.startswith("lib") or pkg.endswith(("-devel", "-debuginfo", "-doc")):
                continue
            entries.append(
                AppEntry(
                    app_id=f"dnf:{pkg}",
                    name=pkg.replace("-", " ").title(),
                    summary=summary.strip(),
                    description=summary.strip(),
                    source=self.id,
                    package_name=pkg,
                    categories=["Utility"],
                    icon_name=pkg,
                    version=ver,
                    desktop_id=f"{pkg}.desktop",
                )
            )
            if len(entries) >= 2500:
                break
        return entries

    def get_installed(self) -> set[str]:
        if not shutil.which("rpm"):
            return set()
        try:
            res = subprocess.run(
                ["rpm", "-qa", "--qf", "%{NAME}\n"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if res.returncode == 0:
                return {f"dnf:{ln.strip()}" for ln in res.stdout.splitlines() if ln.strip()}
        except Exception:
            pass
        return set()

    def install(
        self, app: AppEntry, on_progress: Callable[[float, str], None]
    ) -> tuple[bool, str]:
        pkg = app.package_name or app.app_id.removeprefix("dnf:")
        on_progress(0.25, f"Installing {pkg} via PackageKit/DNF…")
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
        return False, "PackageKit (pkcon) is not installed."

    def uninstall(self, app: AppEntry) -> tuple[bool, str]:
        pkg = app.package_name or app.app_id.removeprefix("dnf:")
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
        return False, "PackageKit (pkcon) is not installed."

    def launch(self, app: AppEntry) -> bool:
        if app.package_name and shutil.which(app.package_name):
            subprocess.Popen([app.package_name])
            return True
        return False
