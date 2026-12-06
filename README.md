# Amelia Store (`amelia-store`)

Standalone Material Design 3 (Play Store Tablet layout) App Store for **Amelia Shell**, built with GTK4 + Libadwaita, AppStream, Flatpak, and PackageKit (APT).

## Architecture

- **UI (`amelia_store/ui.py`)**: Play Store Tablet MD3 layout:
  - Left Navigation Rail (`Apps`, `Games`, `Updates`, `Installed`).
  - Top bar with pill `SearchEntry`, source filter dropdown (`All sources`, `Flatpak`, `APT`), and refresh button.
  - Horizontal sub-tab bar (`For you`, `Popular`, `Productivity`, `Media`, `Developer`).
  - 16:9 `Suggested for you` featured banner carousel + rounded-square `104x104` app icon carousels.
  - `Adw.NavigationPage` detail view with screenshots, summary, version/license metadata, and install/launch/remove controls.
- **Backend (`amelia_store/backend.py`)**:
  - Aggregates metadata from AppStream (`libappstream` / `AppStream` GI), Flatpak remotes, and APT via PackageKit (`PackageKitGlib` GI / `pkcon`).
  - Async media & icon caching under `~/.cache/amelia-shell/`.
- **Amelia Shell Integration**:
  - `~/.config/amelia-shell/installs.json`: Tracks active install/update progress (`pending`, `installing`, `ready`, `error`) so `amelia-shell` can show Promise App progress indicators and notifications.
  - `~/.cache/amelia-shell/store-index.json`: Exported catalog index for instant search results inside the Amelia Shell Launcher.
  - Supports `amelia-store --app=<app_id>` to open a specific app's detail page directly from the shell.

## License

`BSD-3-Clause`
