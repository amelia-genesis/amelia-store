# SPDX-License-Identifier: BSD-3-Clause
"""Play Store Tablet MD3 UI for Amelia Store (GTK4 + Libadwaita)."""

import os
import sys
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from .backend import StoreBackend  # noqa: E402
from .models import AppEntry  # noqa: E402

STORE_CSS = b"""
.amelia-rail {
  padding: 12px 8px;
  background-color: @sidebar_bg_color;
}
.amelia-rail-btn {
  border-radius: 9999px;
  padding: 10px 6px;
  min-width: 60px;
}
.amelia-rail-btn.active {
  background-color: alpha(@accent_bg_color, 0.22);
  color: @accent_color;
  font-weight: 600;
}
.amelia-search-pill {
  border-radius: 9999px;
  min-height: 44px;
  padding-left: 16px;
  padding-right: 16px;
}
.amelia-subtab {
  border-radius: 0;
  padding: 8px 14px;
  font-weight: 600;
  border-bottom: 3px solid transparent;
}
.amelia-subtab.active {
  color: @accent_color;
  border-bottom: 3px solid @accent_color;
}
.amelia-app-card {
  padding: 8px;
  border-radius: 18px;
}
.amelia-icon-tile {
  border-radius: 22px;
  background-color: @card_bg_color;
  padding: 14px;
}
.amelia-banner-card {
  border-radius: 18px;
  background-color: @card_bg_color;
  padding: 0px;
}
.amelia-banner-art {
  border-radius: 16px;
  background-image: linear-gradient(135deg, alpha(@accent_bg_color, 0.42), alpha(@window_bg_color, 0.85));
}
.amelia-source-pill {
  border-radius: 9999px;
  padding: 2px 10px;
  font-size: 11px;
  background-color: alpha(@accent_bg_color, 0.16);
  color: @accent_color;
}
"""


def _make_app_icon_widget(
    app: AppEntry, size: int, backend: StoreBackend | None = None
) -> Gtk.Widget:
    if app.icon_name and os.path.isabs(app.icon_name) and os.path.isfile(app.icon_name):
        img = Gtk.Image.new_from_file(app.icon_name)
        img.set_pixel_size(size)
        return img

    if app.icon_url and backend is not None:
        holder = Gtk.Box()
        holder.set_size_request(size, size)
        holder.set_halign(Gtk.Align.CENTER)
        holder.set_valign(Gtk.Align.CENTER)
        avatar = Adw.Avatar(size=size, text=app.name, show_initials=True)
        holder.append(avatar)

        def _swap(path: str | None) -> bool:
            if path and os.path.isfile(path):
                img = Gtk.Image.new_from_file(path)
                img.set_pixel_size(size)
                while child := holder.get_first_child():
                    holder.remove(child)
                holder.append(img)
            return False

        backend.fetch_cached_media(
            app.icon_url, lambda path: GLib.idle_add(_swap, path)
        )
        return holder

    display = Gdk.Display.get_default()
    if app.icon_name and display is not None:
        theme = Gtk.IconTheme.get_for_display(display)
        if theme.has_icon(app.icon_name):
            img = Gtk.Image.new_from_icon_name(app.icon_name)
            img.set_pixel_size(size)
            return img

    return Adw.Avatar(size=size, text=app.name, show_initials=True)


class AppDetailPage(Adw.NavigationPage):
    """Detail view pushed onto Adw.NavigationView when clicking any app card."""

    def __init__(self, app: AppEntry, backend: StoreBackend, on_changed) -> None:
        super().__init__(title=app.name)
        self.app = app
        self.backend = backend
        self.on_changed = on_changed

        toolbar_view = Adw.ToolbarView()
        toolbar_view.add_top_bar(Adw.HeaderBar())
        self.set_child(toolbar_view)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        toolbar_view.set_content(scroll)

        clamp = Adw.Clamp(maximum_size=900)
        scroll.set_child(clamp)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        root.set_margin_top(20)
        root.set_margin_bottom(28)
        root.set_margin_start(24)
        root.set_margin_end(24)
        clamp.set_child(root)

        # Header row: icon + title/dev + action pills
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=20)
        icon_frame = Gtk.Box()
        icon_frame.add_css_class("amelia-icon-tile")
        icon_frame.append(_make_app_icon_widget(app, 84, self.backend))
        header.append(icon_frame)

        meta = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        meta.set_hexpand(True)
        title_lbl = Gtk.Label(label=app.name)
        title_lbl.set_xalign(0.0)
        title_lbl.add_css_class("title-1")
        meta.append(title_lbl)

        sub_text = app.developer or "Linux Desktop Application"
        sub_lbl = Gtk.Label(label=f"{sub_text}  •  {app.source.upper()}")
        sub_lbl.set_xalign(0.0)
        sub_lbl.add_css_class("dim-label")
        meta.append(sub_lbl)

        self.progress_bar = Gtk.ProgressBar()
        self.progress_bar.set_show_text(True)
        self.progress_bar.set_visible(False)
        meta.append(self.progress_bar)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        btn_row.set_margin_top(6)

        self.primary_btn = Gtk.Button()
        self.primary_btn.add_css_class("suggested-action")
        self.primary_btn.add_css_class("pill")
        self.primary_btn.connect("clicked", self._on_primary_clicked)
        btn_row.append(self.primary_btn)

        self.uninstall_btn = Gtk.Button(label="Uninstall")
        self.uninstall_btn.add_css_class("destructive-action")
        self.uninstall_btn.add_css_class("pill")
        self.uninstall_btn.connect("clicked", self._on_uninstall_clicked)
        btn_row.append(self.uninstall_btn)

        meta.append(btn_row)
        header.append(meta)
        root.append(header)

        # Screenshots horizontal strip
        if app.screenshots:
            sc_title = Gtk.Label(label="Screenshots")
            sc_title.set_xalign(0.0)
            sc_title.add_css_class("title-3")
            root.append(sc_title)

            sc_scroll = Gtk.ScrolledWindow()
            sc_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
            sc_scroll.set_min_content_height(210)
            sc_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            sc_scroll.set_child(sc_box)
            root.append(sc_scroll)

            for url in app.screenshots[:4]:
                pic = Gtk.Picture()
                pic.set_size_request(340, 195)
                pic.set_content_fit(Gtk.ContentFit.COVER)
                pic.add_css_class("card")
                sc_box.append(pic)
                self.backend.fetch_cached_media(
                    url, lambda path, p=pic: GLib.idle_add(self._set_pic, p, path)
                )

        # About section
        about_title = Gtk.Label(label="About this app")
        about_title.set_xalign(0.0)
        about_title.add_css_class("title-3")
        root.append(about_title)

        desc = Gtk.Label(label=app.description or app.summary)
        desc.set_xalign(0.0)
        desc.set_wrap(True)
        root.append(desc)

        self._refresh_buttons()

    @staticmethod
    def _set_pic(pic: Gtk.Picture, path: str | None) -> bool:
        if path and os.path.isfile(path):
            pic.set_filename(path)
        return False

    def _refresh_buttons(self) -> None:
        if self.app.installed:
            self.primary_btn.set_label("Open")
            self.uninstall_btn.set_visible(True)
        else:
            self.primary_btn.set_label(f"Install ({self.app.source.upper()})")
            self.uninstall_btn.set_visible(False)
        self.primary_btn.set_sensitive(True)
        self.uninstall_btn.set_sensitive(True)

    def _on_primary_clicked(self, _btn) -> None:
        if self.app.installed:
            self.backend.launch_app(self.app)
            return
        self.primary_btn.set_sensitive(False)
        self.progress_bar.set_visible(True)
        self.progress_bar.set_fraction(0.05)
        self.progress_bar.set_text("Preparing…")

        def on_prog(frac: float, text: str) -> None:
            GLib.idle_add(self._update_prog, frac, text)

        def on_done(ok: bool, msg: str) -> None:
            GLib.idle_add(self._finish_install, ok, msg)

        self.backend.install_app(self.app, on_prog, on_done)

    def _on_uninstall_clicked(self, _btn) -> None:
        self.uninstall_btn.set_sensitive(False)
        self.primary_btn.set_sensitive(False)

        def on_done(ok: bool, msg: str) -> None:
            GLib.idle_add(self._finish_install, ok, msg)

        self.backend.uninstall_app(self.app, on_done)

    def _update_prog(self, frac: float, text: str) -> bool:
        self.progress_bar.set_fraction(frac)
        self.progress_bar.set_text(text)
        return False

    def _finish_install(self, ok: bool, msg: str) -> bool:
        self.progress_bar.set_visible(not ok)
        if not ok:
            self.progress_bar.set_text(msg)
        self._refresh_buttons()
        self.on_changed()
        return False


class StoreWindow(Adw.ApplicationWindow):
    """Main Play Store Tablet MD3 window."""

    def __init__(self, app: Adw.Application, initial_app_id: str = "") -> None:
        super().__init__(application=app, title="Amelia Store")
        self.set_default_size(1120, 720)
        self.backend = StoreBackend()
        self.all_apps: list[AppEntry] = []
        self.nav_section = "apps"  # apps | games | updates | installed
        self.sub_tab = "For you"
        self.source_filter = "all"  # all | flatpak | apt
        self.search_query = ""
        self.initial_app_id = initial_app_id

        self.nav_view = Adw.NavigationView()
        self.set_content(self.nav_view)

        home_page = Adw.NavigationPage(title="Amelia Store")
        self.nav_view.push(home_page)

        outer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        home_page.set_child(outer)

        # 1. Left Navigation Rail (Play Store Tablet style)
        rail = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        rail.add_css_class("amelia-rail")
        outer.append(rail)

        brand_handle = Gtk.WindowHandle()
        brand_icon = Gtk.Image.new_from_icon_name("amelia-store")
        brand_icon.set_pixel_size(34)
        brand_icon.set_margin_top(6)
        brand_icon.set_margin_bottom(14)
        brand_handle.set_child(brand_icon)
        rail.append(brand_handle)

        self.rail_buttons: dict[str, Gtk.Button] = {}
        for key, label, icon_name in [
            ("apps", "Apps", "view-grid-symbolic"),
            ("games", "Games", "input-gaming-symbolic"),
            ("updates", "Updates", "view-refresh-symbolic"),
            ("installed", "Installed", "folder-download-symbolic"),
        ]:
            btn = self._make_rail_button(label, icon_name)
            btn.connect("clicked", self._on_rail_clicked, key)
            rail.append(btn)
            self.rail_buttons[key] = btn

        # 2. Main Right Content Area
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        right.set_hexpand(True)
        outer.append(right)

        # Top Draggable Header: Search Pill + Segmented Source Pills + Refresh + WindowControls
        top_handle = Gtk.WindowHandle()
        top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        top_bar.set_margin_top(12)
        top_bar.set_margin_bottom(8)
        top_bar.set_margin_start(16)
        top_bar.set_margin_end(16)
        top_handle.set_child(top_bar)
        right.append(top_handle)

        win_controls = Gtk.WindowControls(side=Gtk.PackType.END)
        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Search for apps & games")
        self.search_entry.set_size_request(280, -1)
        self.search_entry.set_max_width_chars(38)
        self.search_entry.add_css_class("amelia-search-pill")
        self.search_entry.connect("search-changed", self._on_search_changed)
        top_bar.append(self.search_entry)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        top_bar.append(spacer)

        src_group = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        src_group.add_css_class("linked")
        self.src_buttons: dict[str, Gtk.ToggleButton] = {}
        first_src_btn: Gtk.ToggleButton | None = None
        for key, label in [("all", "All"), ("flatpak", "Flatpak"), ("apt", "APT")]:
            tb = Gtk.ToggleButton(label=label)
            if first_src_btn is None:
                first_src_btn = tb
                tb.set_active(True)
            else:
                tb.set_group(first_src_btn)
            tb.connect("toggled", self._on_source_toggled, key)
            src_group.append(tb)
            self.src_buttons[key] = tb
        top_bar.append(src_group)

        refresh_btn = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        refresh_btn.set_tooltip_text("Refresh catalog")
        refresh_btn.connect("clicked", lambda _b: self._reload_catalog(force=True))
        top_bar.append(refresh_btn)
        top_bar.append(win_controls)

        # Sub-Tab Bar (For you / Popular / Productivity / Graphics / Dev)
        self.subtab_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self.subtab_box.set_margin_start(16)
        self.subtab_box.set_margin_end(16)
        right.append(self.subtab_box)

        self.subtab_buttons: dict[str, Gtk.Button] = {}
        for tab in ["For you", "Popular", "Productivity", "Media", "Developer"]:
            b = Gtk.Button(label=tab)
            b.add_css_class("flat")
            b.add_css_class("amelia-subtab")
            b.connect("clicked", self._on_subtab_clicked, tab)
            self.subtab_box.append(b)
            self.subtab_buttons[tab] = b

        sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        right.append(sep)

        # Scrollable feed
        self.feed_scroll = Gtk.ScrolledWindow()
        self.feed_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.feed_scroll.set_vexpand(True)
        right.append(self.feed_scroll)

        self.feed_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=22)
        self.feed_box.set_margin_top(16)
        self.feed_box.set_margin_bottom(28)
        self.feed_box.set_margin_start(20)
        self.feed_box.set_margin_end(20)
        self.feed_scroll.set_child(self.feed_box)

        self._update_nav_styles()
        self._reload_catalog()

    def _make_rail_button(self, label: str, icon_name: str) -> Gtk.Button:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        icon = Gtk.Image.new_from_icon_name(icon_name)
        icon.set_pixel_size(20)
        lbl = Gtk.Label(label=label)
        lbl.add_css_class("caption")
        box.append(icon)
        box.append(lbl)
        btn = Gtk.Button()
        btn.add_css_class("flat")
        btn.add_css_class("amelia-rail-btn")
        btn.set_child(box)
        return btn

    def _update_nav_styles(self) -> None:
        for k, btn in self.rail_buttons.items():
            if k == self.nav_section:
                btn.add_css_class("active")
            else:
                btn.remove_css_class("active")
        for t, btn in self.subtab_buttons.items():
            if t == self.sub_tab:
                btn.add_css_class("active")
            else:
                btn.remove_css_class("active")
        self.subtab_box.set_visible(self.nav_section in ("apps", "games") and not self.search_query)

    def _on_rail_clicked(self, _btn, key: str) -> None:
        self.nav_section = key
        self._update_nav_styles()
        self._render_feed()

    def _on_subtab_clicked(self, _btn, tab: str) -> None:
        self.sub_tab = tab
        self._update_nav_styles()
        self._render_feed()

    def _on_search_changed(self, entry: Gtk.SearchEntry) -> None:
        self.search_query = entry.get_text().strip().lower()
        self._update_nav_styles()
        self._render_feed()

    def _on_source_toggled(self, btn: Gtk.ToggleButton, key: str) -> None:
        if btn.get_active():
            self.source_filter = key
            self._render_feed()

    def _reload_catalog(self, force: bool = False) -> None:
        def worker() -> None:
            apps = self.backend.load_catalog(force_refresh=force)
            GLib.idle_add(self._on_catalog_loaded, apps)

        threading.Thread(target=worker, daemon=True).start()

    def _on_catalog_loaded(self, apps: list[AppEntry]) -> bool:
        self.all_apps = apps
        self._render_feed()
        if self.initial_app_id:
            target = next((a for a in apps if a.app_id == self.initial_app_id), None)
            self.initial_app_id = ""
            if target:
                self._open_detail(target)
        return False

    def _filtered_apps(self) -> list[AppEntry]:
        items = self.all_apps
        if self.source_filter != "all":
            items = [a for a in items if a.source == self.source_filter]
        if self.nav_section == "games":
            items = [a for a in items if a.is_game]
        elif self.nav_section == "installed":
            items = [a for a in items if a.installed]
        elif self.nav_section == "updates":
            items = [a for a in items if a.update_available]

        if self.search_query:
            q = self.search_query
            items = [
                a
                for a in items
                if q in a.name.lower() or q in a.summary.lower() or q in a.app_id.lower()
            ]
        elif self.nav_section in ("apps", "games") and self.sub_tab != "For you":
            cat_map = {
                "Popular": (),
                "Productivity": ("Office", "Utility", "TextEditor"),
                "Media": ("AudioVideo", "Graphics", "Player", "Recorder"),
                "Developer": ("Development", "IDE"),
            }
            wanted = cat_map.get(self.sub_tab, ())
            if wanted:
                items = [a for a in items if any(c in a.categories for c in wanted)]
        return items

    def _clear_feed(self) -> None:
        while child := self.feed_box.get_first_child():
            self.feed_box.remove(child)

    def _render_feed(self) -> None:
        self._clear_feed()
        items = self._filtered_apps()

        if not items:
            empty = Adw.StatusPage(
                title="Nothing here yet",
                description="Try another category, source filter, or search term.",
                icon_name="edit-find-symbolic",
            )
            self.feed_box.append(empty)
            return

        if self.search_query or self.nav_section in ("installed", "updates"):
            self._append_grid_section(
                f"Search results ({len(items)})"
                if self.search_query
                else f"{self.nav_section.title()} ({len(items)})",
                items[:120],
            )
            return

        if self.nav_section == "games":
            featured_games = [a for a in items if a.screenshots] or items
            self._append_banner_carousel("Featured Games", featured_games[:8])
            self._append_icon_carousel("Popular Games", items[:18])
            self._append_grid_section(f"All Games ({len(items)})", items[:90])
            return

        # Play Store Tablet MD3 home feed
        featured = [a for a in items if a.screenshots] or items
        self._append_banner_carousel("Suggested for you", featured[:8])

        essential = [a for a in items if not a.is_game and a.icon_url][:18] or [
            a for a in items if not a.is_game
        ][:18]
        if essential:
            self._append_icon_carousel("Essential Linux Apps", essential)

        media = [
            a for a in items if any(c in a.categories for c in ("AudioVideo", "Graphics"))
        ][:18]
        if media:
            self._append_icon_carousel("Creative & Media", media)

        office = [
            a for a in items if any(c in a.categories for c in ("Office", "Utility", "Development"))
        ][:18]
        if office:
            self._append_icon_carousel("Productivity & Dev", office)

        self._append_grid_section(f"Browse Catalog ({len(items)})", items[:90])

    def _append_banner_carousel(self, title: str, apps: list[AppEntry]) -> None:
        if not apps:
            return
        hdr = Gtk.Label(label=title)
        hdr.set_xalign(0.0)
        hdr.add_css_class("title-3")
        self.feed_box.append(hdr)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        scroll.set_child(row)
        self.feed_box.append(scroll)

        for app in apps:
            row.append(self._make_banner_card(app))

    def _make_banner_card(self, app: AppEntry) -> Gtk.Button:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.set_size_request(310, 230)
        card.add_css_class("amelia-banner-card")

        art = Gtk.Box()
        art.set_size_request(310, 166)
        art.add_css_class("amelia-banner-art")
        if app.screenshots:
            pic = Gtk.Picture()
            pic.set_size_request(310, 166)
            pic.set_content_fit(Gtk.ContentFit.COVER)
            art.append(pic)
            self.backend.fetch_cached_media(
                app.screenshots[0],
                lambda p, w=pic: GLib.idle_add(AppDetailPage._set_pic, w, p),
            )
        else:
            icon = _make_app_icon_widget(app, 64, self.backend)
            icon.set_hexpand(True)
            icon.set_vexpand(True)
            icon.set_halign(Gtk.Align.CENTER)
            icon.set_valign(Gtk.Align.CENTER)
            art.append(icon)
        card.append(art)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        footer.set_margin_start(10)
        footer.set_margin_end(10)
        footer.set_margin_bottom(10)
        footer.append(_make_app_icon_widget(app, 42, self.backend))

        txt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        txt.set_hexpand(True)
        name_lbl = Gtk.Label(label=app.name)
        name_lbl.set_xalign(0.0)
        name_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        name_lbl.add_css_class("heading")
        txt.append(name_lbl)

        sub_lbl = Gtk.Label(label=app.summary)
        sub_lbl.set_xalign(0.0)
        sub_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        sub_lbl.add_css_class("caption")
        sub_lbl.add_css_class("dim-label")
        txt.append(sub_lbl)
        footer.append(txt)

        badge = Gtk.Label(
            label="Installed" if app.installed else app.source.upper()
        )
        badge.add_css_class("amelia-source-pill")
        badge.set_valign(Gtk.Align.CENTER)
        footer.append(badge)
        card.append(footer)

        btn = Gtk.Button()
        btn.add_css_class("flat")
        btn.set_child(card)
        btn.connect("clicked", lambda _b, a=app: self._open_detail(a))
        return btn

    def _append_icon_carousel(self, title: str, apps: list[AppEntry]) -> None:
        hdr = Gtk.Label(label=title)
        hdr.set_xalign(0.0)
        hdr.add_css_class("title-3")
        self.feed_box.append(hdr)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        scroll.set_child(row)
        self.feed_box.append(scroll)

        for app in apps:
            row.append(self._make_icon_card(app))

    def _append_grid_section(self, title: str, apps: list[AppEntry]) -> None:
        hdr = Gtk.Label(label=title)
        hdr.set_xalign(0.0)
        hdr.add_css_class("title-3")
        self.feed_box.append(hdr)

        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_min_children_per_line(3)
        flow.set_max_children_per_line(7)
        flow.set_row_spacing(12)
        flow.set_column_spacing(12)
        self.feed_box.append(flow)

        for app in apps:
            flow.append(self._make_icon_card(app))

    def _make_icon_card(self, app: AppEntry) -> Gtk.Button:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_size_request(124, 152)
        box.add_css_class("amelia-app-card")

        tile = Gtk.Box()
        tile.add_css_class("amelia-icon-tile")
        tile.set_size_request(104, 104)
        tile.set_halign(Gtk.Align.CENTER)
        icon = _make_app_icon_widget(app, 68, self.backend)
        icon.set_hexpand(True)
        icon.set_vexpand(True)
        icon.set_halign(Gtk.Align.CENTER)
        icon.set_valign(Gtk.Align.CENTER)
        tile.append(icon)
        box.append(tile)

        name_lbl = Gtk.Label(label=app.name)
        name_lbl.set_xalign(0.0)
        name_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        name_lbl.set_max_width_chars(14)
        name_lbl.add_css_class("heading")
        box.append(name_lbl)

        meta_lbl = Gtk.Label(
            label="Installed" if app.installed else app.source.upper()
        )
        meta_lbl.set_xalign(0.0)
        meta_lbl.add_css_class("caption")
        meta_lbl.add_css_class("dim-label")
        box.append(meta_lbl)

        btn = Gtk.Button()
        btn.add_css_class("flat")
        btn.set_child(box)
        btn.connect("clicked", lambda _b, a=app: self._open_detail(a))
        return btn

    def _open_detail(self, app: AppEntry) -> None:
        page = AppDetailPage(app, self.backend, self._render_feed)
        self.nav_view.push(page)


class AmeliaStoreApp(Adw.Application):
    def __init__(self) -> None:
        super().__init__(
            application_id="org.amelia.Store",
            flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        self.initial_app_id = ""

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        provider = Gtk.CssProvider()
        provider.load_from_data(STORE_CSS)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

    def do_command_line(self, command_line) -> int:
        for arg in command_line.get_arguments()[1:]:
            if arg.startswith("--app="):
                self.initial_app_id = arg.split("=", 1)[1]
        self.activate()
        return 0

    def do_activate(self) -> None:
        win = self.get_active_window()
        if not win:
            win = StoreWindow(self, initial_app_id=self.initial_app_id)
        win.present()


def main() -> int:
    app = AmeliaStoreApp()
    return app.run(sys.argv)
