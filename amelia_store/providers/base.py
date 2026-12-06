# SPDX-License-Identifier: BSD-3-Clause
"""Base abstractions for pluggable package providers."""

from abc import ABC, abstractmethod
from typing import Callable

from ..models import AppEntry


class PackageProvider(ABC):
    """Abstract package source provider (Flatpak, Snap, APT, DNF, Pacman, ...)."""

    id: str = ""
    display_name: str = ""
    priority: int = 50

    @abstractmethod
    def is_available(self) -> bool:
        """Return True when this provider is usable on the current host."""

    @abstractmethod
    def load_catalog(self, force_refresh: bool = False) -> list[AppEntry]:
        """Return available applications from this source."""

    @abstractmethod
    def get_installed(self) -> set[str]:
        """Return installed package/app identifiers owned by this provider."""

    def get_updates(self) -> set[str]:
        """Return identifiers with pending updates."""
        return set()

    @abstractmethod
    def install(
        self,
        app: AppEntry,
        on_progress: Callable[[float, str], None],
    ) -> tuple[bool, str]:
        """Install an application synchronously (runs in worker thread)."""

    @abstractmethod
    def uninstall(self, app: AppEntry) -> tuple[bool, str]:
        """Uninstall an application synchronously."""

    def launch(self, app: AppEntry) -> bool:
        """Launch an installed application if supported."""
        return False


class ProviderRegistry:
    """Discovers and routes requests across active PackageProvider instances."""

    def __init__(self) -> None:
        self._providers: dict[str, PackageProvider] = {}

    def register(self, provider: PackageProvider) -> None:
        self._providers[provider.id] = provider

    def active_providers(self) -> list[PackageProvider]:
        active = [p for p in self._providers.values() if p.is_available()]
        return sorted(active, key=lambda p: (p.priority, p.display_name.lower()))

    def get(self, provider_id: str) -> PackageProvider | None:
        p = self._providers.get(provider_id)
        if p and p.is_available():
            return p
        return None
