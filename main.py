"""
main.py - Entry point for LiveDesk.

    LiveDesk.exe                    normal launch (opens the window)
    LiveDesk.exe --tray             start hidden in the tray (what "start with
                                    Windows" uses) - wallpapers still restore
    LiveDesk.exe --quit-for-update  ask a running instance to really exit and
                                    wait up to ~8 s for it (installer.iss's
                                    PrepareToInstall runs this)

A second normal launch just tells the running instance to show its window
(named mutex + broadcast window message, same kit as Kevin's other tray apps).
"""
from __future__ import annotations

import ctypes
import logging
import os
import sys
import time

import storage
from theme import APP_ID, APP_NAME, APP_VERSION

MUTEX_NAME = f"Local\\{APP_ID}_SingleInstance"
_mutex_handle = None

# Chromium switches for web wallpapers. The important one is turning off
# native window occlusion: a window sitting behind the desktop icons looks
# "covered" to Chromium, which would otherwise throttle or stop drawing it.
CHROMIUM_FLAGS = " ".join([
    "--disable-features=CalculateNativeWinOcclusion",
    "--disable-backgrounding-occluded-windows",
    "--disable-background-timer-throttling",
    "--disable-renderer-backgrounding",
    "--autoplay-policy=no-user-gesture-required",
])


def _setup_logging():
    storage.DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        if storage.LOG_PATH.exists() and storage.LOG_PATH.stat().st_size > 2_000_000:
            storage.LOG_PATH.replace(storage.LOG_PATH.with_suffix(".old.log"))
        logging.basicConfig(filename=str(storage.LOG_PATH), level=logging.INFO, encoding="utf-8",
                            format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    except OSError:
        logging.basicConfig(level=logging.INFO)

    def excepthook(exc_type, exc_value, exc_tb):
        logging.critical("Uncaught exception", exc_info=(exc_type, exc_value, exc_tb))
        sys.__excepthook__(exc_type, exc_value, exc_tb)

    sys.excepthook = excepthook


def _acquire_single_instance():
    """Mutex handle if we're the only instance, False if another one owns it,
    None off-Windows (no check)."""
    if sys.platform != "win32":
        return None
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    handle = k32.CreateMutexW(None, False, MUTEX_NAME)
    if ctypes.get_last_error() == 183:          # ERROR_ALREADY_EXISTS
        k32.CloseHandle(ctypes.c_void_p(handle))
        return False
    return handle


def _release(handle):
    if handle and sys.platform == "win32":
        ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(handle))


def _cli_quit_for_update(timeout: float = 8.0) -> int:
    import winevents
    winevents.broadcast(winevents.MSG_QUIT)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        probe = _acquire_single_instance()
        if probe is not False:
            _release(probe)
            return 0
        time.sleep(0.25)
    return 1


def main() -> int:
    _setup_logging()
    args = [a.lower() for a in sys.argv[1:]]
    logging.info("Starting %s v%s %s", APP_NAME, APP_VERSION, args)

    if "--quit-for-update" in args:
        return _cli_quit_for_update()

    import security
    reason = security.detect_tampering()
    if reason:
        logging.critical("Tamper check triggered: %s", reason)
        security.show_tamper_warning(reason)
        return 1

    global _mutex_handle
    _mutex_handle = _acquire_single_instance()
    if _mutex_handle is False:
        import winevents
        winevents.broadcast(winevents.MSG_SHOW)
        logging.info("Already running - asked it to show itself.")
        return 0

    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", CHROMIUM_FLAGS)
    if sys.platform == "win32":
        try:   # own taskbar identity (icon/grouping) instead of python.exe's
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"{APP_ID}.App")
        except Exception:                                        # noqa: BLE001
            pass

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    import PySide6.QtWebEngineWidgets  # noqa: F401  (must load before QApplication)

    import webscheme
    webscheme.register_scheme()             # must happen before QApplication
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setQuitOnLastWindowClosed(False)

    import system
    from engine import WallpaperEngine
    from ui import MainWindow
    from winevents import WinEvents

    app.setWindowIcon(system.app_icon())
    cfg = storage.load_config()
    library = storage.Library()
    done = list(cfg.get("installed_samples") or [])
    if cfg.get("samples_installed") and not done:
        # v1.0/1.1 installed its 4 originals already
        done = ["aurora-clock", "neon-drift", "particle-field", "ripple-pond"]
    upd = library.update_builtins()
    if upd:
        logging.info("Updated built-in wallpapers: %s", upd)
    new = library.install_samples(done)
    if new:
        logging.info("Installed bundled wallpapers: %s", new)
    cfg["installed_samples"] = done + new
    storage.save_config(cfg)

    def save():
        try:
            storage.save_config(cfg)
        except OSError:
            logging.exception("saving config")

    events = WinEvents(app)
    engine = WallpaperEngine(cfg, library, events, save)
    win = MainWindow(cfg, library, engine, save)
    win.apply_theme()
    events.show_requested.connect(win.show_window)
    events.quit_requested.connect(win.quit_app)
    app.aboutToQuit.connect(lambda: engine.close_all(refresh=True))

    engine.apply_config()               # restore last session's wallpapers
    if "--tray" not in args:
        win.show()

    code = app.exec()
    events.close()
    _release(_mutex_handle)
    logging.info("Exited (%s)", code)
    return code


if __name__ == "__main__":
    sys.exit(main())
