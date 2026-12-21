"""
players.py - The windows that actually draw a wallpaper.

One WallpaperWindow per monitor (or one spanning all monitors). Each hosts a
"content" widget for the wallpaper type:

    VideoContent    QMediaPlayer + QVideoWidget (Qt's FFmpeg backend: mp4/H.264,
                    HEVC, webm, mkv, mov...). Loops forever.
    ImageContent    animated GIFs (QMovie) and still pictures, painted with the
                    chosen scaling (fill / fit / stretch).
    WebContent      QWebEngineView (Chromium) for local HTML wallpapers and web
                    pages. These are the *interactive* ones: desktop mouse input
                    is forwarded to them by inputfwd.py. Supports Lively's
                    livelyPropertyListener API so Lively web wallpapers render
                    with their configured settings.

The window starts life as a frameless tool window; engine.py then hands its
HWND to desktop.DesktopHost.attach(), which re-parents it behind the icons.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QEvent, QPointF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QImageReader, QMouseEvent, QMovie, QPainter, QPixmap
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

import storage
from storage import WallpaperItem

log = logging.getLogger("players")

PROPS_FILE = "LivelyProperties.json"         # the wallpaper author's defaults
USER_PROPS_FILE = "livedesk_properties.json"  # user's customized values (same format)


# ------------------------------------------------------------ properties ---
def load_properties(item: WallpaperItem) -> dict:
    """The wallpaper's customizable properties: user's saved copy if present,
    otherwise the author's LivelyProperties.json. {} if it has none."""
    src = item.source_path()
    base = src.parent if src else item.folder_path
    author = {}
    for p in (base / PROPS_FILE, item.folder_path / PROPS_FILE):
        data = storage.read_json(p, lenient=True)
        if isinstance(data, dict) and data:
            author = data
            break
    saved = storage.read_json(item.folder_path / USER_PROPS_FILE, lenient=True)
    if not isinstance(saved, dict) or not saved:
        return author
    if not author:
        return saved
    # Labels, ranges and choices come from the wallpaper (so an updated wallpaper's
    # wording shows up); only the user's chosen values come from their saved copy.
    merged = {}
    for name, ctl in author.items():
        ctl = dict(ctl) if isinstance(ctl, dict) else ctl
        old = saved.get(name)
        if isinstance(ctl, dict) and isinstance(old, dict) and "value" in old \
                and (old.get("type") or "").lower() == (ctl.get("type") or "").lower():
            ctl["value"] = old["value"]
        merged[name] = ctl
    return merged


def save_properties(item: WallpaperItem, props: dict) -> None:
    storage.atomic_write_json(item.folder_path / USER_PROPS_FILE, props)


def reset_properties(item: WallpaperItem) -> None:
    try:
        (item.folder_path / USER_PROPS_FILE).unlink()
    except OSError:
        pass


def property_value(ctl: dict, root: Path):
    """Value passed to livelyPropertyListener for one control (Lively's rules)."""
    t = (ctl.get("type") or "").lower()
    if t in ("button", "label"):
        return None
    if t == "folderdropdown":
        folder, val = ctl.get("folder"), ctl.get("value")
        if not folder or not val:
            return None
        rel = f"{folder}\\{val}"
        return rel if (root / folder / val).exists() else None
    return ctl.get("value")


# -------------------------------------------------------------- contents ---
class _Content(QWidget):
    """Common interface every content type implements."""
    loaded = Signal()
    failed = Signal(str)

    def pause(self): ...
    def play(self): ...
    def set_volume(self, volume: int, mute: bool): ...
    def set_scaling(self, mode: str): ...
    def shutdown(self): ...
    def accepts_input(self) -> bool:
        return False


class VideoContent(_Content):
    def __init__(self, path: Path, scaling: str, parent=None):
        super().__init__(parent)
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        from PySide6.QtMultimediaWidgets import QVideoWidget

        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet("background: black;")
        self.video = QVideoWidget(self)
        self.video.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.video)

        self.audio = QAudioOutput(self)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video)
        self.player.setLoops(QMediaPlayer.Loops.Infinite)
        self.player.errorOccurred.connect(lambda _e, msg: self.failed.emit(msg or "Video error"))
        self.player.mediaStatusChanged.connect(self._status)
        self.set_scaling(scaling)
        self._want_play = True
        # Deferred so an immediate errorOccurred reaches the engine's handler.
        QTimer.singleShot(0, self, lambda: (self.player.setSource(QUrl.fromLocalFile(str(path))),
                                            self.player.play() if self._want_play else None))

    def _status(self, status):
        from PySide6.QtMultimedia import QMediaPlayer
        if status == QMediaPlayer.MediaStatus.LoadedMedia:
            self.loaded.emit()
        elif status == QMediaPlayer.MediaStatus.InvalidMedia:
            self.failed.emit("This video format couldn't be played.")

    def set_scaling(self, mode: str):
        aspect = {"fill": Qt.KeepAspectRatioByExpanding, "fit": Qt.KeepAspectRatio,
                  "stretch": Qt.IgnoreAspectRatio}.get(mode, Qt.KeepAspectRatioByExpanding)
        self.video.setAspectRatioMode(aspect)

    def pause(self):
        self._want_play = False
        self.player.pause()

    def play(self):
        self._want_play = True
        self.player.play()

    def set_volume(self, volume: int, mute: bool):
        self.audio.setVolume(max(0, min(100, volume)) / 100.0)
        self.audio.setMuted(mute)

    def shutdown(self):
        try:
            self.player.stop()
            self.player.setSource(QUrl())
        except RuntimeError:
            pass


class ImageContent(_Content):
    """Animated GIF (QMovie) or still picture, painted with fill/fit/stretch."""

    def __init__(self, path: Path, scaling: str, animated: bool, parent=None):
        super().__init__(parent)
        self.scaling = scaling
        self.movie: Optional[QMovie] = None
        self.pixmap: Optional[QPixmap] = None
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        if animated:
            self.movie = QMovie(str(path), parent=self)
            if not self.movie.isValid():
                QTimer.singleShot(0, self, lambda: self.failed.emit("This GIF couldn't be read."))
                self.movie = None
                return
            self.movie.setCacheMode(QMovie.CacheNone)
            self.movie.frameChanged.connect(lambda _n: self.update())
            self.movie.start()
        else:
            reader = QImageReader(str(path))
            reader.setAutoTransform(True)
            img = reader.read()
            if img.isNull():
                err = reader.errorString()
                QTimer.singleShot(0, self, lambda: self.failed.emit(f"Couldn't read image: {err}"))
                return
            self.pixmap = QPixmap.fromImage(img)
        QTimer.singleShot(0, self, self.loaded.emit)

    def _frame(self) -> Optional[QPixmap]:
        if self.movie:
            return self.movie.currentPixmap()
        return self.pixmap

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("black"))
        pm = self._frame()
        if pm is None or pm.isNull():
            return
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        w, h = self.width(), self.height()
        pw, ph = pm.width(), pm.height()
        if self.scaling == "stretch":
            p.drawPixmap(self.rect(), pm)
            return
        if self.scaling == "fit":
            s = min(w / pw, h / ph)
        else:  # fill
            s = max(w / pw, h / ph)
        dw, dh = pw * s, ph * s
        from PySide6.QtCore import QRectF
        p.drawPixmap(QRectF((w - dw) / 2, (h - dh) / 2, dw, dh), pm, QRectF(pm.rect()))

    def set_scaling(self, mode: str):
        self.scaling = mode
        self.update()

    def pause(self):
        if self.movie:
            self.movie.setPaused(True)

    def play(self):
        if self.movie:
            if self.movie.state() == QMovie.NotRunning:
                self.movie.start()
            else:
                self.movie.setPaused(False)

    def set_volume(self, volume: int, mute: bool):
        pass

    def shutdown(self):
        if self.movie:
            self.movie.stop()


_web_profile = None


def web_profile():
    """One persistent Chromium profile for all web wallpapers, so pages can
    keep localStorage/cookies between runs (several Lively wallpapers rely on
    that)."""
    global _web_profile
    if _web_profile is None:
        from PySide6.QtWebEngineCore import QWebEngineProfile
        _web_profile = QWebEngineProfile("LiveDeskWallpapers")
        root = storage.DATA_DIR / "webprofile"
        _web_profile.setPersistentStoragePath(str(root / "storage"))
        _web_profile.setCachePath(str(root / "cache"))
        import webscheme
        webscheme.install(_web_profile)
    return _web_profile


class WebContent(_Content):
    def __init__(self, item: WallpaperItem, parent=None):
        super().__init__(parent)
        from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
        from PySide6.QtWebEngineWidgets import QWebEngineView

        self.item = item
        self.view = QWebEngineView(self)
        self.page = QWebEnginePage(web_profile(), self.view)
        self.view.setPage(self.page)
        self.page.setBackgroundColor(QColor("black"))
        self.view.setContextMenuPolicy(Qt.NoContextMenu)
        s = self.page.settings()
        s.setAttribute(QWebEngineSettings.LocalContentCanAccessFileUrls, True)
        s.setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls, True)
        s.setAttribute(QWebEngineSettings.PlaybackRequiresUserGesture, False)
        s.setAttribute(QWebEngineSettings.ShowScrollBars, False)
        s.setAttribute(QWebEngineSettings.FocusOnNavigationEnabled, False)
        s.setAttribute(QWebEngineSettings.Accelerated2dCanvasEnabled, True)
        s.setAttribute(QWebEngineSettings.WebGLEnabled, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.view)

        self._feeds = {}
        self._still = QLabel(self)               # last frame, shown while paused
        self._still.setScaledContents(True)
        self._still.hide()

        self.view.loadFinished.connect(self._on_loaded)
        if item.type == "url":
            self.view.load(QUrl(item.source))
        else:
            # Served as livedesk://<id>/<entry> with the entry file's folder as
            # the web root (see webscheme.py).
            import webscheme
            src = item.source_path()
            host = webscheme.install(web_profile()).add_root(item.id, src.parent)
            self.view.load(QUrl(f"livedesk://{host}/{QUrl.toPercentEncoding(src.name).data().decode()}"))
        self._paused = False

    def accepts_input(self) -> bool:
        return True

    def input_target(self) -> QWidget:
        return self.view.focusProxy() or self.view

    def _on_loaded(self, ok: bool):
        if not ok:
            self.failed.emit("The page didn't load (check the file or your connection).")
            return
        self.apply_properties()
        # Lively's live-data APIs: only start a feed if the page defines its hook.
        self.page.runJavaScript(
            "[typeof livelySystemInformation, typeof livelyAudioListener, typeof livelyCurrentTrack]"
            ".map(function(t){return t === 'function' ? '1' : '0';}).join('')", 0, self._hooks_found)
        self.loaded.emit()

    def _hooks_found(self, found):
        found = str(found or "000")
        if len(found) != 3:
            return
        sysinfo, audio, track = (ch == "1" for ch in found)
        if sysinfo and not self._feeds.get("sys"):
            from sysinfo import SystemInfo
            f = SystemInfo.instance()
            f.updated.connect(self._on_sysinfo)
            f.subscribe()
            self._feeds["sys"] = (f, f.updated, self._on_sysinfo)
        if audio and not self._feeds.get("audio"):
            from mediafeeds import AudioFeed
            f = AudioFeed.instance()
            f.spectrum.connect(self._on_audio)
            f.subscribe()
            self._feeds["audio"] = (f, f.spectrum, self._on_audio)
        if track and not self._feeds.get("track"):
            from mediafeeds import TrackFeed
            f = TrackFeed.instance()
            f.track.connect(self._on_track)
            f.subscribe()
            self._feeds["track"] = (f, f.track, self._on_track)
            self._on_track(f.last)

    def _on_sysinfo(self, data: str):
        if not self._paused:
            self.call_lively("livelySystemInformation", data)

    def _on_audio(self, array_json: str):
        if not self._paused:      # Lively passes the array itself, not a string
            self.page.runJavaScript(f"try{{livelyAudioListener({array_json});}}catch(e){{}}")

    def _on_track(self, data: str):
        self.call_lively("livelyCurrentTrack", data)

    def call_lively(self, func: str, json_text: str, callback=None):
        """Calls one of Lively's page hooks (if the page defines it) with a
        JSON *string*, the way Lively does (pages JSON.parse() it)."""
        js = (f"(function(){{try{{if(typeof {func}==='function'){{{func}({json.dumps(json_text)});}}}}"
              "catch(e){console.error(e);}return true;})();")
        if callback:
            self.page.runJavaScript(js, 0, callback)
        else:
            self.page.runJavaScript(js)

    # ---- Lively property API ----
    def apply_properties(self, props: Optional[dict] = None):
        props = props if props is not None else load_properties(self.item)
        if not props:
            return
        src = self.item.source_path()
        root = src.parent if src else self.item.folder_path
        for name, ctl in props.items():
            # buttons are actions (refresh, reset...), not settings: only fire when clicked
            if isinstance(ctl, dict) and (ctl.get("type") or "").lower() not in ("button", "label"):
                self.send_property(name, property_value(ctl, root), ctl)

    def send_property(self, name: str, value, ctl: Optional[dict] = None):
        if ctl is not None and (ctl.get("type") or "").lower() == "button":
            value = True
        elif ctl is not None and (ctl.get("type") or "").lower() == "label":
            return
        js = ("(function(){try{if(typeof livelyPropertyListener==='function')"
              f"livelyPropertyListener({json.dumps(name)},{json.dumps(value)});}}catch(e){{console.error(e);}}}})();")
        self.page.runJavaScript(js)

    # ---- playback ----
    def pause(self):
        """Freeze the page completely (no JS, timers, animation frames or
        media). Chromium only allows that for a hidden page, so the current
        frame is shown as a still picture on top while it's hidden."""
        if self._paused:
            return
        self._paused = True
        # Tell Lively-style pages first, then freeze once that has run.
        self.call_lively("livelyWallpaperPlaybackChanged", json.dumps({"IsPaused": True}),
                         lambda _r: self._freeze())

    def _freeze(self):
        from PySide6.QtWebEngineCore import QWebEnginePage
        if not self._paused:
            return
        shot = self.view.grab()
        if not shot.isNull():
            self._still.setPixmap(shot)
            self._still.setGeometry(self.rect())
            self._still.show()
            self._still.raise_()
        self.page.setVisible(False)
        self.page.setLifecycleState(QWebEnginePage.LifecycleState.Frozen)

    def play(self):
        from PySide6.QtWebEngineCore import QWebEnginePage
        if not self._paused:
            return
        self._paused = False
        self.page.setLifecycleState(QWebEnginePage.LifecycleState.Active)
        self.page.setVisible(True)
        self.call_lively("livelyWallpaperPlaybackChanged", json.dumps({"IsPaused": False}))
        QTimer.singleShot(200, self._still, lambda: None if self._paused else self._still.hide())

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if hasattr(self, "_still"):
            self._still.setGeometry(self.rect())

    def set_volume(self, volume: int, mute: bool):
        self.page.setAudioMuted(mute or volume <= 0)

    def set_scaling(self, mode: str):
        pass

    def shutdown(self):
        for feed, signal, slot in self._feeds.values():
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
            feed.unsubscribe()
        self._feeds = {}
        try:
            self.view.stop()
            self.view.setPage(None)
            self.page.deleteLater()
        except RuntimeError:
            pass


def make_content(item: WallpaperItem, cfg: dict, parent=None) -> "_Content":
    """The right player for a wallpaper type (used by wallpaper windows and
    the Library's Preview window)."""
    if item.type == "video":
        c: _Content = VideoContent(item.source_path(), cfg.get("scaling", "fill"), parent)
    elif item.type in ("gif", "picture"):
        c = ImageContent(item.source_path(), cfg.get("scaling", "fill"), item.type == "gif", parent)
    else:
        c = WebContent(item, parent)
    c.set_volume(cfg.get("volume", 50), cfg.get("mute", True))
    return c


# ---------------------------------------------------------------- window ---
class WallpaperWindow(QWidget):
    """Top-level host for one wallpaper on one monitor (or the whole span)."""
    failed = Signal(str)

    def __init__(self, item: WallpaperItem, monitor_key: str, rect, cfg: dict, preview: bool = False):
        flags = Qt.Window
        if not preview:
            flags = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus
        super().__init__(None, flags)
        self.item = item
        self.monitor_key = monitor_key
        self.rect_px = rect
        self.preview = preview
        self.paused = False
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_NativeWindow, True)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet("background: black;")
        self.setWindowTitle(f"LiveDesk wallpaper - {item.title}")

        self.content: _Content = make_content(item, cfg, self)
        self.content.failed.connect(self.failed.emit)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.content)
        self.content.set_volume(cfg.get("volume", 50), cfg.get("mute", True))

    # ---- input forwarding (called by inputfwd) ----
    def forward_mouse(self, kind: str, sx: int, sy: int):
        """kind: move | down | up. (sx, sy) = screen position, physical px."""
        if self.paused or not self.content.accepts_input():
            return
        target = self.content.input_target()
        import desktop
        dpr = desktop.dpi_scale(int(self.winId())) if desktop.IS_WINDOWS else (self.devicePixelRatioF() or 1.0)
        local = QPointF((sx - self.rect_px[0]) / dpr, (sy - self.rect_px[1]) / dpr)
        glob = QPointF(sx / dpr, sy / dpr)
        if kind == "move":
            ev = QMouseEvent(QEvent.MouseMove, local, glob, Qt.NoButton, self._held, Qt.NoModifier)
        elif kind == "down":
            self._held = Qt.LeftButton
            ev = QMouseEvent(QEvent.MouseButtonPress, local, glob, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        else:
            self._held = Qt.NoButton
            ev = QMouseEvent(QEvent.MouseButtonRelease, local, glob, Qt.LeftButton, Qt.NoButton, Qt.NoModifier)
        from PySide6.QtWidgets import QApplication
        QApplication.sendEvent(target, ev)

    _held = Qt.NoButton

    def set_paused(self, paused: bool):
        if paused == self.paused:
            return
        self.paused = paused
        (self.content.pause if paused else self.content.play)()

    def apply_settings(self, cfg: dict):
        self.content.set_scaling(cfg.get("scaling", "fill"))
        self.content.set_volume(cfg.get("volume", 50), cfg.get("mute", True))

    def shutdown(self):
        self.content.shutdown()
        self.hide()
        self.deleteLater()
