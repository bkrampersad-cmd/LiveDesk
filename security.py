"""
security.py - Lightweight tamper / decompilation check, run once at
startup (see main.py). Matches the pattern used in
outlook_tools_v2.0/monitor.py: not an attempt to defeat a determined
reverse-engineer (nothing in a Python/PyInstaller app truly can), just a
clear, immediate warning if the app notices it's being run under a
debugger or launched by a known decompiler/disassembler/AI-assisted
reverse-engineering tool, plus a short proprietary-license statement
that's always available from About -> License information.

Copied from Desktop Icon Manager's security.py (Kevin's template); only the
names and the customization wording differ.

Skipped entirely for an unfrozen (source) run, so it never gets in the
way while working on the code - only the packaged .exe checks.
"""
from __future__ import annotations

import ctypes
import os
import sys

from theme import APP_NAME, ORG_NAME

# Debuggers, disassemblers, decompilers, and generic "attach and inspect"
# tools someone might use to reverse-engineer the packaged exe - including
# AI-assisted decompilation front-ends, which mostly show up under one of
# these same familiar hosts (a debugger, a disassembler, or a Python
# interpreter driving one).
SUSPICIOUS_PARENT_NAMES = {
    "ida.exe", "ida64.exe", "idaq.exe", "idaq64.exe",
    "x32dbg.exe", "x64dbg.exe", "ollydbg.exe", "windbg.exe",
    "dnspy.exe", "dnspyex.exe", "de4dot.exe",
    "ghidra.exe", "ghidrarun.bat", "radare2.exe", "r2.exe", "cutter.exe",
    "hopper.exe", "binaryninja.exe", "ilspy.exe",
    "cheatengine-x86_64.exe", "cheatengine.exe", "processhacker.exe",
    "uncompyle6.exe", "decompyle3.exe", "pycdc.exe", "pyinstxtractor.exe",
    "jadx.exe", "jadx-gui.exe",
}

FORCE_CHECK_ENV = "LIVEDESK_FORCE_CHECK"

LICENSE_TEXT = f"""{APP_NAME} - SOFTWARE LICENSE (FREE USE & SHARING, NO MODIFICATION)

Copyright (c) 2026 {ORG_NAME}. All rights reserved.

Permission is hereby granted, free of charge, to any person obtaining a
copy of this software and its associated files (the "Software"), to
install, run, use, and share unmodified copies of the Software for
personal or business purposes, on any number of devices, without
charge and without need for further permission.

This is a license to use and share the Software as distributed, not a
transfer of ownership. Nothing in this License grants any right to
modify the Software, charge for it, or access, reproduce, or distribute
its source code, except as expressly stated below.

Using the Software's own built-in configuration and customization
features - including but not limited to appearance, wallpaper choice,
playback options, wallpaper customization, and any other option exposed
through the Software's own Settings screens - does not constitute "modifying the Software" and is
expressly permitted under this License.

Except as expressly permitted above, no person may, without the prior
written consent of {ORG_NAME}:

  (a) modify, adapt, translate, or create derivative works based on
      the Software, other than through the Software's own built-in
      customization features described above;

  (b) reverse engineer, decompile, disassemble, or otherwise attempt
      to derive the source code, structure, or underlying ideas of
      the Software - including through the use of AI-assisted
      decompilation, code-generation, or reverse-engineering tools -
      except to the extent such restriction is prohibited by
      applicable law;

  (c) remove, obscure, or alter any copyright, trademark, or other
      proprietary rights notice contained in or on the Software;

  (d) sell, rent, lease, sublicense, or otherwise charge any third
      party for the Software, or distribute any modified copy of it -
      sharing unmodified copies of the Software free of charge, as
      distributed, remains permitted above; or

  (e) use the Software, or any technical information derived from it,
      to develop, or assist in developing, a competing product or
      service.

  (f) Nothing in this License limits the rights you have under the
      GNU LGPL for the open-source libraries {APP_NAME} uses (Qt, Qt
      WebEngine and FFmpeg), including replacing them with your own
      versions and reverse engineering for the sole purpose of
      debugging such replacements.

The Software is licensed, not sold. {ORG_NAME} retains all right,
title, and interest in and to the Software, including all associated
intellectual property rights. All rights not expressly granted in this
License are reserved.

The Software is provided "AS IS," without warranty of any kind, express
or implied, including but not limited to the warranties of
merchantability, fitness for a particular purpose, and noninfringement.
{ORG_NAME} shall not be liable for any damages arising from the use of,
or inability to use, the Software.

This License terminates automatically, without notice, if you breach
any of its terms. Upon termination, you must immediately cease all use
of the Software and destroy any copies in your possession.
"""


def _is_debugger_present() -> bool:
    try:
        return bool(ctypes.windll.kernel32.IsDebuggerPresent())
    except Exception:
        return False


def _parent_process_name() -> str:
    try:
        import psutil
        return psutil.Process(os.getppid()).name().lower()
    except Exception:
        return ""


def detect_tampering() -> str | None:
    """Returns a human-readable reason if something suspicious was found,
    otherwise None. Only runs for a frozen (packaged) build, unless
    LIVEDESK_FORCE_CHECK=1 is set - e.g. to test the warning
    screen itself without building an exe."""
    if not getattr(sys, "frozen", False) and os.environ.get(FORCE_CHECK_ENV) != "1":
        return None
    if _is_debugger_present():
        return "A debugger is attached to this process."
    parent = _parent_process_name()
    if parent in SUSPICIOUS_PARENT_NAMES:
        return f"Launched from a known reverse-engineering tool ({parent})."
    return None


def show_tamper_warning(reason: str):
    """A full-screen, impossible-to-miss warning, modeled on
    outlook_tools_v2.0's _show_tamper_warning: dark red theme, topmost,
    the window's own close button disabled, only way out is the Exit
    button (which actually exits - this is a dead end, not a dismissable
    nag). Uses plain tkinter, not customtkinter, so it has no dependency
    on the rest of the app and can run before anything else does."""
    import socket
    import tkinter as tk
    from datetime import datetime

    root = tk.Tk()
    root.title(f"{APP_NAME} - Security Warning")
    root.configure(bg="#1a0000")
    try:
        root.state("zoomed")
    except Exception:
        root.geometry("640x480")
    root.attributes("-topmost", True)
    root.resizable(False, False)
    root.protocol("WM_DELETE_WINDOW", lambda: None)

    try:
        host = socket.gethostname()
    except Exception:
        host = "unknown"
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    tk.Label(root, text="⚠", fg="#ff4d4d", bg="#1a0000", font=("Segoe UI", 48)).pack(pady=(70, 0))
    tk.Label(root, text="UNAUTHORIZED ACCESS DETECTED", fg="#ff4d4d", bg="#1a0000",
             font=("Segoe UI", 22, "bold")).pack(pady=(10, 24))

    msg = (
        f"This copy of {APP_NAME} is protected under its software license\n"
        f"(free to use and share unmodified, but not to modify, decompile,\n"
        f"or charge for - see About -> License information).\n\n"
        "An attempt to decompile, reverse-engineer, or tamper with this\n"
        "application has been detected and recorded:\n\n"
        f"     {reason}\n\n"
        "Unauthorized analysis, decompilation, or reproduction of this\n"
        "software - including with the assistance of AI-based tools - is\n"
        "strictly prohibited and may result in disciplinary action and/or\n"
        "legal proceedings to the fullest extent of applicable law."
    )
    tk.Label(root, text=msg, fg="#f2c2c2", bg="#1a0000", font=("Segoe UI", 12), justify="center").pack(padx=40)

    tk.Label(root, text=f"Host: {host}      Time: {stamp}", fg="#8a5050", bg="#1a0000",
             font=("Segoe UI", 10)).pack(pady=(24, 0))

    tk.Button(root, text="EXIT APPLICATION", command=lambda: os._exit(1), bg="#8b0000", fg="white",
              activebackground="#a80000", activeforeground="white",
              font=("Segoe UI", 12, "bold"), width=24, height=2, relief="flat",
              cursor="hand2").pack(pady=40)

    root.mainloop()
