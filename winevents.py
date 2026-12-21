"""
winevents.py - One hidden native window + a Qt native-event filter that
turns the Windows messages LiveDesk cares about into Qt signals:

    mouse_move / mouse_down / mouse_up   Raw Input (RIDEV_INPUTSINK), so we see
                                         the mouse even though the desktop -
                                         not us - has focus. Used to make web
                                         wallpapers interactive.
    explorer_restarted                   "TaskbarCreated" - Explorer crashed or
                                         was restarted; WorkerW is gone and
                                         wallpapers must be re-attached.
    display_changed                      WM_DISPLAYCHANGE (resolution/monitors).
    show_requested / quit_requested      LiveDesk's own broadcast messages from
                                         a second launch / --quit-for-update
                                         (same pattern as Kevin's other tray
                                         apps: RegisterWindowMessage +
                                         PostMessage(HWND_BROADCAST)).

Raw input instead of a low-level mouse hook (WH_MOUSE_LL): a hook makes every
mouse event in the system wait for our Python callback, and Windows silently
removes hooks that are slow. Raw input is just a posted message - nothing
waits on us. See DECISIONS.md D4.
"""
from __future__ import annotations

import ctypes
import logging

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Signal
from PySide6.QtWidgets import QWidget

import desktop
from theme import APP_ID

log = logging.getLogger("winevents")

WM_INPUT = 0x00FF
WM_DISPLAYCHANGE = 0x007E
RID_INPUT = 0x10000003
RIM_TYPEMOUSE = 0
RIDEV_INPUTSINK = 0x00000100
RIDEV_REMOVE = 0x00000001
RI_MOUSE_LEFT_DOWN, RI_MOUSE_LEFT_UP = 0x0001, 0x0002
RI_MOUSE_RIGHT_DOWN, RI_MOUSE_RIGHT_UP = 0x0004, 0x0008
HWND_BROADCAST = 0xFFFF

MSG_SHOW = f"{APP_ID}_ShowWindow"
MSG_QUIT = f"{APP_ID}_QuitForUpdate"

if desktop.IS_WINDOWS:
    from ctypes import wintypes

    class MSG(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("message", wintypes.UINT), ("wParam", wintypes.WPARAM),
                    ("lParam", wintypes.LPARAM), ("time", wintypes.DWORD), ("pt", wintypes.POINT)]

    class RAWINPUTDEVICE(ctypes.Structure):
        _fields_ = [("usUsagePage", wintypes.USHORT), ("usUsage", wintypes.USHORT),
                    ("dwFlags", wintypes.DWORD), ("hwndTarget", wintypes.HWND)]

    class RAWINPUTHEADER(ctypes.Structure):
        _fields_ = [("dwType", wintypes.DWORD), ("dwSize", wintypes.DWORD),
                    ("hDevice", wintypes.HANDLE), ("wParam", wintypes.WPARAM)]

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.RegisterRawInputDevices.argtypes = [ctypes.POINTER(RAWINPUTDEVICE), wintypes.UINT, wintypes.UINT]
    _user32.RegisterRawInputDevices.restype = wintypes.BOOL
    _user32.GetRawInputData.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.LPVOID,
                                        ctypes.POINTER(wintypes.UINT), wintypes.UINT]
    _user32.GetRawInputData.restype = wintypes.UINT
    _user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _user32.PostMessageW.restype = wintypes.BOOL
    _user32.GetSystemMetrics.argtypes = [ctypes.c_int]

    # RAWMOUSE's C layout: usFlags(2) + pad(2) + union{usButtonFlags(2), usButtonData(2)} + ...
    class RAWMOUSE(ctypes.Structure):
        _fields_ = [("usFlags", wintypes.USHORT), ("_pad", wintypes.USHORT),
                    ("usButtonFlags", wintypes.USHORT), ("usButtonData", wintypes.USHORT),
                    ("ulRawButtons", wintypes.ULONG), ("lLastX", wintypes.LONG),
                    ("lLastY", wintypes.LONG), ("ulExtraInformation", wintypes.ULONG)]

    class RAWINPUT(ctypes.Structure):
        _fields_ = [("header", RAWINPUTHEADER), ("mouse", RAWMOUSE)]


def broadcast(name: str) -> None:
    """Posts one of LiveDesk's registered messages to every top-level window
    (only a running LiveDesk instance reacts to it)."""
    if not desktop.IS_WINDOWS:
        return
    msg = desktop.register_message(name)
    _user32.PostMessageW(wintypes.HWND(HWND_BROADCAST), msg, 0, 0)


class WinEvents(QObject, QAbstractNativeEventFilter):
    mouse_move = Signal(int, int)
    mouse_down = Signal(int, int)
    mouse_up = Signal(int, int)
    explorer_restarted = Signal()
    display_changed = Signal()
    show_requested = Signal()
    quit_requested = Signal()

    def __init__(self, app):
        QObject.__init__(self)
        QAbstractNativeEventFilter.__init__(self)
        self.window = QWidget(None)                       # never shown; just an HWND
        self.window.setWindowTitle(f"{APP_ID} message window")
        self.hwnd = int(self.window.winId())
        self.raw_enabled = False
        self._swapped = False
        self.msg_taskbar = desktop.register_message("TaskbarCreated")
        self.msg_show = desktop.register_message(MSG_SHOW)
        self.msg_quit = desktop.register_message(MSG_QUIT)
        self._buf = ctypes.create_string_buffer(256)
        if desktop.IS_WINDOWS:
            self._swapped = bool(_user32.GetSystemMetrics(23))    # SM_SWAPBUTTON
            app.installNativeEventFilter(self)

    # ---- raw mouse input on/off (only while an interactive wallpaper is up) ----
    def set_raw_mouse(self, enabled: bool) -> None:
        if not desktop.IS_WINDOWS or enabled == self.raw_enabled:
            return
        dev = RAWINPUTDEVICE(0x01, 0x02, RIDEV_INPUTSINK if enabled else RIDEV_REMOVE,
                             wintypes.HWND(self.hwnd) if enabled else None)
        if _user32.RegisterRawInputDevices(ctypes.byref(dev), 1, ctypes.sizeof(RAWINPUTDEVICE)):
            self.raw_enabled = enabled
            log.info("Raw mouse input %s", "on" if enabled else "off")
        else:
            log.error("RegisterRawInputDevices failed (%s)", ctypes.get_last_error())

    # ---- the filter ----
    def nativeEventFilter(self, event_type, message):
        try:
            et = bytes(event_type) if not isinstance(event_type, str) else event_type.encode()
            if et != b"windows_generic_MSG":
                return False, 0
            msg = MSG.from_address(int(message))
            # Broadcast messages reach every top-level window we own; only
            # react on our message window so each event fires once.
            if int(msg.hwnd or 0) != self.hwnd:
                return False, 0
            m = msg.message
            if m == WM_INPUT:
                self._on_raw_input(msg.lParam)
            elif m == WM_DISPLAYCHANGE:
                self.display_changed.emit()
            elif m and m == self.msg_taskbar:
                self.explorer_restarted.emit()
            elif m and m == self.msg_show:
                self.show_requested.emit()
            elif m and m == self.msg_quit:
                self.quit_requested.emit()
        except Exception:                      # never let an exception escape into Qt's loop
            log.exception("native event filter")
        return False, 0

    def _on_raw_input(self, lparam) -> None:
        size = wintypes.UINT(ctypes.sizeof(self._buf))
        got = _user32.GetRawInputData(wintypes.HANDLE(lparam), RID_INPUT, self._buf, ctypes.byref(size),
                                      ctypes.sizeof(RAWINPUTHEADER))
        if got == 0xFFFFFFFF or got < ctypes.sizeof(RAWINPUTHEADER):
            return
        ri = RAWINPUT.from_buffer_copy(self._buf.raw[:ctypes.sizeof(RAWINPUT)])
        if ri.header.dwType != RIM_TYPEMOUSE:
            return
        pos = desktop.cursor_pos()
        if not pos:
            return
        flags = ri.mouse.usButtonFlags
        if flags & (RI_MOUSE_LEFT_DOWN | RI_MOUSE_RIGHT_DOWN):
            self._swapped = bool(_user32.GetSystemMetrics(23))    # SM_SWAPBUTTON can change any time
        down, up = (RI_MOUSE_RIGHT_DOWN, RI_MOUSE_RIGHT_UP) if self._swapped else (RI_MOUSE_LEFT_DOWN, RI_MOUSE_LEFT_UP)
        if flags & down:
            self.mouse_down.emit(*pos)
        elif flags & up:
            self.mouse_up.emit(*pos)
        else:
            self.mouse_move.emit(*pos)

    def close(self):
        self.set_raw_mouse(False)
        self.window.deleteLater()
