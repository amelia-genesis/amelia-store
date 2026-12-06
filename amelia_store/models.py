# SPDX-License-Identifier: BSD-3-Clause
"""Data models and XDG/Shell bridge paths for Amelia Store."""

from dataclasses import dataclass, field
import os


@dataclass
class AppEntry:
    app_id: str
    name: str
    summary: str
    description: str = ""
    developer: str = ""
    source: str = "flatpak"  # "flatpak" or "apt"
    package_name: str = ""
    categories: list[str] = field(default_factory=list)
    icon_name: str = ""
    icon_url: str = ""
    screenshots: list[str] = field(default_factory=list)
    installed: bool = False
    update_available: bool = False
    version: str = ""
    desktop_id: str = ""

    @property
    def is_game(self) -> bool:
        return "Game" in self.categories


def xdg_config_home() -> str:
    return os.environ.get("XDG_CONFIG_HOME") or os.path.join(
        os.path.expanduser("~"), ".config"
    )


def xdg_cache_home() -> str:
    return os.environ.get("XDG_CACHE_HOME") or os.path.join(
        os.path.expanduser("~"), ".cache"
    )


def installs_bridge_path() -> str:
    return os.path.join(xdg_config_home(), "amelia-shell", "installs.json")


def store_index_path() -> str:
    return os.path.join(xdg_cache_home(), "amelia-shell", "store-index.json")


def media_cache_dir() -> str:
    return os.path.join(xdg_cache_home(), "amelia-shell", "store-media")
