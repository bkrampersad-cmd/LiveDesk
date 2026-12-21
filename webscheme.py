"""
webscheme.py - Serves local web wallpapers from  livedesk://<wallpaper id>/...
instead of file:///...

Why: many web wallpapers (Lively's included) are written for a small web
server. They use root paths like "/js/three.module.js", ES modules, and
fetch() for shaders or data. Chromium blocks all of that for file:// pages.
With this scheme each wallpaper folder is its own web root and origin, so it
behaves like a real site (and gets its own localStorage). Lively does the same
with WebView2's virtual-host mapping. See DECISIONS.md D13.

register_scheme() must run before QApplication is created.
"""
from __future__ import annotations

import logging
import mimetypes
from pathlib import Path
from typing import Dict

from PySide6.QtCore import QBuffer, QByteArray, QFile, QIODevice
from PySide6.QtWebEngineCore import (QWebEngineUrlRequestJob, QWebEngineUrlScheme,
                                     QWebEngineUrlSchemeHandler)

log = logging.getLogger("webscheme")
SCHEME = b"livedesk"

_EXTRA_TYPES = {
    ".js": "text/javascript", ".mjs": "text/javascript", ".json": "application/json",
    ".wasm": "application/wasm", ".glb": "model/gltf-binary", ".gltf": "model/gltf+json",
    ".frag": "text/plain", ".vert": "text/plain", ".glsl": "text/plain", ".hdr": "application/octet-stream",
    ".svg": "image/svg+xml", ".webp": "image/webp", ".woff": "font/woff", ".woff2": "font/woff2",
    ".ttf": "font/ttf", ".otf": "font/otf", ".mp3": "audio/mpeg", ".ogg": "audio/ogg",
    ".mp4": "video/mp4", ".webm": "video/webm", ".html": "text/html", ".htm": "text/html",
    ".css": "text/css",
}


def register_scheme() -> None:
    s = QWebEngineUrlScheme(SCHEME)
    s.setSyntax(QWebEngineUrlScheme.Syntax.Host)
    flags = (QWebEngineUrlScheme.Flag.SecureScheme | QWebEngineUrlScheme.Flag.LocalAccessAllowed
             | QWebEngineUrlScheme.Flag.CorsEnabled | QWebEngineUrlScheme.Flag.ContentSecurityPolicyIgnored)
    fetch_flag = getattr(QWebEngineUrlScheme.Flag, "FetchApiAllowed", None)   # Qt 6.6+
    if fetch_flag is not None:
        flags |= fetch_flag
    s.setFlags(flags)
    QWebEngineUrlScheme.registerScheme(s)


class WallpaperSchemeHandler(QWebEngineUrlSchemeHandler):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.roots: Dict[str, Path] = {}

    def add_root(self, host: str, folder: Path) -> str:
        host = host.lower()
        self.roots[host] = Path(folder).resolve()
        return host

    def requestStarted(self, job: QWebEngineUrlRequestJob) -> None:
        url = job.requestUrl()
        root = self.roots.get(url.host().lower())
        if root is None:
            job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound)
            return
        # Lively passes folder-dropdown values as "folder\\file", so treat backslashes as separators.
        rel = url.path().replace("\\", "/").lstrip("/") or "index.html"
        path = (root / rel).resolve()
        if path.is_dir():
            path = path / "index.html"
        try:
            path.relative_to(root)                       # never serve outside the wallpaper folder
        except ValueError:
            job.fail(QWebEngineUrlRequestJob.Error.RequestDenied)
            return
        if not path.is_file():
            job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound)
            return
        mime = _EXTRA_TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        try:
            big = path.stat().st_size > 4 * 1024 * 1024
        except OSError:
            job.fail(QWebEngineUrlRequestJob.Error.RequestFailed)
            return
        if big:
            # large media (a video inside a web wallpaper): stream it from disk
            # instead of loading the whole file into memory on the UI thread
            dev = QFile(str(path), job)                  # owned by the job, freed with it
            if not dev.open(QIODevice.ReadOnly):
                job.fail(QWebEngineUrlRequestJob.Error.RequestFailed)
                return
        else:
            try:
                data = path.read_bytes()
            except OSError:
                job.fail(QWebEngineUrlRequestJob.Error.RequestFailed)
                return
            dev = QBuffer(job)                           # owned by the job, freed with it
            dev.setData(QByteArray(data))
            dev.open(QIODevice.ReadOnly)
        job.reply(mime.encode(), dev)


_handler = None


def install(profile) -> WallpaperSchemeHandler:
    global _handler
    if _handler is None:
        _handler = WallpaperSchemeHandler()
        profile.installUrlSchemeHandler(SCHEME, _handler)
    return _handler
