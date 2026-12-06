# SPDX-License-Identifier: BSD-3-Clause
"""Unit tests for pluggable multi-distro providers and JSON-RPC daemon."""

import unittest
from unittest import mock

from amelia_store.backend import StoreBackend
from amelia_store.daemon import StoreRpcHandler
from amelia_store.models import AppEntry
from amelia_store.providers.base import PackageProvider, ProviderRegistry
from amelia_store.providers.pacman import PacmanProvider
from amelia_store.providers.snapd import SnapdProvider


class _DummyProvider(PackageProvider):
    def __init__(self, pid: str, name: str, available: bool = True) -> None:
        self.id = pid
        self.display_name = name
        self.priority = 10
        self._available = available

    def is_available(self) -> bool:
        return self._available

    def load_catalog(self, force_refresh: bool = False) -> list[AppEntry]:
        return [
            AppEntry(
                app_id=f"{self.id}:demo",
                name="Demo App",
                summary="Test summary",
                source=self.id,
                package_name="demo",
                categories=["Utility"],
            )
        ]

    def get_installed(self) -> set[str]:
        return set()

    def install(self, app, on_progress):
        on_progress(0.5, "Halfway")
        return True, "OK"

    def uninstall(self, app):
        return True, "Removed"


class ProviderTests(unittest.TestCase):
    def test_registry_filters_unavailable(self) -> None:
        reg = ProviderRegistry()
        reg.register(_DummyProvider("a", "Alpha", available=True))
        reg.register(_DummyProvider("b", "Beta", available=False))
        active = reg.active_providers()
        self.assertEqual([p.id for p in active], ["a"])

    def test_pacman_prefers_paru_when_present(self) -> None:
        pac = PacmanProvider()
        app = AppEntry(
            app_id="pacman:neovim",
            name="Neovim",
            summary="Editor",
            source="pacman",
            package_name="neovim",
        )
        with mock.patch("shutil.which", side_effect=lambda x: f"/usr/bin/{x}" if x == "paru" else None), \
             mock.patch("subprocess.run") as mrun:
            mrun.return_value = mock.Mock(returncode=0, stdout="", stderr="")
            ok, msg = pac.install(app, lambda _f, _t: None)
        self.assertTrue(ok)
        self.assertIn("paru", msg)
        mrun.assert_called_once()
        self.assertEqual(mrun.call_args[0][0][0], "/usr/bin/paru")

    def test_snapd_catalog_parsing(self) -> None:
        snap = SnapdProvider()
        fake_find = {
            "result": [
                {
                    "name": "spotify",
                    "title": "Spotify",
                    "summary": "Music streaming",
                    "version": "1.2.3",
                    "icon": "https://example.com/spotify.png",
                    "media": [{"type": "screenshot", "url": "https://example.com/sc.png"}],
                    "publisher": {"display-name": "Spotify AB"},
                }
            ]
        }
        with mock.patch.object(snap, "_request", return_value=fake_find), \
             mock.patch.object(snap, "get_installed", return_value={"spotify"}):
            items = snap.load_catalog()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].app_id, "snap:spotify")
        self.assertEqual(items[0].source, "snap")
        self.assertTrue(items[0].installed)
        self.assertEqual(items[0].icon_url, "https://example.com/spotify.png")

    def test_rpc_handler_flow(self) -> None:
        reg = ProviderRegistry()
        reg.register(_DummyProvider("dummy", "Dummy", available=True))
        backend = StoreBackend(registry=reg)
        rpc = StoreRpcHandler(backend=backend)

        p_resp = rpc.handle_request({"id": 1, "method": "providers.list"})
        self.assertEqual(p_resp["result"]["providers"], [{"id": "dummy", "display_name": "Dummy"}])

        c_resp = rpc.handle_request({"id": 2, "method": "catalog.list"})
        self.assertEqual(len(c_resp["result"]["apps"]), 1)

        notes = []
        i_resp = rpc.handle_request(
            {"id": 3, "method": "app.install", "params": {"app_id": "dummy:demo"}},
            notify=lambda m, p: notes.append((m, p)),
        )
        self.assertTrue(i_resp["result"]["ok"])
        self.assertTrue(any(m == "install.progress" for m, _ in notes))


if __name__ == "__main__":
    unittest.main()
