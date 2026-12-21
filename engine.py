"""
engine.py - Runs the wallpapers.

Owns every WallpaperWindow, decides which wallpaper goes on which monitor
(from config), keeps them attached behind the desktop icons through Explorer
restarts and monitor changes, auto-pauses them when they can't be seen, and
routes desktop mouse input to interactive (web) wallpapers.

Arrangements (config "arrangement"):
    per        each monitor has its own wallpaper (config "assignments")
    duplicate  one wallpaper, a separate copy on every monitor
    span       one wallpaper stretched across the whole virtual desktop
"""
from __future__ import annotations

import logging
import os
from typing import Dict, List, Optional

from PySide6.QtCore import QObject, QTimer, Signal

import desktop
from desktop import Monitor
from players import WallpaperWindow
from storage import Library, WallpaperItem

log = logging.getLogger("engine")
SPAN_KEY = "__span__"


class WallpaperEngine(QObject):
    changed = Signal()             # windows opened/closed/paused - UI refreshes
    error = Signal(str)            # user-facing problem

    def __init__(self, cfg: dict, library: Library, events, save_config):
        super().__init__()
        self.cfg = cfg
        self.library = library
        self.events = events
        self._save = save_config
        self.host = desktop.DesktopHost()
        self.preview = True
        self.windows: Dict[str, WallpaperWindow] = {}
        self.monitors: List[Monitor] = []
        self.auto_paused: Dict[str, str] = {}      # key -> reason
        self.battery_paused = False
        self._pid = os.getpid()
        self._closed_any = False
        self.startup_error = ""
        self.previews = []                      # (wallpaper id, content) open in Preview windows
        try:
            import graphics
            from players import web_profile
            graphics.apply(web_profile(), cfg)
        except Exception:                       # noqa: BLE001 - never block startup on this
            log.exception("graphics settings")

        if desktop.IS_WINDOWS:
            self.preview = not self.host.setup()
            if self.preview:
                self.startup_error = ("Couldn't find the Windows desktop layer, so wallpapers will open "
                                      "in normal windows for now. Restarting LiveDesk usually fixes this.")
        self.monitors = desktop.get_monitors()
        self._log_monitors()
        self._migrate_assignment_keys()

        events.mouse_move.connect(lambda x, y: self._mouse("move", x, y))
        events.mouse_down.connect(lambda x, y: self._mouse("down", x, y))
        events.mouse_up.connect(lambda x, y: self._mouse("up", x, y))
        events.explorer_restarted.connect(lambda: QTimer.singleShot(1500, self.rebuild))
        events.display_changed.connect(self._display_changed_soon)

        self._display_timer = QTimer(self, singleShot=True, interval=1200)
        self._display_timer.timeout.connect(self.relayout)

        self._rules = QTimer(self, interval=1000)
        self._rules.timeout.connect(self._apply_playback_rules)
        self._rules.start()

        self._retry = QTimer(self, singleShot=True, interval=2000)
        self._retry.timeout.connect(self.rebuild)
        self._retries = 0
        self._pressed: Optional[str] = None       # window key that got the mouse-down

        self._watchdog = QTimer(self, interval=3000)
        self._watchdog.timeout.connect(self._check_host)
        if desktop.IS_WINDOWS:
            self._watchdog.start()

    # ------------------------------------------------------------ monitors ---
    def _log_monitors(self) -> None:
        log.info("Monitors: %s", [(m.name, m.rect, "primary" if m.primary else "", m.uid[-40:] if m.uid else "no id")
                                  for m in self.monitors])

    def _migrate_assignment_keys(self) -> None:
        r"""Before v1.4.3 assignments were keyed by Windows' \\.\DISPLAYn names,
        which Windows renumbers (after sleep, monitor wake, driver updates), so a
        wallpaper could jump to the other screen. Re-key any old entries to the
        monitor's stable id, matching on the name it has right now."""
        assigns = self.cfg.get("assignments") or {}
        moved = False
        for m in self.monitors:
            if m.uid and m.name in assigns and m.uid not in assigns:
                assigns[m.uid] = assigns.pop(m.name)
                moved = True
        if moved:
            log.info("Per-display wallpapers now remembered by monitor id")
            self._save()

    def monitor(self, key: Optional[str]) -> Optional["desktop.Monitor"]:
        return next((m for m in self.monitors if m.key == key), None) if key else None

    # ------------------------------------------------------------- queries ---
    def wallpaper_for(self, monitor_name: Optional[str]) -> Optional[WallpaperItem]:
        arr = self.cfg["arrangement"]
        if arr in ("duplicate", "span"):
            return self.library.get(self.cfg.get("shared_wallpaper"))
        return self.library.get(self.cfg["assignments"].get(monitor_name or ""))

    def is_user_paused(self) -> bool:
        return bool(self.cfg.get("paused_by_user"))

    # ------------------------------------------------------------- actions ---
    def set_wallpaper(self, wid: str, monitor_name: Optional[str]) -> None:
        """monitor_name None = every monitor (per arrangement) / the shared slot."""
        arr = self.cfg["arrangement"]
        if arr in ("duplicate", "span"):
            self.cfg["shared_wallpaper"] = wid
        elif monitor_name:
            self.cfg["assignments"][monitor_name] = wid
        else:
            for m in self.monitors:
                self.cfg["assignments"][m.key] = wid
        self._save()
        self.apply_config()

    def clear(self, monitor_name: Optional[str] = None) -> None:
        arr = self.cfg["arrangement"]
        if arr in ("duplicate", "span") or monitor_name is None:
            self.cfg["shared_wallpaper"] = None
            if monitor_name is None:
                self.cfg["assignments"] = {}
        else:
            self.cfg["assignments"].pop(monitor_name, None)
        self._save()
        self.apply_config()

    def forget_item(self, wid: str) -> None:
        """A wallpaper is being deleted from the library."""
        changed = False
        for k, v in list(self.cfg["assignments"].items()):
            if v == wid:
                del self.cfg["assignments"][k]
                changed = True
        if self.cfg.get("shared_wallpaper") == wid:
            self.cfg["shared_wallpaper"] = None
            changed = True
        if changed:
            self._save()
        for key, win in list(self.windows.items()):
            if win.item.id == wid:
                self._close(key)
        self._after_change()

    def set_user_paused(self, paused: bool) -> None:
        self.cfg["paused_by_user"] = paused
        self._save()
        self._apply_playback_rules()

    def apply_settings(self) -> None:
        """Scaling/volume changed."""
        for w in self.windows.values():
            w.apply_settings(self.cfg)
        self._apply_playback_rules()

    def reload_item(self, wid: str) -> None:
        for key, win in list(self.windows.items()):
            if win.item.id == wid:
                self._close(key)
        self.apply_config()
        for pid, c in self.previews:
            if pid == wid and hasattr(c, "view"):
                c.view.reload()

    def send_property(self, wid: str, name: str, value, ctl: dict) -> None:
        targets = [w.content for w in self.windows.values() if w.item.id == wid]
        targets += [c for (pid, c) in self.previews if pid == wid]
        for c in targets:
            if hasattr(c, "send_property"):
                c.send_property(name, value, ctl)

    def apply_graphics(self) -> None:
        """Settings > Graphics changed: update the injected script and reload
        every running web wallpaper so it takes effect."""
        import graphics
        from players import web_profile
        graphics.apply(web_profile(), self.cfg)
        for wid in {w.item.id for w in self.windows.values() if w.item.type in ("web", "url")}:
            self.reload_item(wid)
        for _pid, c in self.previews:
            if hasattr(c, "view"):
                c.view.reload()

    # ------------------------------------------------- building the windows ---
    def _targets(self) -> Dict[str, tuple]:
        """{window key: (item, rect)} the config currently asks for."""
        out = {}
        arr = self.cfg["arrangement"]
        if arr == "span":
            item = self.library.get(self.cfg.get("shared_wallpaper"))
            if item:
                out[SPAN_KEY] = (item, desktop.virtual_screen_rect())
        else:
            for m in self.monitors:
                item = self.wallpaper_for(m.key)
                if item:
                    out[m.key] = (item, m.rect)
        return out

    def apply_config(self) -> None:
        targets = self._targets()
        for key in list(self.windows):
            want = targets.get(key)
            win = self.windows[key]
            if not want or want[0].id != win.item.id:
                self._close(key)
            elif tuple(want[1]) != tuple(win.rect_px):
                win.rect_px = want[1]
                self._place(win)
        for key, (item, rect) in targets.items():
            if key not in self.windows:
                self._open(item, key, rect)
        self._after_change()

    def _open(self, item: WallpaperItem, key: str, rect) -> None:
        if not item.is_available():
            self.error.emit(f"\"{item.title}\" can't be found any more ({item.source}). "
                            "It may have been moved or deleted.")
            return
        try:
            win = WallpaperWindow(item, key, rect, self.cfg, preview=self.preview)
        except Exception as e:                                # noqa: BLE001
            log.exception("open wallpaper")
            self.error.emit(f"Couldn't start \"{item.title}\": {e}")
            return
        win.failed.connect(lambda msg, k=key, t=item.title: self._failed(k, t, msg))
        self.windows[key] = win
        self._place(win, first=True)
        log.info("Opened %s (%s) on %s", item.title, item.type, key)

    def _place(self, win: WallpaperWindow, first: bool = False) -> None:
        l, t, r, b = win.rect_px
        if self.preview:
            if first:
                win.resize(min(960, (r - l) // 2 or 960), min(540, (b - t) // 2 or 540))
                win.show()
            return
        if first:
            # Create the native window on the target monitor (so Qt binds the
            # right screen/DPI), then immediately re-parent it behind the icons.
            win.setGeometry(self._logical_rect(win.monitor_key))
            if self.host.raised:
                win.setWindowOpacity(0.999)   # makes Qt keep WS_EX_LAYERED (see DECISIONS D11)
            win.show()
            hwnd = int(win.winId())
            for delay in (300, 1500):
                QTimer.singleShot(delay, win, lambda w=win: self._recheck(w))
            if not self.host.attach(hwnd, win.rect_px):
                # WorkerW may have been recreated under us - find it again once.
                if not (self.host.setup() and self.host.attach(hwnd, win.rect_px)):
                    self.error.emit("Windows refused to place the wallpaper behind the desktop icons.")
        else:
            self.host.move(int(win.winId()), win.rect_px)

    def _recheck(self, win) -> None:
        if self.preview or win.monitor_key not in self.windows:
            return
        hwnd = int(win.winId())
        if not self.host.is_placed(hwnd, win.rect_px):
            log.info("Re-placing %s after first paint", win.monitor_key)
            self.host.move(hwnd, win.rect_px)

    def _logical_rect(self, key: str):
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QGuiApplication
        mon = next((m for m in self.monitors if m.key == key), None)
        scr = desktop.qscreen_for(mon, self.monitors) if mon else QGuiApplication.primaryScreen()
        g = scr.geometry()
        return QRect(g.x(), g.y(), g.width(), g.height())

    def _close(self, key: str) -> None:
        win = self.windows.pop(key, None)
        if win:
            win.shutdown()
            self._closed_any = True
        self.auto_paused.pop(key, None)

    def close_all(self, refresh: bool = True) -> None:
        for key in list(self.windows):
            self._close(key)
        if not refresh:
            self._closed_any = False
        self._after_change()

    def _failed(self, key: str, title: str, msg: str) -> None:
        log.error("Wallpaper %s failed: %s", title, msg)
        self._close(key)
        self.error.emit(f"\"{title}\" stopped: {msg}")
        self._after_change()

    def _after_change(self) -> None:
        if not self.windows and self._closed_any:
            self.host.refresh_desktop()          # repaint the normal Windows wallpaper
        self._closed_any = False
        self._update_input()
        self._apply_playback_rules()
        self.changed.emit()

    # ---------------------------------------------- shell / display changes ---
    def rebuild(self) -> None:
        """Explorer restarted: our windows died with the old WorkerW. The new
        desktop layer may not exist yet, so keep retrying for ~30 s rather
        than falling back to preview windows."""
        log.info("Rebuilding wallpapers (Explorer restarted / desktop layer lost)")
        self._retry.stop()
        for key in list(self.windows):
            self._close(key)
        self._closed_any = False
        if desktop.IS_WINDOWS:
            if not self.host.setup():
                self._retries += 1
                if self._retries <= 15:
                    log.info("Desktop layer not ready - retry %d", self._retries)
                    self._retry.start()
                else:
                    self.error.emit("Couldn't re-attach to the desktop after Explorer restarted. "
                                    "Exit and reopen LiveDesk.")
                self.changed.emit()
                return
            self.preview = False
        self._retries = 0
        self.monitors = desktop.get_monitors()
        self.apply_config()

    def _check_host(self) -> None:
        if self.preview or self._retry.isActive():
            return
        if self.windows and not self.host.is_valid():
            self.rebuild()
            return
        for w in self.windows.values():
            hwnd = int(w.winId())
            self.host.ensure_layered(hwnd)          # Qt may drop WS_EX_LAYERED (raised desktop)
            if not self.host.is_placed(hwnd, w.rect_px):
                log.info("Re-placing %s (window moved/resized by Qt)", w.monitor_key)
                self.host.move(hwnd, w.rect_px)

    def _display_changed_soon(self) -> None:
        self._display_timer.start()

    def relayout(self) -> None:
        self.monitors = desktop.get_monitors()
        self._log_monitors()
        self._migrate_assignment_keys()
        # The WorkerW is resized by Explorer; re-find it to be safe.
        if desktop.IS_WINDOWS and not self.host.is_valid():
            self.rebuild()
            return
        self.apply_config()

    # ------------------------------------------------------ playback rules ---
    def _apply_playback_rules(self) -> None:
        if not self.windows:
            return
        cfg = self.cfg
        covered = desktop.covered_monitors(self.monitors, self._pid,
                                           cfg.get("pause_on_maximized", True),
                                           cfg.get("pause_on_fullscreen", True))
        self.battery_paused = bool(cfg.get("pause_on_battery")) and desktop.on_battery()
        any_cov = bool(covered)
        all_cov = bool(self.monitors) and all(m.key in covered for m in self.monitors)
        new_auto = {}
        for key, win in self.windows.items():
            reason = None
            if self.is_user_paused():
                reason = "paused"
            elif self.battery_paused:
                reason = "on battery"
            elif key == SPAN_KEY:
                if all_cov or (cfg.get("pause_all_monitors") and any_cov):
                    reason = "covered"
            elif key in covered:
                reason = covered[key]
            elif cfg.get("pause_all_monitors") and any_cov:
                reason = "another monitor is busy"
            if reason:
                new_auto[key] = reason
            win.set_paused(bool(reason))
        if new_auto != self.auto_paused:
            self.auto_paused = new_auto
            self._update_input()
            self.changed.emit()

    # -------------------------------------------------------- mouse input ---
    def _update_input(self) -> None:
        want = (bool(self.cfg.get("interactive_input", True)) and not self.preview
                and any(self._wants_mouse(w) and not w.paused for w in self.windows.values()))
        self.events.set_raw_mouse(want)

    def _wants_mouse(self, win) -> bool:
        """Interactive content, and the user hasn't switched the mouse off for
        this wallpaper (card menu > React to mouse)."""
        item = self.library.get(win.item.id) or win.item
        return win.content.accepts_input() and item.mouse_input

    def set_mouse_input(self, wid: str, enabled: bool) -> None:
        self.library.set_mouse_input(wid, enabled)
        if not enabled:
            self._pressed = None
            # Reload so the page forgets the last pointer position (otherwise a
            # lens/gravity effect would stay frozen where the cursor last was).
            self.reload_item(wid)
        self._update_input()

    def _mouse(self, kind: str, x: int, y: int) -> None:
        # A drag that started on a wallpaper keeps going to it (moves + the
        # release) even if the pointer wanders over an app window.
        if self._pressed is not None:
            win = self.windows.get(self._pressed)
            if kind == "up":
                self._pressed = None
            if win is not None and kind != "down":
                win.forward_mouse(kind, x, y)
                return
        if not self.host.point_on_desktop(x, y):
            return
        for key, win in self.windows.items():
            l, t, r, b = win.rect_px
            if l <= x < r and t <= y < b:
                if not self._wants_mouse(win):
                    continue
                if kind == "down":
                    self._pressed = key
                win.forward_mouse(kind, x, y)
