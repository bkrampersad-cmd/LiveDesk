"""
thumbnails.py - Makes the library preview images (thumbnail.png in each
wallpaper's folder), one at a time in the background:

    GIF / picture   first frame via QImageReader
    video           QMediaPlayer -> QVideoSink, frame at ~1 second in
    web / url       loads the page in an off-screen QWebEngineView, waits for
                    it to settle, then grabs it

Anything that fails or times out just gets no thumbnail - the library card
draws a placeholder instead, so this can never block or break the UI.
"""
from __future__ import annotations

import logging
from collections import deque
from typing import Optional

from PySide6.QtCore import QObject, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QImage, QImageReader

from storage import Library, WallpaperItem

log = logging.getLogger("thumbnails")
THUMB_SIZE = QSize(480, 270)
FILE_NAME = "thumbnail.png"


def _save(item: WallpaperItem, img: QImage) -> bool:
    if img.isNull():
        return False
    img = img.scaled(THUMB_SIZE, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    x = max(0, (img.width() - THUMB_SIZE.width()) // 2)
    y = max(0, (img.height() - THUMB_SIZE.height()) // 2)
    img = img.copy(x, y, THUMB_SIZE.width(), THUMB_SIZE.height())
    return img.save(str(item.folder_path / FILE_NAME), "PNG")


class ThumbnailService(QObject):
    done = Signal(str)                      # wallpaper id

    def __init__(self, library: Library):
        super().__init__()
        self.library = library
        self.queue: deque[str] = deque()
        self.busy = False
        self._player = None
        self._view = None
        self._timeout = QTimer(self, singleShot=True)
        self._timeout.timeout.connect(self._give_up)
        self._current: Optional[WallpaperItem] = None

    def request_missing(self) -> None:
        for item in self.library.sorted_items():
            if not item.thumbnail_path() and item.is_available():
                self.request(item.id)

    def request(self, wid: str) -> None:
        if wid not in self.queue:
            self.queue.append(wid)
        if not self.busy:
            QTimer.singleShot(0, self._next)

    # ------------------------------------------------------------------ ---
    def _next(self) -> None:
        if self.busy:
            return
        while self.queue:
            item = self.library.get(self.queue.popleft())
            if not item or not item.is_available():
                continue
            self.busy = True
            self._current = item
            try:
                if item.type in ("gif", "picture"):
                    reader = QImageReader(str(item.source_path()))
                    reader.setAutoTransform(True)
                    self._finish(_save(item, reader.read()))
                elif item.type == "video":
                    self._video(item)
                else:
                    self._web(item)
            except Exception:                                   # noqa: BLE001
                log.exception("thumbnail for %s", item.title)
                self._finish(False)
            return

    def _finish(self, ok: bool) -> None:
        self._timeout.stop()
        item = self._current
        self._current = None
        self._cleanup()
        if ok and item:
            self.library.set_thumbnail(item.id, FILE_NAME)
            self.done.emit(item.id)
        self.busy = False
        if self.queue:
            QTimer.singleShot(50, self._next)

    def _give_up(self) -> None:
        log.info("Thumbnail timed out for %s", self._current.title if self._current else "?")
        self._finish(False)

    def _cleanup(self) -> None:
        if self._player is not None:
            try:
                self._player.stop()
            except RuntimeError:
                pass
            self._player.deleteLater()
            self._player = None
        if self._view is not None:
            # stop any audio/system-info/track feeds the page subscribed to
            if hasattr(self._view, "shutdown"):
                try:
                    self._view.shutdown()
                except RuntimeError:
                    pass
            self._view.close()
            self._view.deleteLater()
            self._view = None

    # ---- video ----
    def _video(self, item: WallpaperItem) -> None:
        from PySide6.QtMultimedia import QMediaPlayer, QVideoSink

        player = QMediaPlayer(self)
        sink = QVideoSink(player)
        player.setVideoSink(sink)
        self._player = player
        state = {"seeked": False}

        def on_frame(frame):
            if not frame.isValid() or self._current is not item:
                return
            if not state["seeked"]:
                return
            sink.videoFrameChanged.disconnect(on_frame)
            img = frame.toImage()
            QTimer.singleShot(0, lambda: self._finish(_save(item, img)))

        def on_status(status):
            if status in (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia) \
                    and not state["seeked"]:
                state["seeked"] = True
                dur = player.duration()
                player.setPosition(min(1000, dur // 3) if dur > 0 else 0)
                player.play()
            elif status == QMediaPlayer.MediaStatus.InvalidMedia:
                QTimer.singleShot(0, lambda: self._finish(False))

        sink.videoFrameChanged.connect(on_frame)
        player.mediaStatusChanged.connect(on_status)
        player.setSource(QUrl.fromLocalFile(str(item.source_path())))
        self._timeout.start(8000)

    # ---- web ----
    def _web(self, item: WallpaperItem) -> None:
        from players import WebContent

        content = WebContent(item)
        content.set_volume(0, True)
        content.setAttribute(Qt.WA_DontShowOnScreen, True)
        content.resize(1280, 720)
        content.show()
        self._view = content

        def grab():
            if self._current is not item or self._view is None:
                return
            img = content.view.grab().toImage()
            self._finish(_save(item, img))

        content.loaded.connect(lambda: QTimer.singleShot(2500, grab))
        content.failed.connect(lambda _m: self._finish(False))
        self._timeout.start(15000)
