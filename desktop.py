"""
desktop.py - Everything that talks to the Windows shell: putting a window
*behind the desktop icons*, enumerating monitors in physical pixels, and the
"is something covering the wallpaper?" checks used to auto-pause.

How a window ends up behind the icons (the well-known WorkerW technique, see
README-Developer.md for the full write-up):

  1. Send the undocumented message 0x052C to Progman. Explorer responds by
     splitting the desktop into "icons layer" (SHELLDLL_DefView) and a
     separate wallpaper layer (a WorkerW window).
  2. Classic desktop (Windows 10 / 11 before 24H2): the WorkerW we want is the
     top-level window right after the one that owns SHELLDLL_DefView.
     SetParent() our window into it.
  3. "Raised desktop" (Windows 11 24H2+): Progman has WS_EX_NOREDIRECTIONBITMAP,
     and both DefView and the wallpaper WorkerW are *children* of Progman.
     Our window becomes a WS_EX_LAYERED child of Progman, z-ordered directly
     below DefView and above WorkerW.

Pure ctypes (no pywin32 needed for this module). On non-Windows every call is
a harmless no-op so the rest of the app can be developed/tested elsewhere
("preview mode" - wallpapers open as normal windows).
"""
from __future__ import annotations

import ctypes
import logging
import sys
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

IS_WINDOWS = sys.platform == "win32"
log = logging.getLogger("desktop")

Rect = Tuple[int, int, int, int]          # left, top, right, bottom (physical px)


@dataclass
class Monitor:
    name: str          # e.g. \\.\DISPLAY1 - Windows' GDI name. NOT stable: Windows
                       # renumbers these after sleep, monitor wake or driver changes.
    rect: Rect
    work: Rect
    primary: bool
    index: int = 0
    uid: str = ""      # the monitor's device-interface path (hardware + port based);
                       # stays the same across renumbering. "" if Windows doesn't give one.

    @property
    def key(self) -> str:
        """Stable identity used for per-monitor assignments and window keys."""
        return self.uid or self.name

    @property
    def width(self) -> int:
        return self.rect[2] - self.rect[0]

    @property
    def height(self) -> int:
        return self.rect[3] - self.rect[1]

    def label(self) -> str:
        tag = " (main)" if self.primary else ""
        return f"Display {self.index + 1}{tag} - {self.width} x {self.height}"

    def contains(self, x: int, y: int) -> bool:
        l, t, r, b = self.rect
        return l <= x < r and t <= y < b


if IS_WINDOWS:
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    dwmapi = ctypes.WinDLL("dwmapi")
    kernel32 = ctypes.WinDLL("kernel32")

    HWND = wintypes.HWND
    LONG_PTR = ctypes.c_ssize_t

    class RECT(ctypes.Structure):
        _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                    ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

    class POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", RECT), ("rcWork", RECT),
                    ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]

    class DISPLAY_DEVICEW(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("DeviceName", wintypes.WCHAR * 32),
                    ("DeviceString", wintypes.WCHAR * 128), ("StateFlags", wintypes.DWORD),
                    ("DeviceID", wintypes.WCHAR * 128), ("DeviceKey", wintypes.WCHAR * 128)]

    EDD_GET_DEVICE_INTERFACE_NAME = 0x1

    class SYSTEM_POWER_STATUS(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_byte), ("BatteryFlag", ctypes.c_byte),
                    ("BatteryLifePercent", ctypes.c_byte), ("SystemStatusFlag", ctypes.c_byte),
                    ("BatteryLifeTime", wintypes.DWORD), ("BatteryFullLifeTime", wintypes.DWORD)]

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, HWND, wintypes.LPARAM)
    MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                         ctypes.POINTER(RECT), wintypes.LPARAM)

    _sig = [
        ("FindWindowW", HWND, [wintypes.LPCWSTR, wintypes.LPCWSTR]),
        ("FindWindowExW", HWND, [HWND, HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]),
        ("EnumWindows", wintypes.BOOL, [WNDENUMPROC, wintypes.LPARAM]),
        ("SendMessageTimeoutW", wintypes.LPARAM, [HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
                                                  wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]),
        ("SetParent", HWND, [HWND, HWND]),
        ("GetParent", HWND, [HWND]),
        ("SetWindowPos", wintypes.BOOL, [HWND, HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                         ctypes.c_int, wintypes.UINT]),
        ("MapWindowPoints", ctypes.c_int, [HWND, HWND, ctypes.POINTER(POINT), wintypes.UINT]),
        ("GetWindowLongPtrW", LONG_PTR, [HWND, ctypes.c_int]),
        ("SetWindowLongPtrW", LONG_PTR, [HWND, ctypes.c_int, LONG_PTR]),
        ("SetLayeredWindowAttributes", wintypes.BOOL, [HWND, wintypes.COLORREF, wintypes.BYTE, wintypes.DWORD]),
        ("IsWindow", wintypes.BOOL, [HWND]),
        ("IsWindowVisible", wintypes.BOOL, [HWND]),
        ("IsIconic", wintypes.BOOL, [HWND]),
        ("IsZoomed", wintypes.BOOL, [HWND]),
        ("GetForegroundWindow", HWND, []),
        ("GetWindowRect", wintypes.BOOL, [HWND, ctypes.POINTER(RECT)]),
        ("GetClassNameW", ctypes.c_int, [HWND, wintypes.LPWSTR, ctypes.c_int]),
        ("GetAncestor", HWND, [HWND, wintypes.UINT]),
        ("GetWindowThreadProcessId", wintypes.DWORD, [HWND, ctypes.POINTER(wintypes.DWORD)]),
        ("MonitorFromWindow", wintypes.HMONITOR, [HWND, wintypes.DWORD]),
        ("EnumDisplayMonitors", wintypes.BOOL, [wintypes.HDC, ctypes.POINTER(RECT), MONITORENUMPROC, wintypes.LPARAM]),
        ("GetMonitorInfoW", wintypes.BOOL, [wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW)]),
        ("EnumDisplayDevicesW", wintypes.BOOL, [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(DISPLAY_DEVICEW), wintypes.DWORD]),
        ("SystemParametersInfoW", wintypes.BOOL, [wintypes.UINT, wintypes.UINT, wintypes.LPVOID, wintypes.UINT]),
        ("RegisterWindowMessageW", wintypes.UINT, [wintypes.LPCWSTR]),
        ("GetCursorPos", wintypes.BOOL, [ctypes.POINTER(POINT)]),
        ("GetSystemMetrics", ctypes.c_int, [ctypes.c_int]),
        ("ShowWindow", wintypes.BOOL, [HWND, ctypes.c_int]),
        ("WindowFromPoint", HWND, [POINT]),
        ("GetDpiForWindow", wintypes.UINT, [HWND]),
    ]
    for _name, _res, _args in _sig:
        _fn = getattr(user32, _name)
        _fn.restype = _res
        _fn.argtypes = _args

    dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
    dwmapi.DwmGetWindowAttribute.argtypes = [HWND, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD]
    kernel32.GetSystemPowerStatus.argtypes = [ctypes.POINTER(SYSTEM_POWER_STATUS)]
    kernel32.GetSystemPowerStatus.restype = wintypes.BOOL

GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_CHILD = 0x40000000
WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TRANSPARENT = 0x00000020
WS_CAPTION = 0x00C00000
WS_EX_NOREDIRECTIONBITMAP = 0x00200000
LWA_ALPHA = 0x2
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_FRAMECHANGED = 0x1, 0x2, 0x4, 0x10, 0x20
HWND_BOTTOM = 1
SMTO_NORMAL = 0
SPI_SETDESKWALLPAPER, SPIF_UPDATEINIFILE = 0x14, 0x1
DWMWA_CLOAKED = 14
GA_ROOT = 2
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79

# Top-level window classes that never count as "covering the wallpaper".
SHELL_CLASSES = {
    "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "NotifyIconOverflowWindow",
    "Windows.UI.Core.CoreWindow", "XamlExplorerHostIslandWindow", "TopLevelWindowForOverflowXamlIsland",
    "MultitaskingViewFrame", "ForegroundStaging", "TaskListThumbnailWnd", "Xaml_WindowedPopupClass",
    "IME", "MSCTFIME UI", "tooltips_class32", "SysShadow", "ThumbnailDeviceHelperWnd",
    "EdgeUiInputTopWndClass", "NativeHWNDHost", "Shell_InputSwitchTopLevelWindow",
}


def _hwnd_int(h) -> int:
    """HWND as a plain int, whether given an int, None or a ctypes c_void_p.
    (int() on a c_void_p raises - that broke v1.2.0's first real-PC run.)"""
    if h is None:
        return 0
    if isinstance(h, ctypes.c_void_p):
        return int(h.value or 0)
    return int(h)


def class_name(hwnd) -> str:
    if not IS_WINDOWS or not hwnd:
        return ""
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def window_rect(hwnd) -> Optional[Rect]:
    r = RECT()
    if user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return (r.left, r.top, r.right, r.bottom)
    return None


# ---------------------------------------------------------------- monitors ---
def _monitor_uid(gdi_name: str) -> str:
    r"""Device-interface path of the monitor attached to a GDI display output,
    e.g. \\?\DISPLAY#GSM5BBF#5&2f2a1d3&0&UID4353#{e6f07b5f-...}. Unlike
    \\.\DISPLAYn it doesn't change when Windows renumbers its outputs."""
    try:
        dd = DISPLAY_DEVICEW()
        dd.cb = ctypes.sizeof(DISPLAY_DEVICEW)
        if user32.EnumDisplayDevicesW(gdi_name, 0, ctypes.byref(dd), EDD_GET_DEVICE_INTERFACE_NAME):
            return (dd.DeviceID or "").strip()
    except Exception:                                                   # noqa: BLE001
        pass
    return ""


def get_monitors() -> List[Monitor]:
    """Monitors in physical pixels (the process is per-monitor-DPI-aware via
    Qt 6), primary first, then left-to-right."""
    if not IS_WINDOWS:
        return _qt_monitors()
    found: List[Monitor] = []

    def _cb(hmon, _hdc, _lprc, _data):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            rc, wk = info.rcMonitor, info.rcWork
            found.append(Monitor(info.szDevice, (rc.left, rc.top, rc.right, rc.bottom),
                                 (wk.left, wk.top, wk.right, wk.bottom), bool(info.dwFlags & 1),
                                 uid=_monitor_uid(info.szDevice)))
        return True

    user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(_cb), 0)
    found.sort(key=lambda m: (not m.primary, m.rect[0], m.rect[1]))
    for i, m in enumerate(found):
        m.index = i
    return found


def _qt_monitors() -> List[Monitor]:
    try:
        from PySide6.QtGui import QGuiApplication
    except ImportError:
        return []
    screens = QGuiApplication.screens()
    primary = QGuiApplication.primaryScreen()
    out = []
    for s in screens:
        g, w = s.geometry(), s.availableGeometry()
        out.append(Monitor(s.name() or f"SCREEN{len(out)}",
                           (g.left(), g.top(), g.left() + g.width(), g.top() + g.height()),
                           (w.left(), w.top(), w.left() + w.width(), w.top() + w.height()),
                           s is primary))
    out.sort(key=lambda m: (not m.primary, m.rect[0], m.rect[1]))
    for i, m in enumerate(out):
        m.index = i
    return out


def qscreen_for(mon: "Monitor", monitors: List["Monitor"]):
    """The QScreen showing a Win32 monitor. Qt's screen names aren't always
    the Windows "DISPLAYn" device names (that mismatch made Identify do nothing
    and put new wallpaper windows on the wrong screen in v1.2.x), so match
    by name first, then primary flag, then native size + left-to-right order."""
    from PySide6.QtGui import QGuiApplication
    screens = QGuiApplication.screens()
    primary = QGuiApplication.primaryScreen()
    for s in screens:
        if s.name() == mon.name:
            return s
    if mon.primary:
        return primary

    def native_size(s):
        g, r = s.geometry(), s.devicePixelRatio() or 1.0
        return round(g.width() * r), round(g.height() * r)

    same = sorted((s for s in screens if s is not primary
                   and all(abs(a - b) <= 2 for a, b in zip(native_size(s), (mon.width, mon.height)))),
                  key=lambda s: (s.geometry().x(), s.geometry().y()))
    peers = sorted((m for m in monitors if not m.primary and m.width == mon.width and m.height == mon.height),
                   key=lambda m: (m.rect[0], m.rect[1]))
    if same and mon in peers and peers.index(mon) < len(same):
        return same[peers.index(mon)]
    others = sorted((s for s in screens if s is not primary), key=lambda s: (s.geometry().x(), s.geometry().y()))
    rest = sorted((m for m in monitors if not m.primary), key=lambda m: (m.rect[0], m.rect[1]))
    if mon in rest and rest.index(mon) < len(others):
        return others[rest.index(mon)]
    return primary


def virtual_screen_rect() -> Rect:
    if IS_WINDOWS:
        x, y = user32.GetSystemMetrics(SM_XVIRTUALSCREEN), user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        return (x, y, x + user32.GetSystemMetrics(SM_CXVIRTUALSCREEN),
                y + user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
    mons = get_monitors()
    if not mons:
        return (0, 0, 1920, 1080)
    return (min(m.rect[0] for m in mons), min(m.rect[1] for m in mons),
            max(m.rect[2] for m in mons), max(m.rect[3] for m in mons))


def cursor_pos() -> Optional[Tuple[int, int]]:
    if not IS_WINDOWS:
        return None
    p = POINT()
    if user32.GetCursorPos(ctypes.byref(p)):
        return p.x, p.y
    return None


def on_battery() -> bool:
    if not IS_WINDOWS:
        return False
    st = SYSTEM_POWER_STATUS()
    if kernel32.GetSystemPowerStatus(ctypes.byref(st)):
        return st.ACLineStatus == 0
    return False


def dpi_scale(hwnd) -> float:
    """Device pixels per logical pixel for a window (1.0 = 96 DPI)."""
    if not IS_WINDOWS or not hwnd:
        return 1.0
    try:
        dpi = user32.GetDpiForWindow(HWND(_hwnd_int(hwnd)))
        return dpi / 96.0 if dpi else 1.0
    except (OSError, AttributeError):
        return 1.0


def register_message(name: str) -> int:
    return int(user32.RegisterWindowMessageW(name)) if IS_WINDOWS else 0


# --------------------------------------------------------------- the host ---
class DesktopHost:
    """Finds the shell's wallpaper layer and parents wallpaper windows into it."""

    def __init__(self):
        self.progman = None
        self.workerw = None
        self.defview = None
        self.desktop_toplevel = None       # top-level that owns DefView (for "is desktop focused")
        self.raised = False
        self.ok = False

    # ---- discovery ----
    def setup(self) -> bool:
        if not IS_WINDOWS:
            self.ok = False
            return False
        self.progman = user32.FindWindowW("Progman", None)
        if not self.progman:
            log.error("Progman not found - is Explorer running?")
            self.ok = False
            return False
        ex = user32.GetWindowLongPtrW(self.progman, GWL_EXSTYLE)
        self.raised = bool(ex & WS_EX_NOREDIRECTIONBITMAP)

        result = ctypes.c_size_t()
        user32.SendMessageTimeoutW(self.progman, 0x052C, 0xD, 0x1, SMTO_NORMAL, 1000, ctypes.byref(result))

        self.workerw = None
        self.defview = None
        self.desktop_toplevel = None

        def _cb(top, _lp):
            dv = user32.FindWindowExW(top, None, "SHELLDLL_DefView", None)
            if dv:
                self.defview = dv
                self.desktop_toplevel = top
                self.workerw = user32.FindWindowExW(None, top, "WorkerW", None)
            return True

        user32.EnumWindows(WNDENUMPROC(_cb), 0)

        if self.raised:
            self.workerw = user32.FindWindowExW(self.progman, None, "WorkerW", None)
            self.defview = self.defview or user32.FindWindowExW(self.progman, None, "SHELLDLL_DefView", None)
            self.desktop_toplevel = self.progman

        self.ok = bool(self.workerw) or (self.raised and bool(self.defview))
        log.info("Desktop host: raised=%s progman=%s workerw=%s defview=%s ok=%s",
                 self.raised, _hwnd_int(self.progman), _hwnd_int(self.workerw),
                 _hwnd_int(self.defview), self.ok)
        return self.ok

    def is_valid(self) -> bool:
        if not IS_WINDOWS or not self.ok:
            return False
        if not user32.IsWindow(self.progman):
            return False
        if self.raised:
            return bool(self.defview and user32.IsWindow(self.defview))
        return bool(self.workerw and user32.IsWindow(self.workerw))

    @property
    def parent(self):
        return self.progman if self.raised else self.workerw

    # ---- attaching ----
    def attach(self, hwnd: int, rect: Rect) -> bool:
        """Parents `hwnd` into the wallpaper layer and sizes it to `rect`
        (screen coordinates, physical px)."""
        if not IS_WINDOWS or not self.ok:
            return False
        raw = _hwnd_int(hwnd)
        hwnd = HWND(raw)
        # Drop the tool-window/popup bits Qt gave it; it's a child now.
        style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
        user32.SetWindowLongPtrW(hwnd, GWL_STYLE, (style | WS_CHILD) & ~WS_POPUP)
        if self.raised:
            ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED)
            user32.SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA)

        if not user32.SetParent(hwnd, self.parent):
            log.error("SetParent failed (err %s)", ctypes.get_last_error())
            return False

        if self.raised:
            # Directly below the icons layer...
            user32.SetWindowPos(hwnd, self.defview, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
            # ...and keep Explorer's own wallpaper WorkerW at the very bottom.
            if self.workerw:
                user32.SetWindowPos(self.workerw, HWND(HWND_BOTTOM), 0, 0, 0, 0,
                                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

        self.move(raw, rect)
        user32.ShowWindow(hwnd, 5)   # SW_SHOW
        log.info("Attached %s at screen rect %s (window rect now %s)", raw, rect, window_rect(hwnd))
        return True

    def move(self, hwnd, rect: Rect) -> None:
        if not IS_WINDOWS or not self.ok:
            return
        pts = (POINT * 2)(POINT(rect[0], rect[1]), POINT(rect[2], rect[3]))
        user32.MapWindowPoints(None, self.parent, pts, 2)       # screen -> parent client
        user32.SetWindowPos(HWND(_hwnd_int(hwnd)), None, pts[0].x, pts[0].y,
                            pts[1].x - pts[0].x, pts[1].y - pts[0].y,
                            SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)
        self.ensure_layered(hwnd)

    def is_placed(self, hwnd, rect: Rect) -> bool:
        """True if the window really covers `rect` on screen (Qt sometimes
        re-applies its own idea of the geometry after we move it)."""
        if not IS_WINDOWS or not self.ok:
            return True
        r = window_rect(HWND(_hwnd_int(hwnd)))
        return bool(r) and all(abs(a - b) <= 2 for a, b in zip(r, rect))

    def ensure_layered(self, hwnd) -> None:
        """Raised desktop only: our window must stay WS_EX_LAYERED or it
        isn't drawn at all. Qt can drop the bit when it flushes a frameless
        window, so engine.py re-asserts it from the watchdog too."""
        if not IS_WINDOWS or not self.raised or not hwnd:
            return
        h = HWND(_hwnd_int(hwnd))
        ex = user32.GetWindowLongPtrW(h, GWL_EXSTYLE)
        if not ex & WS_EX_LAYERED:
            user32.SetWindowLongPtrW(h, GWL_EXSTYLE, ex | WS_EX_LAYERED)
            user32.SetLayeredWindowAttributes(h, 0, 255, LWA_ALPHA)

    def refresh_desktop(self) -> None:
        """Makes Explorer repaint the normal wallpaper after ours is removed.
        Skipped on the raised desktop - there it would recreate WorkerW."""
        if IS_WINDOWS and not self.raised:
            user32.SystemParametersInfoW(SPI_SETDESKWALLPAPER, 0, None, SPIF_UPDATEINIFILE)

    # ---- state queries ----
    def point_on_desktop(self, x: int, y: int) -> bool:
        """True if the screen point shows the desktop (wallpaper/icons) rather
        than some app window sitting on top of it."""
        if not IS_WINDOWS or not self.ok:
            return False
        h = user32.WindowFromPoint(POINT(x, y))
        if not h:
            return False
        root = _hwnd_int(user32.GetAncestor(h, GA_ROOT))
        if root in (_hwnd_int(self.progman), _hwnd_int(self.workerw), _hwnd_int(self.desktop_toplevel)):
            return True
        return class_name(root) in ("Progman", "WorkerW")


def _is_cloaked(hwnd) -> bool:
    val = ctypes.c_int(0)
    try:
        if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(val), ctypes.sizeof(val)) == 0:
            return val.value != 0
    except OSError:
        pass
    return False


def covered_monitors(monitors: List[Monitor], own_pid: int,
                     check_maximized: bool, check_fullscreen: bool) -> Dict[str, str]:
    """{monitor name: 'maximized' | 'fullscreen'} for every monitor whose
    wallpaper is completely hidden by a visible app window."""
    if not IS_WINDOWS or not monitors or not (check_maximized or check_fullscreen):
        return {}
    covered: Dict[str, str] = {}
    foreground = _hwnd_int(user32.GetForegroundWindow())

    def _monitor_for(rect: Rect) -> Optional[Monitor]:
        cx, cy = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
        for m in monitors:
            if m.contains(cx, cy):
                return m
        return None

    def _cb(hwnd, _lp):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        cls = class_name(hwnd)
        if cls in SHELL_CLASSES:
            return True
        ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        if ex & (WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT):
            return True               # tool windows and click-through overlays
        if ex & WS_EX_LAYERED and not user32.GetWindowLongPtrW(hwnd, GWL_STYLE) & WS_CAPTION \
                and _hwnd_int(hwnd) != foreground:
            return True               # Game Bar / GPU / Discord style overlays
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == own_pid or _is_cloaked(hwnd):
            return True
        rect = window_rect(hwnd)
        if not rect:
            return True
        mon = _monitor_for(rect)
        if not mon or mon.key in covered:
            return True
        l, t, r, b = rect
        ml, mt, mr, mb = mon.rect
        fullscreen = l <= ml and t <= mt and r >= mr and b >= mb
        if fullscreen and check_fullscreen:
            covered[mon.key] = "fullscreen"
        elif check_maximized and (user32.IsZoomed(hwnd) or fullscreen):
            covered[mon.key] = "maximized"
        return True

    user32.EnumWindows(WNDENUMPROC(_cb), 0)
    return covered
