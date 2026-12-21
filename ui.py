"""
ui.py - The LiveDesk control panel: sidebar navigation (Library / Settings /
About), the wallpaper library grid, the Customize dialog for wallpapers with
properties, and the system-tray icon.

Closing the window only hides it (when "close to tray" is on) - wallpapers
keep running. Exit from the tray menu is the real quit.
"""
from __future__ import annotations

import copy

import logging
from pathlib import Path
from typing import Callable, Dict, List, Optional

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QAction, QColor, QFont, QLinearGradient, QPainter, QPainterPath,
                           QPixmap)
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QColorDialog, QComboBox,
                               QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QGridLayout,
                               QHBoxLayout, QInputDialog, QLabel, QLayout, QLineEdit, QMainWindow,
                               QMenu, QMessageBox, QPushButton, QRadioButton, QScrollArea, QSizePolicy, QSlider,
                               QStackedWidget, QSystemTrayIcon, QTextBrowser, QVBoxLayout, QWidget)

import storage
import system
import theme
from engine import SPAN_KEY, WallpaperEngine
from players import load_properties, reset_properties, save_properties
from storage import TYPE_LABELS, Library, LibraryError, WallpaperItem
from thumbnails import ThumbnailService

log = logging.getLogger("ui")

# Newest first. Keep in sync with HANDOFF.md section 9 and the manual.
VERSION_HISTORY = [
    ("1.4.3", "2026-10-19", [
        "The Displays panel now lists each screen on its own line with the wallpaper on it, whether it's "
        "running or paused (and why), and its own Remove button. Pick a line to choose where your next "
        "click goes. This replaces the \"Show on\" drop-down and the single status/Remove for all screens.",
        "Fixed: a wallpaper could jump to the other screen after sleep or a monitor waking up. Windows "
        "sometimes renumbers its displays (DISPLAY1/2/3); LiveDesk now remembers each monitor by its own "
        "hardware ID instead. Your current setup carries over automatically.",
    ]),
    ("1.4.2", "2026-10-07", [
        "Library toolbar no longer squashes \"Displays\" and \"Show on\": the drop-downs size to their text, "
        "and on a narrow window the controls wrap onto a second row instead.",
        "Window position and size are saved as soon as you move or resize the window (not only on close), "
        "and LiveDesk now also remembers if you left it maximized. If the saved spot is on a monitor "
        "that's no longer connected, it opens centered on the main screen instead.",
        "Fixed: picking a color in Customize didn't save or apply it.",
        "Fixed: a music visualizer's thumbnail could leave audio capture running in the background; the "
        "visualizer could also stop receiving audio after switching wallpapers quickly.",
        "Fixed: wallpaper buttons (e.g. Sand Garden's \"Rake it smooth\", Live Sky's refresh) no longer fire "
        "by themselves every time the wallpaper loads.",
        "Sturdier: a malformed Lively wallpaper can no longer stop LiveDesk from opening; a locked or full "
        "disk no longer crashes it at start; large videos inside web wallpapers stream instead of loading "
        "all at once.",
        "Simpler README in the same style as LiveDesk's sister apps; developer notes brought up to date.",
        "American spelling throughout (color, center, visualizer). Customize now always shows each "
        "wallpaper's current labels, while keeping the values you chose.",
    ]),
    ("1.4.1", "2026-10-07", [
        "Fixed: after changing a setting and going back to the Library, only one wallpaper card showed "
        "(the rest were stacked behind it) until the window was resized.",
    ]),
    ("1.4.0", "2026-10-07", [
        "8 new interactive wallpapers: Aquarium (fish flee the mouse, click to feed them), Firefly Meadow "
        "(fireflies gather round the cursor like a lantern), Lava Lamp (the mouse is a heat lamp), Sand Garden "
        "(rake the sand, click to place a stone), Northern Lights (click for a corona burst), Fireworks (click to "
        "launch), Snow Globe (shake the mouse for a flurry) and Starfield Warp (steer, click for hyperspace).",
        "Preview: try any wallpaper in a window before using it (card menu → Preview…). The mouse and "
        "Customize work there just like on the desktop.",
        "Settings → Graphics: Render quality (100/75/50/35%) and a frame-rate limit (60/30/20 fps) for "
        "graphics cards that struggle. Applies to all web wallpapers straight away.",
        "The Hill renders at a lower resolution on high-DPI screens (it was the heaviest of the bundled ones).",
    ]),
    ("1.3.0", "2026-10-07", [
        "Display choice moved into the Library: \"Displays\" (each display has its own / same on every display / "
        "one stretched across all) sits next to \"Show on\", which only appears when each display has its own.",
        "Identify now works: it shows each display's number on that screen. LiveDesk also matches Windows' "
        "display list to the actual screens more reliably, which affected where new wallpapers first appeared.",
        "Fluids: click for a supernova, rings of color bursting outward (can be turned off in Customize).",
        "The Hill is now interactive: the hill swells and glows under your mouse, and a click sends a ripple "
        "through it. Its Customize panel works now too (its settings file has a comment that LiveDesk "
        "couldn't read).",
        "Triangles & Light: colorful again (its default colors were grays) and clicking leaves a colored "
        "light behind.",
        "Improved built-in wallpapers now update your existing copies automatically, keeping your settings for them.",
        "Wallpaper credits & licenses moved to the About page. User Manual button added to the sidebar.",
        "Settings > Reset: puts every setting back to default and restores any built-in wallpapers you removed.",
    ]),
    ("1.2.1", "2026-10-06", [
        "Fix: the wallpaper only covered part of the screen (top-left) and the mouse worked from the wrong "
        "display. A window-handle conversion error stopped LiveDesk from sizing and positioning the wallpaper "
        "after placing it behind the icons. Found on the first real Windows 11 run.",
        "LiveDesk now double-checks each wallpaper's position shortly after it starts and every few seconds, "
        "and fixes it if it has moved.",
        "New Identify button next to \"Set wallpaper on\" shows each display's number on that screen.",
    ]),
    ("1.2.0", "2026-10-06", [
        "19 wallpapers built in, so a new PC has a full library with no other app needed: 11 favorites from "
        "Lively Wallpaper's collection (Rain, Fluids, Living Room, Music TV, Music Tunnel, Medusae, The Hill, "
        "Triangles & Light, Periodic Table, Parallax, Simple System) plus new LiveDesk originals.",
        "New: Live Sky - the sky follows the real sun for your location and shows your actual weather "
        "(rain, snow, fog, storms); the mouse blows like wind.",
        "New: Ocean Waves (sweep the mouse to build waves that crash on the rocks), Code Rain and Galaxy.",
        "Audio-reactive wallpapers now react to whatever is playing on your PC, and music wallpapers show "
        "the current song (title, artist, album art).",
        "Web wallpapers are served from their own folder like a small website, so wallpapers that use "
        "modules, shaders or root paths (Living Room, Music TV, Music Tunnel) work.",
        "Each built-in wallpaper's credits and license: ⋯ → Credits & license.",
        "Per-wallpaper \"React to mouse\" switch (⋯ menu): turn it off and that wallpaper ignores the mouse "
        "and just plays on its own (e.g. Code Rain, Live Sky).",
        "Closing the window now asks whether to keep wallpapers running in the tray or exit (restoring your "
        "normal wallpaper), with Remember my choice. Change it any time in Settings > General > "
        "When I close this window.",
    ]),
    ("1.1.0", "2026-10-06", [
        "Import all wallpapers from an installed Lively Wallpaper (Store or regular install) in one step, "
        "including your customized Lively settings. Offered automatically on first run; also under "
        "Add wallpaper.",
        "Lively web-wallpaper APIs: livelySystemInformation (CPU, RAM, network) and "
        "livelyWallpaperPlaybackChanged (pause/resume) are now supported.",
    ]),
    ("1.0.0", "2026-10-05", [
        "First release: video, GIF, picture and interactive web wallpapers behind the desktop icons.",
        "Per-monitor, duplicate and span arrangements; fill / fit / stretch scaling.",
        "Auto-pause when an app is maximized or fullscreen, optional pause on battery.",
        "Desktop mouse input forwarded to web wallpapers (hover and click).",
        "Imports Lively Wallpaper .zip packages (video, GIF, picture, web and URL types) "
        "and their customizable properties.",
        "Tray icon, single instance, run at Windows startup, survives Explorer restarts.",
    ]),
]


# ============================================================ flow layout ===
class FlowLayout(QLayout):
    """Wrapping grid for the library cards (Qt's classic flow-layout example)."""

    def __init__(self, parent=None, spacing=14):
        super().__init__(parent)
        self._items = []
        self._spacing = spacing

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for it in self._items:
            size = size.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do_layout(self, rect, test):
        m = self.contentsMargins()
        x, y = rect.x() + m.left(), rect.y() + m.top()
        line_h = 0
        right = rect.right() - m.right()
        for it in self._items:
            if it.widget() is not None and it.widget().isHidden():
                continue
            w = it.sizeHint()
            nx = x + w.width() + self._spacing
            if nx - self._spacing > right and line_h > 0:
                x = rect.x() + m.left()
                y += line_h + self._spacing
                nx = x + w.width() + self._spacing
                line_h = 0
            if not test:
                it.setGeometry(QRect(QPoint(x, y), w))
            x = nx
            line_h = max(line_h, w.height())
        return y + line_h - rect.y() + m.bottom()


# ================================================================ helpers ===
def _label(text: str, obj: str = "", wrap: bool = False) -> QLabel:
    lab = QLabel(text)
    if obj:
        lab.setObjectName(obj)
    lab.setWordWrap(wrap)
    return lab


def placeholder_pixmap(item: WallpaperItem, w: int, h: int) -> QPixmap:
    """Gradient tile with the wallpaper type, for items with no thumbnail yet."""
    pm = QPixmap(w, h)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    g = QLinearGradient(0, 0, w, h)
    hue = (sum(map(ord, item.id)) * 37) % 360
    g.setColorAt(0, QColor.fromHsv(hue, 150, 120))
    g.setColorAt(1, QColor.fromHsv((hue + 60) % 360, 170, 70))
    p.fillRect(0, 0, w, h, g)
    p.setPen(QColor(255, 255, 255, 210))
    f = QFont(theme.FONT_FAMILY, 11, QFont.DemiBold)
    p.setFont(f)
    label = {"web": "Interactive web wallpaper", "url": "Web page", "video": "Video",
             "gif": "Animated GIF", "picture": "Picture"}.get(item.type, item.type)
    if not item.is_available():
        label = "File not found"
    p.drawText(QRect(0, 0, w, h), Qt.AlignCenter, label)
    p.end()
    return pm


def rounded(pm: QPixmap, radius: int) -> QPixmap:
    out = QPixmap(pm.size())
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(0, 0, pm.width(), pm.height(), radius, radius)
    p.setClipPath(path)
    p.drawPixmap(0, 0, pm)
    p.end()
    return out


# ================================================================== cards ===
class WallpaperCard(QFrame):
    clicked = Signal(str)
    menu_requested = Signal(str, QPoint)

    def __init__(self, item: WallpaperItem, active_on: List[str]):
        super().__init__()
        self.item = item
        self.setObjectName("Card")
        self.setProperty("active", "true" if active_on else "false")
        self.setFixedSize(theme.CARD_W, theme.CARD_H)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(item.description or item.title)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        self.thumb = QLabel()
        self.thumb.setFixedSize(theme.THUMB_W, theme.THUMB_H)
        self._set_thumb()
        lay.addWidget(self.thumb)

        badge = QLabel(TYPE_LABELS.get(item.type, item.type), self.thumb)
        badge.setObjectName("TypeBadge")
        badge.adjustSize()
        badge.move(6, 6)

        row = QHBoxLayout()
        row.setSpacing(6)
        title = QLabel(item.title)
        title.setStyleSheet("font-weight: 600;")
        title.setMinimumWidth(10)
        title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row.addWidget(title, 1)
        more = QPushButton("⋯")
        more.setFixedSize(28, 24)
        more.setToolTip("More options")
        more.setStyleSheet("padding: 0; font-size: 12pt;")
        more.clicked.connect(lambda: self.menu_requested.emit(item.id, more.mapToGlobal(QPoint(0, more.height()))))
        row.addWidget(more)
        lay.addLayout(row)

        sub = item.author or ("Sample" if item.builtin else "")
        status = ("Playing on " + ", ".join(active_on)) if active_on else sub
        if item.is_interactive and not item.mouse_input:
            status = (status + "  ·  " if status else "") + "mouse off"
        st = _label(status, "Faint")
        if active_on:
            st.setStyleSheet(f"color: {theme.ACCENT}; font-weight: 600;")
        lay.addWidget(st)

    def _set_thumb(self):
        tp = self.item.thumbnail_path()
        pm = QPixmap(str(tp)) if tp else QPixmap()
        w, h = theme.THUMB_W, theme.THUMB_H
        if pm.isNull():
            pm = placeholder_pixmap(self.item, w, h)
        else:
            pm = pm.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            pm = pm.copy((pm.width() - w) // 2, (pm.height() - h) // 2, w, h)
        self.thumb.setPixmap(rounded(pm, 8))

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self.clicked.emit(self.item.id)
        elif ev.button() == Qt.RightButton:
            self.menu_requested.emit(self.item.id, ev.globalPosition().toPoint())


# ============================================================ library page ===
class LibraryPage(QWidget):
    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 24, 28, 16)
        outer.setSpacing(12)

        head = QHBoxLayout()
        col = QVBoxLayout()
        col.addWidget(_label("Library", "H1"))
        col.addWidget(_label("Click a wallpaper to put it on your desktop. Web wallpapers react to your mouse.",
                             "Muted"))
        head.addLayout(col, 1)
        self.add_btn = QPushButton("+  Add wallpaper")
        self.add_btn.setObjectName("Primary")
        menu = QMenu(self)
        menu.addAction("Video, GIF or picture file…", win.add_files)
        menu.addAction("Web wallpaper folder (index.html)…", win.add_web_folder)
        menu.addAction("Web page address (URL)…", win.add_url)
        menu.addSeparator()
        menu.addAction("Import Lively Wallpaper .zip…", win.import_zip)
        menu.addAction("Import all wallpapers from Lively Wallpaper", win.import_lively_installed)
        self.add_btn.setMenu(menu)
        head.addWidget(self.add_btn, 0, Qt.AlignTop)
        outer.addLayout(head)

        # Displays panel: the arrangement + Identify + Pause on top, then one line
        # per display showing what's on it, whether it's running, and a Remove
        # button. In "each display has its own" mode the radio button on each line
        # picks which display the next wallpaper you click goes to.
        bar = QFrame()
        bar.setObjectName("Panel")
        bv = QVBoxLayout(bar)
        bv.setContentsMargins(14, 10, 14, 10)
        bv.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(10)
        top.addWidget(_label("Displays:"))
        self.mode = QComboBox()
        self.mode.addItem("Each display has its own", "per")
        self.mode.addItem("Same wallpaper on every display", "duplicate")
        self.mode.addItem("One wallpaper stretched across all", "span")
        self.mode.setToolTip("How wallpapers are shown when you have more than one screen")
        self.mode.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        top.addWidget(self.mode)
        self.ident_btn = QPushButton("Identify")
        self.ident_btn.setToolTip("Show each display's number on that screen for a few seconds")
        self.ident_btn.clicked.connect(self.identify_displays)
        top.addWidget(self.ident_btn)
        top.addStretch(1)
        self.pause_btn = QPushButton("Pause")
        self.pause_btn.setToolTip("Pause or resume every wallpaper")
        self.pause_btn.clicked.connect(lambda: win.toggle_pause())
        top.addWidget(self.pause_btn)
        bv.addLayout(top)
        self.rows_host = QWidget()
        self.rows = QGridLayout(self.rows_host)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setHorizontalSpacing(14)
        self.rows.setVerticalSpacing(4)
        self.rows.setColumnStretch(1, 1)
        bv.addWidget(self.rows_host)
        self.target_group = QButtonGroup(self)
        self.target_group.setExclusive(True)
        self._target = None                          # key the next click goes to (None = all)
        self._row_sig = None
        outer.addWidget(bar)

        self.banner = _label("", wrap=True)
        self.banner.setStyleSheet(f"background: {theme.DANGER}22; border: 1px solid {theme.DANGER}66; "
                                  "border-radius: 8px; padding: 8px 12px;")
        self.banner.hide()
        outer.addWidget(self.banner)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.grid_host = QWidget()
        self.flow = FlowLayout(self.grid_host)
        self.flow.setContentsMargins(0, 4, 0, 12)
        self.scroll.setWidget(self.grid_host)
        outer.addWidget(self.scroll, 1)

        self.empty = _label("Your library is empty. Use “Add wallpaper”, or drag a video, GIF, picture, "
                            "folder or Lively .zip onto this window.", "Muted", wrap=True)
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.hide()
        outer.addWidget(self.empty)

    def identify_displays(self):
        """Big display numbers on each screen (like Windows' Identify) so it's
        obvious which one 'Display 1' / 'Display 2' is."""
        import desktop
        for old in getattr(self, "_ident", []):
            old.close()
        self._ident = []
        mons = self.win.engine.monitors
        for m in mons:
            scr = desktop.qscreen_for(m, mons)
            if scr is None:
                continue
            g = scr.geometry()
            w = QLabel(f"{m.index + 1}")
            w.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
            w.setAttribute(Qt.WA_ShowWithoutActivating)
            w.setAlignment(Qt.AlignCenter)
            w.setStyleSheet(f"background: {theme.ACCENT}; color: white; font-size: 120pt; font-weight: 700;"
                            "border-radius: 24px;")
            w.resize(260, 260)
            w.setScreen(scr)
            w.move(g.x() + (g.width() - 260) // 2, g.y() + (g.height() - 260) // 2)
            w.show()
            w.raise_()
            self._ident.append(w)
        QTimer.singleShot(2500, lambda: [w.close() for w in self._ident])

    def show_banner(self, text: str):
        self.banner.setText(text)
        self.banner.setVisible(bool(text))
        if text:
            QTimer.singleShot(12000, lambda: self.banner.hide() if self.banner.text() == text else None)

    def target_key(self) -> Optional[str]:
        """Where the next wallpaper you click goes: a display key, or None for
        every display (and always None outside "each display has its own")."""
        eng = self.win.engine
        if eng.cfg["arrangement"] != "per" or len(eng.monitors) < 2:
            return None
        return self._target if eng.monitor(self._target) else None

    def _mode_changed(self, _i):
        mode = self.mode.currentData()
        if mode and mode != self.win.cfg.get("arrangement"):
            self.win.cfg["arrangement"] = mode
            self.win.arrangement_changed()

    def _status_text(self, key: str) -> str:
        eng = self.win.engine
        if key not in eng.windows:
            return "Not running"
        reason = eng.auto_paused.get(key)
        return {None: "Running", "paused": "Paused", "on battery": "Paused - on battery",
                "maximized": "Paused - an app is maximized", "fullscreen": "Paused - fullscreen app",
                "covered": "Paused - covered", "another monitor is busy": "Paused - other display is busy",
                }.get(reason, f"Paused - {reason}")

    def refresh_targets(self):
        eng = self.win.engine
        arr = eng.cfg["arrangement"]
        multi = len(eng.monitors) > 1
        self.mode.blockSignals(True)
        self.mode.setCurrentIndex(max(0, self.mode.findData(arr)))
        self.mode.blockSignals(False)
        self.mode.setEnabled(multi)
        self.ident_btn.setVisible(multi)
        picking = arr == "per" and multi
        # (label, key for status, key to clear, radio key or "" for no radio)
        lines = []
        if arr == "span":
            lines.append(("All displays (stretched)", SPAN_KEY, None, ""))
        else:
            for m in eng.monitors:
                lines.append((m.label(), m.key, m.key if arr == "per" else None, m.key if picking else ""))
        if picking:
            lines.append(("All displays", None, None, "*all*"))
        # rebuild the widgets only when the set of lines changes; otherwise just update text
        sig = (arr, tuple((t, k) for t, k, _c, _r in lines))
        if sig != self._row_sig:
            self._row_sig = sig
            while self.rows.count():
                it = self.rows.takeAt(0)
                if it.widget():
                    it.widget().deleteLater()
            for b in self.target_group.buttons():
                self.target_group.removeButton(b)
            self._row_widgets = []
            if self._target is not None and not eng.monitor(self._target):
                self._target = None
            if picking and self._target is None and not getattr(self, "_all_chosen", False):
                self._target = eng.monitors[0].key
            for r, (text, key, clear_key, radio) in enumerate(lines):
                if radio:
                    w = QRadioButton(text)
                    w.setToolTip("Click a wallpaper below to put it on this display" if radio != "*all*"
                                 else "Click a wallpaper below to put it on every display")
                    self.target_group.addButton(w)
                    w.setChecked((radio == "*all*" and self._target is None) or radio == self._target)
                    w.toggled.connect(lambda on, rk=radio: on and self._pick_target(rk))
                else:
                    w = _label(text)
                self.rows.addWidget(w, r, 0)
                name = QLabel()
                name.setObjectName("RowName")
                name.setTextFormat(Qt.PlainText)
                name.setMinimumWidth(80)
                name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)   # long names elide, never stretch the bar
                status = _label("", "Muted")
                rm = QPushButton("Remove all" if radio == "*all*" or arr == "duplicate" else "Remove")
                rm.setObjectName("Danger")
                if radio == "*all*":
                    rm.setToolTip("Remove the wallpaper from every display")
                elif arr == "duplicate":
                    rm.setToolTip("Remove the wallpaper from every display")
                else:
                    rm.setToolTip("Remove this display's wallpaper (your normal Windows wallpaper shows there)")
                rm.clicked.connect(lambda _c=False, ck=clear_key: eng.clear(ck))
                self.rows.addWidget(name, r, 1)
                self.rows.addWidget(status, r, 2)
                self.rows.addWidget(rm, r, 3)
                self._row_widgets.append((key, radio, name, status, rm))
        # fill in names and status
        for key, radio, name, status, rm in self._row_widgets:
            if radio == "*all*":
                name.setText("")
                status.setText("")
                rm.setEnabled(bool(eng.windows))
                continue
            item = eng.wallpaper_for(key) if key != SPAN_KEY else eng.library.get(eng.cfg.get("shared_wallpaper"))
            name.setText(item.title if item else "No wallpaper")
            want = "RowName" if item else "Muted"
            if name.objectName() != want:                 # re-style: bold title / muted placeholder
                name.setObjectName(want)
                name.style().unpolish(name)
                name.style().polish(name)
            name.setToolTip(item.title if item else "")
            status.setText(self._status_text(key) if item else "")
            rm.setEnabled(bool(item))
        self.rows_host.setVisible(bool(self._row_widgets))

    def _pick_target(self, radio_key: str):
        self._all_chosen = radio_key == "*all*"
        self._target = None if self._all_chosen else radio_key

    def _relayout(self):
        """Places the cards again. Cards rebuilt while this page was hidden
        (e.g. a setting changed on the Settings page) otherwise all sit at the
        top-left until the window is resized."""
        self.flow.invalidate()
        self.flow.setGeometry(self.grid_host.rect())
        self.grid_host.updateGeometry()

    def showEvent(self, ev):
        super().showEvent(ev)
        QTimer.singleShot(0, self._relayout)

    def refresh(self):
        eng = self.win.engine
        self.refresh_targets()
        # who's playing where
        names = {m.key: f"Display {m.index + 1}" for m in eng.monitors}
        active: Dict[str, List[str]] = {}
        for key, w in eng.windows.items():
            active.setdefault(w.item.id, []).append("all displays" if key == SPAN_KEY else names.get(key, key))
        if eng.cfg["arrangement"] == "duplicate":
            active = {k: ["all displays"] for k in active}

        while self.flow.count():
            it = self.flow.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        items = self.win.library.sorted_items()
        for item in items:
            card = WallpaperCard(item, active.get(item.id, []))
            card.clicked.connect(self.win.apply_item)
            card.menu_requested.connect(self.win.item_menu)
            self.flow.addWidget(card)
        self.empty.setVisible(not items)
        self.scroll.setVisible(bool(items))
        if self.isVisible():
            QTimer.singleShot(0, self._relayout)

        self.pause_btn.setText("Resume" if eng.is_user_paused() else "Pause")
        self.pause_btn.setEnabled(bool(eng.windows) or eng.is_user_paused())


# =========================================================== settings page ===
class SettingsPage(QWidget):
    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        cfg = win.cfg
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        host = QWidget()
        scroll.setWidget(host)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        lay = QVBoxLayout(host)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(14)
        lay.addWidget(_label("Settings", "H1"))

        def panel(title: str, note: str = "") -> QFormLayout:
            box = QFrame()
            box.setObjectName("Panel")
            v = QVBoxLayout(box)
            v.setContentsMargins(18, 14, 18, 16)
            v.addWidget(_label(title, "H2"))
            if note:
                v.addWidget(_label(note, "Muted", wrap=True))
            form = QFormLayout()
            form.setHorizontalSpacing(18)
            form.setVerticalSpacing(10)
            v.addLayout(form)
            lay.addWidget(box)
            return form

        def combo(key: str, options: List[tuple], on_change: Callable[[], None]) -> QComboBox:
            c = QComboBox()
            for label, val in options:
                c.addItem(label, val)
            c.setCurrentIndex(max(0, c.findData(cfg.get(key))))
            c.currentIndexChanged.connect(lambda _i: (cfg.__setitem__(key, c.currentData()), win.save(),
                                                      on_change()))
            return c

        def check(key: str, text: str, on_change: Callable[[], None] = lambda: None) -> QCheckBox:
            cb = QCheckBox(text)
            cb.setChecked(bool(cfg.get(key)))
            cb.toggled.connect(lambda v: (cfg.__setitem__(key, v), win.save(), on_change()))
            return cb

        f = panel("Wallpaper")
        f.addRow("Scaling", combo("scaling", [
            ("Fill (crop to cover the screen)", "fill"),
            ("Fit (show all, black bars)", "fit"),
            ("Stretch", "stretch")], win.engine.apply_settings))

        audio = QHBoxLayout()
        self.vol = QSlider(Qt.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setValue(int(cfg.get("volume", 50)))
        self.vol.setFixedWidth(200)
        self.vol.valueChanged.connect(lambda v: (cfg.__setitem__("volume", v), win.save(),
                                                 win.engine.apply_settings()))
        audio.addWidget(self.vol)
        audio.addWidget(check("mute", "Mute", win.engine.apply_settings))
        audio.addStretch(1)
        f.addRow("Wallpaper sound", audio)

        import graphics
        f = panel("Graphics", "If wallpapers stutter or your graphics card runs hot or loud, lower these. "
                              "Interactive and animated wallpapers draw fewer pixels or fewer frames; they look "
                              "a little softer or smoother-slower but use much less of the graphics card. "
                              "Videos aren't affected (they're already light).")
        f.addRow("Render quality", combo("graphics_scale", graphics.QUALITY_CHOICES, win.engine.apply_graphics))
        f.addRow("Frame-rate limit", combo("fps_limit", graphics.FPS_CHOICES, win.engine.apply_graphics))

        f = panel("Performance", "Paused wallpapers use almost no CPU or GPU. They resume as soon "
                                 "as the desktop is visible again.")
        f.addRow(check("pause_on_maximized", "Pause when an app is maximized", win.engine._apply_playback_rules))
        f.addRow(check("pause_on_fullscreen", "Pause when a fullscreen app or game is running",
                       win.engine._apply_playback_rules))
        f.addRow(check("pause_all_monitors", "Pause every display, not just the covered one",
                       win.engine._apply_playback_rules))
        f.addRow(check("pause_on_battery", "Pause while running on battery", win.engine._apply_playback_rules))

        f = panel("Interactive wallpapers", "Web wallpapers can respond to your mouse on the desktop "
                                            "(hover effects, clicks). Clicks still reach your desktop icons too.")
        f.addRow(check("interactive_input", "Send desktop mouse movement and clicks to web wallpapers",
                       win.engine._update_input))

        f = panel("General")
        f.addRow("Appearance", combo("appearance", [("Dark", "dark"), ("Light", "light"),
                                                    ("Match Windows", "system")], win.apply_theme))
        self.startup = QCheckBox("Start LiveDesk when I sign in to Windows (restores your wallpapers)")
        self.startup.setChecked(system.startup_enabled() or bool(cfg.get("run_at_startup")))
        self.startup.toggled.connect(self._startup)
        f.addRow(self.startup)
        self.close_combo = combo("close_action", [
            ("Ask me each time", "ask"),
            ("Keep wallpapers running in the tray", "tray"),
            ("Exit LiveDesk (wallpapers stop, normal wallpaper returns)", "exit")], lambda: None)
        f.addRow("When I close this window", self.close_combo)
        f.addRow(check("copy_into_library", "Copy added video/GIF/picture files into the library folder "
                                            "(otherwise LiveDesk links to them where they are)"))
        row = QHBoxLayout()
        b1 = QPushButton("Open library folder")
        b1.clicked.connect(lambda: system.open_path(storage.LIBRARY_DIR))
        b2 = QPushButton("Open log file")
        b2.clicked.connect(lambda: system.open_file(storage.LOG_PATH) if storage.LOG_PATH.exists() else None)
        row.addWidget(b1)
        row.addWidget(b2)
        row.addStretch(1)
        f.addRow(row)

        f = panel("Reset", "Puts every setting back to how LiveDesk came, brings back any built-in wallpapers "
                           "you removed, and clears their customizations. Wallpapers you added yourself are kept.")
        rb = QPushButton("Reset LiveDesk to defaults…")
        rb.setObjectName("Danger")
        rb.clicked.connect(win.reset_to_defaults)
        rrow = QHBoxLayout()
        rrow.addWidget(rb)
        rrow.addStretch(1)
        f.addRow(rrow)
        lay.addStretch(1)

    def _startup(self, on: bool):
        self.win.cfg["run_at_startup"] = on
        self.win.save()
        if not system.set_startup(on) and on:
            self.win.toast("Couldn't change the Windows startup setting.")


# ============================================================== about page ===
class AboutPage(QWidget):
    def __init__(self, win: "MainWindow"):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(10)
        head = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(system.app_icon().pixmap(64, 64))
        head.addWidget(logo)
        col = QVBoxLayout()
        col.addWidget(_label(theme.APP_NAME, "H1"))
        col.addWidget(_label(f"Version {theme.APP_VERSION}  ·  © 2026 {theme.ORG_NAME}", "Muted"))
        head.addLayout(col, 1)
        lay.addLayout(head)
        lay.addWidget(_label("Live and interactive wallpapers for Windows: videos, animated GIFs, pictures "
                             "and web pages that run behind your desktop icons. Web wallpapers react to "
                             "your mouse. Compatible with Lively Wallpaper's video, GIF, picture and web "
                             "wallpaper packages.", wrap=True))
        lay.addSpacing(6)
        lay.addWidget(_label("Version history", "H2"))
        hist = QTextBrowser()
        html = []
        for ver, date, notes in VERSION_HISTORY:
            html.append(f"<p><b>v{ver}</b> &nbsp;<span style='color:gray'>{date}</span></p><ul>")
            html += [f"<li>{n}</li>" for n in notes]
            html.append("</ul>")
        hist.setHtml("".join(html))
        lay.addWidget(hist, 3)
        lay.addWidget(_label("Wallpaper credits & licenses", "H2"))
        cred = QTextBrowser()
        cred.setOpenExternalLinks(True)
        cred.setHtml(credits_html())
        lay.addWidget(cred, 2)
        row = QHBoxLayout()
        lic = QPushButton("LiveDesk license")
        lic.clicked.connect(win.show_license)
        row.addWidget(lic)
        row.addStretch(1)
        lay.addLayout(row)


def credits_html() -> str:
    """Credits for the built-in wallpapers, read from the bundled samples so
    they show even if a wallpaper was removed from the library."""
    rows_third, rows_own = [], []
    samples = storage.resource_dir() / "samples"
    for d in sorted(samples.iterdir()) if samples.is_dir() else []:
        meta = storage.read_json(d / "livedesk.json", {}) or {}
        title = meta.get("title") or d.name
        if meta.get("license"):
            link = f' &nbsp;<a href="{meta["url"]}">{meta["url"]}</a>' if meta.get("url") else ""
            rows_third.append(f"<li><b>{title}</b> by {meta.get('author') or 'unknown'}<br>"
                              f"<span style='color:gray'>{meta['license']}</span>{link}</li>")
        else:
            rows_own.append(title)
    html = ""
    if rows_third:
        html += ("<p>From the Lively Wallpaper collection. These are not covered by LiveDesk's license; each "
                 "keeps its own license (full text in the wallpaper's folder).</p><ul>" + "".join(rows_third) + "</ul>")
    if rows_own:
        html += "<p>Original LiveDesk wallpapers: " + ", ".join(rows_own) + ".</p>"
    html += ("<p>Live Sky weather data: <a href='https://open-meteo.com'>Open-Meteo.com</a> (CC BY 4.0). "
             "Location lookup: <a href='https://www.geojs.io'>GeoJS</a>.</p>")
    return html


# ========================================================== preview window ===
class PreviewDialog(QDialog):
    """Try a wallpaper in a normal window before putting it on the desktop.
    The mouse works exactly as it will on the desktop, and Customize changes
    show up live."""

    def __init__(self, win: "MainWindow", item: WallpaperItem):
        super().__init__(win, Qt.Window)
        from players import make_content
        self.win, self.item = win, item
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setWindowTitle(f"Preview - {item.title}")
        self.resize(1024, 640)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.content = make_content(item, win.cfg, self)
        self.content.setMinimumSize(320, 180)
        self.content.failed.connect(lambda msg: self.hint.setText(f"Couldn't play this wallpaper: {msg}"))
        lay.addWidget(self.content, 1)
        bar = QFrame()
        bar.setObjectName("Panel")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(14, 8, 14, 8)
        tip = ("Move the mouse and click - this is how it behaves on your desktop."
               if item.is_interactive else "This is how it will look on your desktop.")
        self.hint = _label(tip, "Muted")
        bl.addWidget(self.hint, 1)
        if item.type == "web" and load_properties(item):
            cz = QPushButton("Customize…")
            cz.clicked.connect(lambda: CustomizeDialog(self.win, item, self).exec())
            bl.addWidget(cz)
        use = QPushButton("Use as wallpaper")
        use.setObjectName("Primary")
        use.clicked.connect(self._use)
        bl.addWidget(use)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        bl.addWidget(close)
        lay.addWidget(bar)
        win.engine.previews.append((item.id, self.content))

    def _use(self):
        self.win.apply_item(self.item.id)
        self.close()

    def closeEvent(self, ev):
        try:
            self.win.engine.previews.remove((self.item.id, self.content))
        except ValueError:
            pass
        self.content.shutdown()
        super().closeEvent(ev)


# ======================================================== customize dialog ===
class CustomizeDialog(QDialog):
    """Edits a web wallpaper's LivelyProperties.json values, applying each
    change live to the running wallpaper."""

    def __init__(self, win: "MainWindow", item: WallpaperItem, parent=None):
        super().__init__(parent or win)
        self.win, self.item = win, item
        self.setWindowTitle(f"Customize - {item.title}")
        self.setMinimumWidth(460)
        self.props = load_properties(item)
        src = item.source_path()
        self.root = src.parent if src else item.folder_path
        lay = QVBoxLayout(self)
        form = QFormLayout()
        form.setVerticalSpacing(10)
        for name, ctl in self.props.items():
            if isinstance(ctl, dict):
                w = self._control(name, ctl)
                if w is not None:
                    text = ctl.get("text") or name
                    if (ctl.get("type") or "").lower() in ("checkbox", "button", "label"):
                        form.addRow(w)
                    else:
                        form.addRow(text, w)
        lay.addLayout(form)
        btns = QDialogButtonBox()
        reset = btns.addButton("Reset to defaults", QDialogButtonBox.ResetRole)
        reset.clicked.connect(self._reset)
        done = btns.addButton("Done", QDialogButtonBox.AcceptRole)
        done.clicked.connect(self.accept)
        lay.addWidget(btns)

    def _changed(self, name: str, ctl: dict, value):
        ctl["value"] = value
        save_properties(self.item, self.props)
        from players import property_value
        self.win.engine.send_property(self.item.id, name, property_value(ctl, self.root), ctl)

    def _control(self, name: str, ctl: dict) -> Optional[QWidget]:
        t = (ctl.get("type") or "").lower()
        val = ctl.get("value")
        if t == "slider":
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            mn, mx = float(ctl.get("min", 0)), float(ctl.get("max", 100))
            step = float(ctl.get("step", 1) or 1)
            steps = max(1, int(round((mx - mn) / step)))
            s = QSlider(Qt.Horizontal)
            s.setRange(0, steps)
            try:
                cur = mn if val is None or val == "" else float(val)
            except (TypeError, ValueError):
                cur = mn
            s.setValue(int(round((min(max(cur, mn), mx) - mn) / step)))
            lab = QLabel()

            def upd(i, lab_=lab):
                v = mn + i * step
                v = int(v) if float(step).is_integer() and float(mn).is_integer() else round(v, 4)
                lab_.setText(str(v))
                return v
            upd(s.value())
            s.valueChanged.connect(lambda i: self._changed(name, ctl, upd(i)))
            h.addWidget(s, 1)
            h.addWidget(lab)
            return row
        if t == "checkbox":
            cb = QCheckBox(ctl.get("text") or name)
            cb.setChecked(bool(val))
            cb.toggled.connect(lambda v: self._changed(name, ctl, v))
            return cb
        if t in ("dropdown", "scalerdropdown"):
            c = QComboBox()
            c.addItems([str(x) for x in ctl.get("items", [])])
            try:
                c.setCurrentIndex(int(val or 0))
            except (TypeError, ValueError):
                c.setCurrentIndex(0)
            c.currentIndexChanged.connect(lambda i: self._changed(name, ctl, i))
            return c
        if t == "folderdropdown":
            c = QComboBox()
            folder = self.root / (ctl.get("folder") or "")
            exts = [e.strip().lstrip("*").lower() for e in str(ctl.get("filter", "*.*")).split("|")]
            files = sorted(p.name for p in folder.iterdir() if p.is_file() and
                           ("." in exts or ".*" in exts or p.suffix.lower() in exts)) if folder.is_dir() else []
            c.addItems(files)
            if val in files:
                c.setCurrentIndex(files.index(val))
            c.currentTextChanged.connect(lambda v: self._changed(name, ctl, v))
            return c
        if t == "textbox":
            e = QLineEdit(str(val or ""))
            e.editingFinished.connect(lambda: self._changed(name, ctl, e.text()))
            return e
        if t == "color":
            b = QPushButton(str(val or "#ffffff"))

            def pick(_checked=False, b_=b):
                col = QColorDialog.getColor(QColor(ctl.get("value") or "#ffffff"), self)
                if col.isValid():
                    b_.setText(col.name())
                    b_.setStyleSheet(f"background: {col.name()};")
                    self._changed(name, ctl, col.name())
            b.setStyleSheet(f"background: {val or '#ffffff'};")
            b.clicked.connect(pick)
            return b
        if t == "button":
            b = QPushButton(ctl.get("value") or ctl.get("text") or name)
            b.clicked.connect(lambda: self.win.engine.send_property(self.item.id, name, True, ctl))
            return b
        if t == "label":
            return _label(str(ctl.get("value") or ""), "Muted", wrap=True)
        return None

    def _reset(self):
        reset_properties(self.item)
        self.win.engine.reload_item(self.item.id)
        self.accept()


# ============================================================ main window ===
class MainWindow(QMainWindow):
    def __init__(self, cfg: dict, library: Library, engine: WallpaperEngine, save: Callable[[], None]):
        super().__init__()
        self.cfg, self.library, self.engine = cfg, library, engine
        self._save = save
        self.quitting = False
        self.setWindowTitle(theme.APP_NAME)
        self.setWindowIcon(system.app_icon())
        self.setMinimumSize(820, 560)
        self.setAcceptDrops(True)

        root = QWidget()
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(theme.SIDEBAR_WIDTH)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(14, 18, 14, 14)
        sv.setSpacing(4)
        brand = QHBoxLayout()
        ic = QLabel()
        ic.setPixmap(system.app_icon().pixmap(30, 30))
        brand.addWidget(ic)
        brand.addWidget(_label(theme.APP_NAME, "AppTitle"), 1)
        sv.addLayout(brand)
        sv.addSpacing(18)
        self.stack = QStackedWidget()
        self.stack.setObjectName("Content")
        self.pages = [LibraryPage(self), SettingsPage(self), AboutPage(self)]
        group = QButtonGroup(self)
        for i, (name, page) in enumerate(zip(("Library", "Settings", "About"), self.pages)):
            self.stack.addWidget(page)
            b = QPushButton(name)
            b.setObjectName("Nav")
            b.setCheckable(True)
            b.setChecked(i == 0)
            b.clicked.connect(lambda _c=False, n=i: self.stack.setCurrentIndex(n))
            group.addButton(b)
            sv.addWidget(b)
        sv.addStretch(1)
        manual = storage.resource_dir() / "User Manual.pdf"
        mb = QPushButton("📖  User Manual")
        mb.setObjectName("Nav")
        mb.setToolTip("Open the LiveDesk instruction manual (PDF)")
        mb.clicked.connect(lambda: system.open_file(manual) if manual.exists()
                           else self.toast("The User Manual isn't included in this copy of LiveDesk."))
        sv.addWidget(mb)
        sv.addWidget(_label(f"v{theme.APP_VERSION}", "AppVersion"))
        h.addWidget(side)
        h.addWidget(self.stack, 1)
        self.setCentralWidget(root)

        self.library_page: LibraryPage = self.pages[0]
        self.thumbs = ThumbnailService(library)
        self.thumbs.done.connect(lambda _wid: self.refresh())
        engine.changed.connect(self.refresh)
        engine.error.connect(self.toast)
        self._restore_geometry()
        self._build_tray()
        self.refresh()
        if engine.startup_error:
            self.toast(engine.startup_error)
        QTimer.singleShot(800, self.thumbs.request_missing)
        QTimer.singleShot(1500, self._offer_lively_import)

    # ---- plumbing ----
    def save(self):
        self._save()

    def toast(self, text: str):
        log.info("Notice: %s", text)
        self.library_page.show_banner(text)
        if not self.isVisible() and self.tray:
            self.tray.showMessage(theme.APP_NAME, text, QSystemTrayIcon.Warning, 6000)

    def refresh(self):
        self.library_page.refresh()
        if self.tray and hasattr(self, "pause_action"):
            self.pause_action.setChecked(self.engine.is_user_paused())

    def apply_theme(self):
        mode = self.cfg.get("appearance", "dark")
        if mode == "system":
            scheme = QApplication.styleHints().colorScheme()
            mode = "light" if scheme == Qt.ColorScheme.Light else "dark"
        QApplication.instance().setStyleSheet(theme.stylesheet(mode))

    def arrangement_changed(self):
        arr = self.cfg["arrangement"]
        # carry the current wallpaper over to the new arrangement
        if arr in ("duplicate", "span") and not self.cfg.get("shared_wallpaper"):
            first = next(iter(self.cfg["assignments"].values()), None)
            self.cfg["shared_wallpaper"] = first
        elif arr == "per" and not self.cfg["assignments"] and self.cfg.get("shared_wallpaper"):
            for m in self.engine.monitors:
                self.cfg["assignments"][m.key] = self.cfg["shared_wallpaper"]
        self.save()
        self.engine.apply_config()

    # ---- library actions ----
    def apply_item(self, wid: str):
        item = self.library.get(wid)
        if not item:
            return
        if not item.is_available():
            self.toast(f"\"{item.title}\" can't be found at {item.source}.")
            return
        self.engine.set_wallpaper(wid, self.library_page.target_key())

    def item_menu(self, wid: str, pos: QPoint):
        item = self.library.get(wid)
        if not item:
            return
        m = QMenu(self)
        m.addAction("Preview…", lambda: self.preview_item(wid))
        m.addAction("Set as wallpaper", lambda: self.apply_item(wid))
        if self.cfg["arrangement"] == "per" and len(self.engine.monitors) > 1:
            sub = m.addMenu("Set on")
            for mon in self.engine.monitors:
                sub.addAction(mon.label(), lambda n=mon.key: self.engine.set_wallpaper(wid, n))
            sub.addAction("All displays", lambda: self.engine.set_wallpaper(wid, None))
        if item.type == "web" and load_properties(item):
            m.addAction("Customize…", lambda: CustomizeDialog(self, item).exec())
        if item.is_interactive:
            act = m.addAction("React to mouse")
            act.setCheckable(True)
            act.setChecked(item.mouse_input)
            act.setToolTip("Off = the wallpaper ignores your mouse and just plays on its own")
            act.toggled.connect(lambda on: (self.engine.set_mouse_input(wid, on), self.refresh()))
        m.addSeparator()
        m.addAction("Rename…", lambda: self._rename(item))
        m.addAction("Refresh thumbnail", lambda: self.thumbs.request(wid))
        if item.type != "url":
            m.addAction("Show files", lambda: system.open_path(item.source_path() or item.folder_path))
        m.addSeparator()
        m.addAction("Remove from library", lambda: self._delete(item))
        m.exec(pos)

    def preview_item(self, wid: str):
        item = self.library.get(wid)
        if not item:
            return
        if not item.is_available():
            self.toast(f"\"{item.title}\" can't be found at {item.source}.")
            return
        dlg = PreviewDialog(self, item)
        dlg.show()

    def reset_to_defaults(self):
        if QMessageBox.question(
                self, "Reset LiveDesk",
                "Reset LiveDesk to how it came?\n\n"
                "• All settings go back to their defaults\n"
                "• Built-in wallpapers you removed come back, and their customizations are cleared\n"
                "• The current wallpapers stop (pick one again afterwards)\n\n"
                "Wallpapers you added yourself are kept.") != QMessageBox.Yes:
            return
        self.engine.close_all(refresh=True)
        geometry = self.cfg.get("window_geometry")
        fresh = copy.deepcopy(storage.DEFAULT_CONFIG)
        fresh["assignments"] = {}
        fresh["window_geometry"] = geometry
        fresh["window_maximized"] = self.cfg.get("window_maximized", False)
        self.cfg.clear()
        self.cfg.update(fresh)                     # same dict object - engine/settings keep their reference
        system.set_startup(False)
        restored = self.library.restore_builtins()
        self.cfg["installed_samples"] = self.library.builtin_sample_names()
        self.cfg["samples_installed"] = True
        self.cfg["lively_import_offered"] = True
        self.save()
        # rebuild the Settings page so every control shows the default again
        old = self.pages[1]
        idx = self.stack.indexOf(old)
        self.pages[1] = SettingsPage(self)
        self.stack.insertWidget(idx, self.pages[1])
        self.stack.removeWidget(old)
        old.deleteLater()
        self.stack.setCurrentIndex(idx)
        self.apply_theme()
        self.engine.apply_settings()
        self.thumbs.request_missing()
        self.refresh()
        QMessageBox.information(self, "Reset LiveDesk",
                                f"Done. Settings are back to default and {restored} built-in wallpaper(s) "
                                "were restored.")

    def _rename(self, item: WallpaperItem):
        text, ok = QInputDialog.getText(self, "Rename", "Name:", text=item.title)
        if ok and text.strip():
            self.library.rename(item.id, text)
            self.refresh()

    def _delete(self, item: WallpaperItem):
        extra = "" if item.is_absolute else "\n\nIts copied files in the library folder are deleted too."
        if item.is_absolute:
            extra = "\n\nYour original file is not touched."
        if QMessageBox.question(self, "Remove wallpaper", f"Remove \"{item.title}\" from the library?{extra}") \
                != QMessageBox.Yes:
            return
        self.engine.forget_item(item.id)
        self.library.delete(item.id)
        self.refresh()

    def _added(self, items: List[WallpaperItem], errors: List[str]):
        for it in items:
            self.thumbs.request(it.id)
        self.refresh()
        if errors:
            self.toast("  ".join(errors))
        elif len(items) == 1 and not self.engine.windows:
            self.apply_item(items[0].id)          # first wallpaper: just show it

    def add_paths(self, paths: List[Path]):
        added, errors = [], []
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for p in paths:
                try:
                    if p.is_dir():
                        added.append(self.library.add_web_folder(p))
                    else:
                        added.append(self.library.add_file(p, copy=bool(self.cfg.get("copy_into_library"))))
                except (LibraryError, OSError) as e:
                    errors.append(f"{p.name}: {e}")
        finally:
            QApplication.restoreOverrideCursor()
        self._added(added, errors)

    def add_files(self):
        exts = " ".join("*" + e for e in sorted(storage.VIDEO_EXT | storage.GIF_EXT | storage.PICTURE_EXT))
        files, _ = QFileDialog.getOpenFileNames(self, "Add wallpaper", str(Path.home()),
                                                f"Videos, GIFs and pictures ({exts});;All files (*.*)")
        if files:
            self.add_paths([Path(f) for f in files])

    def add_web_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Choose a folder containing index.html", str(Path.home()))
        if d:
            self.add_paths([Path(d)])

    def add_url(self):
        url, ok = QInputDialog.getText(self, "Web page wallpaper",
                                       "Address of the page to show as your wallpaper:", text="https://")
        if ok and url.strip() and url.strip() != "https://":
            try:
                self._added([self.library.add_url(url)], [])
            except (LibraryError, OSError) as e:
                self.toast(str(e))

    def _offer_lively_import(self):
        """First run only: if Lively Wallpaper is installed, offer to bring its
        wallpapers over."""
        if self.cfg.get("lively_import_offered"):
            return
        libs = storage.find_lively_libraries()
        self.cfg["lively_import_offered"] = True
        self.save()
        n = sum(storage.count_lively_wallpapers(lib) for lib in libs)
        if not n:
            return
        if not self.isVisible():
            self.show_window()
        if QMessageBox.question(self, "Import from Lively Wallpaper",
                                f"Lively Wallpaper is installed on this PC with {n} wallpaper(s).\n\n"
                                "Copy them into LiveDesk now? Your Lively settings for each one come too, "
                                "and Lively itself isn't changed.") == QMessageBox.Yes:
            self.import_lively_installed(libs)

    def import_lively_installed(self, libs=None):
        libs = libs if libs is not None else storage.find_lively_libraries()
        if not libs:
            self.toast("Couldn't find a Lively Wallpaper library on this PC. If Lively keeps its wallpapers "
                       "somewhere else, export them from Lively as .zip files and use Import .zip.")
            return
        imported, skipped, failed = [], [], []
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for lib in libs:
                r = self.library.import_lively_library(lib)
                imported += r["imported"]
                skipped += r["skipped"]
                failed += r["failed"]
        finally:
            QApplication.restoreOverrideCursor()
        for it in imported:
            if not it.thumbnail_path():
                self.thumbs.request(it.id)
        self.refresh()
        parts = [f"Imported {len(imported)} wallpaper(s) from Lively."]
        if skipped:
            parts.append(f"{len(skipped)} were already in your library.")
        if failed:
            parts.append("Couldn't import: " + "; ".join(failed))
        msg = " ".join(parts)
        log.info(msg)
        QMessageBox.information(self, "Import from Lively Wallpaper", msg)

    def import_zip(self):
        f, _ = QFileDialog.getOpenFileName(self, "Import Lively Wallpaper package", str(Path.home()),
                                           "Lively wallpaper (*.zip)")
        if f:
            self.add_paths([Path(f)])

    def toggle_pause(self, paused: Optional[bool] = None):
        self.engine.set_user_paused(not self.engine.is_user_paused() if paused is None else paused)
        self.refresh()

    def show_license(self):
        from security import LICENSE_TEXT
        dlg = QDialog(self)
        dlg.setWindowTitle("License information")
        dlg.resize(620, 520)
        v = QVBoxLayout(dlg)
        tb = QTextBrowser()
        tb.setPlainText(LICENSE_TEXT)
        v.addWidget(tb)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        dlg.exec()

    # ---- drag & drop ----
    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        paths = [Path(u.toLocalFile()) for u in ev.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.add_paths(paths)

    # ---- tray ----
    def _build_tray(self):
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(system.app_icon(), self)
        self.tray.setToolTip(theme.APP_NAME)
        menu = QMenu()
        menu.addAction(f"Open {theme.APP_NAME}", self.show_window)
        menu.addSeparator()
        self.pause_action = QAction("Pause wallpapers", menu, checkable=True)
        self.pause_action.toggled.connect(lambda v: self.toggle_pause(v) if v != self.engine.is_user_paused() else None)
        menu.addAction(self.pause_action)
        menu.addAction("Remove wallpapers", lambda: self.engine.clear(None))
        menu.addSeparator()
        menu.addAction("Exit", self.quit_app)
        self._tray_menu = menu
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda r: self.show_window() if r in (
            QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) else None)
        self.tray.show()

    def show_window(self):
        self.show()
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.raise_()
        self.activateWindow()

    # ---- geometry ----
    def _restore_geometry(self):
        g = self.cfg.get("window_geometry")
        if isinstance(g, list) and len(g) == 4:
            rect = QRect(*[int(v) for v in g])
            screen = QApplication.screenAt(rect.center())
            if screen:
                self.setGeometry(rect)
                if self.cfg.get("window_maximized"):
                    self.setWindowState(Qt.WindowMaximized)
                return
        # nothing saved, or saved on a screen that's gone: default size, centered
        screen = QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else QRect(0, 0, 1280, 800)
        w, h = min(1180, avail.width()), min(760, avail.height())
        self.setGeometry(avail.x() + (avail.width() - w) // 2, avail.y() + (avail.height() - h) // 2, w, h)

    def _save_geometry(self):
        """Remembers the window's normal (un-maximized) position and size and
        whether it was maximized. Runs shortly after every move/resize as well as
        on close, so it survives a crash or Windows shutting down."""
        if not self.isVisible() or self.isMinimized():
            return
        g = self.normalGeometry() if self.isMaximized() else self.geometry()
        if g.width() < 100 or g.height() < 100:
            return
        new = [g.x(), g.y(), g.width(), g.height()]
        maxed = self.isMaximized()
        if new != self.cfg.get("window_geometry") or maxed != bool(self.cfg.get("window_maximized")):
            self.cfg["window_geometry"] = new
            self.cfg["window_maximized"] = maxed
            self.save()

    def _geometry_changed(self):
        if not hasattr(self, "_geo_timer"):
            self._geo_timer = QTimer(self)
            self._geo_timer.setSingleShot(True)
            self._geo_timer.setInterval(700)
            self._geo_timer.timeout.connect(self._save_geometry)
        self._geo_timer.start()

    def moveEvent(self, ev):
        super().moveEvent(ev)
        self._geometry_changed()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._geometry_changed()

    def changeEvent(self, ev):
        super().changeEvent(ev)
        if ev.type() == QEvent.WindowStateChange:
            self._geometry_changed()

    # ---- closing ----
    def _ask_close(self) -> str:
        """First-time (or 'Ask me') prompt for the window's X button. Returns
        'tray', 'exit' or 'cancel'."""
        box = QMessageBox(self)
        box.setWindowTitle(theme.APP_NAME)
        box.setIcon(QMessageBox.Question)
        box.setText("Keep your wallpapers running?")
        box.setInformativeText(
            "LiveDesk can keep playing your live wallpapers from the tray (the icons by the clock).\n\n"
            "If you exit instead, the live wallpapers stop and your normal Windows wallpaper comes back.")
        keep = box.addButton("Keep running in tray", QMessageBox.AcceptRole)
        quit_btn = box.addButton("Exit LiveDesk", QMessageBox.DestructiveRole)
        box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(keep)
        remember = QCheckBox("Remember my choice (you can change it in Settings)")
        remember.setChecked(True)
        box.setCheckBox(remember)
        box.exec()
        clicked = box.clickedButton()
        choice = "tray" if clicked is keep else "exit" if clicked is quit_btn else "cancel"
        if choice != "cancel" and remember.isChecked():
            self.cfg["close_action"] = choice
            self.save()
            combo = self.pages[1].close_combo
            combo.blockSignals(True)
            combo.setCurrentIndex(max(0, combo.findData(choice)))
            combo.blockSignals(False)
        return choice

    def closeEvent(self, ev):
        self._save_geometry()
        action = "exit" if self.quitting else self.cfg.get("close_action", "ask")
        if action == "ask":
            action = self._ask_close() if self.tray else "exit"
            if action == "cancel":
                ev.ignore()
                return
        if not self.quitting and action == "tray" and self.tray:
            ev.ignore()
            self.hide()
            if not self.cfg.get("seen_tray_tip"):
                self.cfg["seen_tray_tip"] = True
                self.save()
                self.tray.showMessage(theme.APP_NAME, "Wallpapers keep running. LiveDesk is in the tray - "
                                      "right-click the icon to exit.", QSystemTrayIcon.Information, 5000)
            return
        ev.accept()
        if not self.quitting:
            self.quit_app()

    def quit_app(self):
        if self.quitting:
            return
        self.quitting = True
        self._save_geometry()
        self.engine.close_all(refresh=True)
        if self.tray:
            self.tray.hide()
        self.save()
        QApplication.instance().quit()
