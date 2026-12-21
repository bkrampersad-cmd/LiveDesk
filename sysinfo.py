"""
sysinfo.py - Feeds Lively's livelySystemInformation() API: once a second,
CPU / RAM / network usage in the same JSON shape Lively sends (field names
and units match Lively's HardwareUsageEventArgs). Only runs while at least
one web wallpaper on screen actually defines that function.

GPU usage isn't available through psutil, so CurrentGpu3D is always 0.
"""
from __future__ import annotations

import json
import logging
import sys
from typing import Optional

from PySide6.QtCore import QObject, QTimer, Signal

log = logging.getLogger("sysinfo")


def _reg(path: str, name: str) -> str:
    if sys.platform != "win32":
        return ""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as k:
            return str(winreg.QueryValueEx(k, name)[0]).strip()
    except OSError:
        return ""


def _gpu_name() -> str:
    base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    for i in range(4):
        name = _reg(fr"{base}\{i:04d}", "DriverDesc")
        if name and "basic" not in name.lower():
            return name
    return ""


class SystemInfo(QObject):
    updated = Signal(str)               # JSON text, ready to hand to the page

    _instance: Optional["SystemInfo"] = None

    @classmethod
    def instance(cls) -> "SystemInfo":
        if cls._instance is None:
            cls._instance = SystemInfo()
        return cls._instance

    def __init__(self):
        super().__init__()
        self.subscribers = 0
        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self._tick)
        self._names = None
        self._last_net = None

    def subscribe(self):
        self.subscribers += 1
        if not self.timer.isActive():
            self.timer.start()
            self._tick()

    def unsubscribe(self):
        self.subscribers = max(0, self.subscribers - 1)
        if not self.subscribers:
            self.timer.stop()

    def _static(self):
        if self._names is None:
            import psutil
            cpu = _reg(r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString")
            nic = ""
            try:
                stats = psutil.net_if_stats()
                io = psutil.net_io_counters(pernic=True)
                up = [n for n, s in stats.items() if s.isup and "loopback" not in n.lower()]
                nic = max(up, key=lambda n: io[n].bytes_recv if n in io else 0) if up else ""
            except Exception:                                    # noqa: BLE001
                pass
            self._names = {"NameCpu": cpu or "CPU", "NameGpu": _gpu_name() or "GPU", "NameNetCard": nic,
                           "TotalRam": int(psutil.virtual_memory().total // (1024 * 1024))}
        return self._names

    def _tick(self):
        try:
            import psutil
            names = self._static()
            io = psutil.net_io_counters()
            down = up = 0.0
            if self._last_net:
                down = max(0, io.bytes_recv - self._last_net[0])
                up = max(0, io.bytes_sent - self._last_net[1])
            self._last_net = (io.bytes_recv, io.bytes_sent)
            data = dict(names)
            data.update({
                "CurrentCpu": float(psutil.cpu_percent(interval=None)),
                "CurrentGpu3D": 0.0,
                "CurrentRamAvail": float(psutil.virtual_memory().available // (1024 * 1024)),
                "CurrentNetDown": float(down),        # bytes per second, like Lively
                "CurrentNetUp": float(up),
            })
            self.updated.emit(json.dumps(data))
        except Exception:                                        # noqa: BLE001
            log.exception("system info")
            self.timer.stop()
