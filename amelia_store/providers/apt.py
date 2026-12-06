# SPDX-License-Identifier: BSD-3-Clause
"""Debian / Ubuntu APT + PackageKit package provider."""

import glob
import shutil
import subprocess
from typing import Callable

from ..models import AppEntry
from .base import PackageProvider


class AptProvider(PackageProvider):
    """Discovers Debian/Ubuntu GUI packages from APT lists and installs via pkcon/apt."""

    id = "apt"
    display_name = "APT"
    priority = 30

    def is_available(self) -> bool:
        return shutil.which("dpkg-query") is not None and bool(
            glob.glob("/var/lib/apt/lists/*_Packages")
        )

    def load_catalog(self, force_refresh: bool = False) -> list[AppEntry]:
        gui_sections = {
            "x11",
            "gnome",
            "kde",
            "graphics",
            "video",
            "sound",
            "games",
            "editors",
            "web",
            "net",
            "utils",
            "mail",
            "office",
            "science",
            "education",
            "math",
        }
        sec_to_cats = {
            "games": ["Game"],
            "graphics": ["Graphics"],
            "video": ["AudioVideo"],
            "sound": ["AudioVideo"],
            "editors": ["Office", "Utility"],
            "office": ["Office"],
            "web": ["Network"],
            "net": ["Network"],
            "mail": ["Network", "Office"],
            "utils": ["Utility"],
            "science": ["Science", "Education"],
            "education": ["Education"],
            "math": ["Science", "Education"],
            "gnome": ["Utility"],
            "kde": ["Utility"],
            "x11": ["Utility"],
        }
        gui_deps = (
            "libgtk",
            "libqt",
            "libsdl",
            "libwx",
            "libfltk",
            "libx11",
            "libwayland",
            "libgdk",
            "libadwaita",
            "libglfw",
            "python3-gi",
            "python3-pyqt",
            "python3-tk",
            "libtk",
        )
        skip_suffixes = (
            "-dev",
            "-doc",
            "-dbg",
            "-dbgsym",
            "-common",
            "-data",
            "-l10n",
            "-locale",
            "-locales",
            "-plugins",
            "-plugin",
        )

        apps: dict[str, AppEntry] = {}
        for path in sorted(glob.glob("/var/lib/apt/lists/*_Packages")):
            try:
                fh = open(path, "r", encoding="utf-8", errors="ignore")
            except OSError:
                continue
            with fh:
                pkg = sec = desc = deps = ver = ""
                for line in fh:
                    if line == "\n":
                        if (
                            pkg
                            and sec in gui_sections
                            and not pkg.startswith("lib")
                            and not pkg.endswith(skip_suffixes)
                            and any(k in deps for k in gui_deps)
                        ):
                            app_id = f"apt:{pkg}"
                            if app_id not in apps:
                                apps[app_id] = AppEntry(
                                    app_id=app_id,
                                    name=pkg.replace("-", " ").title(),
                                    summary=desc or f"Debian package ({pkg})",
                                    description=desc or f"Debian package {pkg} ({sec})",
                                    source=self.id,
                                    package_name=pkg,
                                    categories=sec_to_cats.get(sec, ["Utility"]),
                                    icon_name=pkg,
                                    version=ver,
                                    desktop_id=f"{pkg}.desktop",
                                )
                        pkg = sec = desc = deps = ver = ""
                    elif line.startswith("Package: "):
                        pkg = line[9:].strip()
                    elif line.startswith("Section: "):
                        sec = line[9:].strip().split("/")[-1].lower()
                    elif line.startswith("Description: "):
                        desc = line[13:].strip()
                    elif line.startswith("Depends: "):
                        deps = line[9:].lower()
                    elif line.startswith("Version: "):
                        ver = line[9:].strip()
        return list(apps.values())

    def get_installed(self) -> set[str]:
        try:
            res = subprocess.run(
                ["dpkg-query", "-W", "-f=${Package}\n"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if res.returncode == 0:
                return {f"apt:{ln.strip()}" for ln in res.stdout.splitlines() if ln.strip()}
        except Exception:
            pass
        return set()

    def install(
        self, app: AppEntry, on_progress: Callable[[float, str], None]
    ) -> tuple[bool, str]:
        pkg = app.package_name or app.app_id.removeprefix("apt:")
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
        return False, "PackageKit (pkcon) is not installed."

    def uninstall(self, app: AppEntry) -> tuple[bool, str]:
        pkg = app.package_name or app.app_id.removeprefix("apt:")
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
        if app.desktop_id and shutil.which("gtk-launch"):
            subprocess.Popen(["gtk-launch", app.desktop_id])
            return True
        if app.package_name and shutil.which(app.package_name):
            subprocess.Popen([app.package_name])
            return True
        return False
