# SPDX-License-Identifier: BSD-3-Clause
"""Pluggable package provider registry for Amelia Store."""

from .apt import AptProvider
from .base import PackageProvider, ProviderRegistry
from .dnf import DnfProvider
from .flathub import FlathubProvider
from .pacman import PacmanProvider
from .snapd import SnapdProvider


def create_default_registry() -> ProviderRegistry:
    """Create and populate the default multi-distro provider registry."""
    registry = ProviderRegistry()
    registry.register(FlathubProvider())
    registry.register(SnapdProvider())
    registry.register(AptProvider())
    registry.register(DnfProvider())
    registry.register(PacmanProvider())
    return registry


__all__ = [
    "AptProvider",
    "DnfProvider",
    "FlathubProvider",
    "PackageProvider",
    "PacmanProvider",
    "ProviderRegistry",
    "SnapdProvider",
    "create_default_registry",
]
