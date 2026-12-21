# LiveDesk: Developer Notes

Internal readme: architecture, how the desktop trick works, building, and the security model. User-facing docs are `README.md` and `User Manual.pdf`. Resuming work? Read `HANDOFF.md` first.

## Running from source

```bat
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python main.py            :: or: python main.py --tray
```

Off Windows (or if the desktop layer can't be found) the app runs in **preview mode**: wallpapers open as ordinary windows. Handy for UI work; the behind-the-icons part only exists on Windows.

`LIVEDESK_DATA_DIR=<folder>` points config + library somewhere else (tests, portable runs). `LIVEDESK_FORCE_CHECK=1` runs the tamper check from source.

## Architecture

```
main.py        entry: logging, CLI flags, tamper check, single-instance mutex,
               Chromium flags, builds everything and runs the Qt loop
theme.py       name/version/publisher, palette, fonts -> one Qt stylesheet
storage.py     paths, DEFAULT_CONFIG merge, atomic JSON, WallpaperItem,
               Library (add file / web folder / URL / Lively zip, samples)
desktop.py     ctypes Win32: WorkerW/Progman discovery + attach, monitors
               (physical px), "is something covering this monitor?", battery
winevents.py   hidden message window + native event filter: raw mouse input,
               TaskbarCreated, WM_DISPLAYCHANGE, show/quit broadcasts
players.py     WallpaperWindow + VideoContent / ImageContent / WebContent,
               Lively property API (load/save/apply)
engine.py      WallpaperEngine: which wallpaper on which monitor, open/close/
               re-place windows, playback rules timer, watchdog, mouse routing
thumbnails.py  background thumbnail queue (image, video frame, web grab)
graphics.py    Settings > Graphics: injected page script that scales
               devicePixelRatio (render quality) and caps requestAnimationFrame
ui.py          MainWindow (sidebar: Library / Settings / About / User Manual),
               cards (FlowLayout), Customize + Preview dialogs, tray, drag & drop,
               window geometry memory, VERSION_HISTORY
webscheme.py   livedesk://<id>/ scheme: each web wallpaper's folder is its web root
mediafeeds.py  audio spectrum (soundcard/WASAPI) + now-playing (PyWinRT) for Lively hooks
sysinfo.py     CPU/RAM/network for livelySystemInformation
system.py      run-at-login (HKCU Run), open in Explorer, app icon
security.py    tamper check + LICENSE_TEXT (Kevin's template)
samples/       27 built-in wallpapers (16 LiveDesk originals + 11 from the Lively collection, each
               with its own license file); copied into the library once each (config
               installed_samples) and upgraded in place when their "rev" goes up
```

Signal flow: `WinEvents` → `WallpaperEngine` (mouse, Explorer restart, display change) → `changed`/`error` signals → `MainWindow.refresh()` / banner.

## Putting a window behind the icons

1. `SendMessageTimeout(Progman, 0x052C, 0xD, 0x1)` makes Explorer create the separate wallpaper layer.
2. **Classic desktop:** `EnumWindows` → the top-level that owns `SHELLDLL_DefView` → the next `WorkerW` after it is the wallpaper layer. `SetParent(ourWindow, thatWorkerW)`.
3. **Raised desktop (Win 11 24H2+)**, detected by `Progman` having `WS_EX_NOREDIRECTIONBITMAP`: DefView and WorkerW are *children* of Progman. Ours becomes a `WS_CHILD | WS_EX_LAYERED` (alpha 255) child of Progman placed directly under DefView; WorkerW is pushed to the bottom.
4. Position: screen rect → parent client coords with `MapWindowPoints`, then `SetWindowPos`.
5. On exit (classic only): `SystemParametersInfo(SPI_SETDESKWALLPAPER, 0, NULL, SPIF_UPDATEINIFILE)` repaints the normal wallpaper. Skipped on the raised desktop, where it would recreate WorkerW.

Explorer restarting destroys WorkerW and our child windows with it. `TaskbarCreated` plus a 3-second watchdog (`DesktopHost.is_valid()`) trigger `engine.rebuild()`, which re-discovers the layer and reopens everything from config.

## Monitor identity

`desktop.get_monitors()` returns each monitor's GDI name (`\\.\DISPLAYn`) and a `uid`: its device-interface path from `EnumDisplayDevicesW(..., EDD_GET_DEVICE_INTERFACE_NAME)`. Windows renumbers the GDI names after sleep or monitor wake, so everything that must stick to a screen (per-display assignments, engine window keys, covered-monitor detection) uses `Monitor.key` (= uid, or the GDI name if no uid). Old configs are converted by `engine._migrate_assignment_keys()` (DECISIONS D22).

## Interactive input

Raw Input (`RIDEV_INPUTSINK`, mouse) is registered only while an un-paused web wallpaper exists. For each `WM_INPUT`: cursor position → `DesktopHost.point_on_desktop()` (root of `WindowFromPoint` is Progman/WorkerW) → the wallpaper window whose rect contains it → synthetic `QMouseEvent` sent to the `QWebEngineView`'s focus proxy (logical px = physical / devicePixelRatio). Left button (or right, if buttons are swapped) only; no wheel or keyboard yet.

## Graphics quality and Preview

`graphics.apply()` installs a `QWebEngineScript` (DocumentCreation, main world) on the shared wallpaper profile: it reports `devicePixelRatio × scale` so canvas/WebGL pages draw fewer pixels, and wraps `requestAnimationFrame` to enforce the frame cap. Changing either reloads running web wallpapers and previews. Built-in wallpapers all size their canvases from `devicePixelRatio`, so they all honour it (DECISIONS D20).

Preview (card ⋯ → Preview…) hosts the same player (`players.make_content`) in a normal window and registers it in `engine.previews`, so Customize and Graphics changes apply live (D21).

## Playback rules

Every second `engine._apply_playback_rules()` enumerates visible, un-cloaked, non-tool top-level windows from other processes. A maximized window, or one covering the whole monitor (fullscreen), marks its monitor as covered. Pause = user pause OR on battery (if enabled) OR covered (that monitor, or every monitor with "pause all"). Span mode pauses when every monitor is covered.

## Wallpaper item format

`library\<id>\livedesk.json`:

```json
{ "id": "3a7d520b19ff", "title": "Neon Drift", "type": "video",
  "source": "neon-drift.mp4", "is_absolute": false, "thumbnail": "thumbnail.png",
  "author": "LiveDesk", "description": "...", "added": "2026-10-05 16:33",
  "builtin": true, "lively_properties": false }
```

`type`: video | gif | picture | web | url. `source`: a path relative to the folder, an absolute path (`is_absolute`), or a URL. Customized property values are saved to `livedesk_properties.json` (same format as `LivelyProperties.json`); "Reset to defaults" deletes it.

## Building

1. `python gen_icon.py` (only after changing `logo.svg`)
2. `python generate_manual.py` → `User Manual.pdf`
3. `build_exe.bat` → `dist\LiveDesk\` (onedir)
4. `build_installer.bat` → `installer_output\LiveDesk Setup v<ver>.exe`

Window size, position and maximized state are saved (debounced) on every move/resize and on close, and restored on start; an off-screen saved position falls back to a centered default.

Release checklist: `theme.APP_VERSION`, `installer.iss` `MyAppVersion`, `ui.VERSION_HISTORY`, the HANDOFF version history and the manual's history all say the same version.

## Testing

There's no Windows in the build sandbox, so tests run Qt with `QT_QPA_PLATFORM=offscreen` (preview mode) plus Playwright/Chromium for the web wallpapers: every built-in must load with zero console errors, react to mouse and clicks, and accept every Customize property. The desktop-layer code (WorkerW/raised desktop, Raw Input, Explorer restart) can only be checked on a real PC — see the HANDOFF checklist.

## Security model

`security.py` is Kevin's standard tamper check, frozen builds only: debugger present, or launched by a known decompiler/debugger → full-screen non-dismissable warning (host + time) and exit. It isn't DRM, just a clear deterrent. Web wallpapers run in Chromium's sandbox with a dedicated profile (`%LOCALAPPDATA%\LiveDesk\webprofile`); local pages may read local files and remote URLs (Lively wallpapers rely on that), so only add web wallpapers you trust, just as you would with Lively.
