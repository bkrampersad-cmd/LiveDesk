"""
graphics.py - Settings > Graphics: lets slower graphics cards cope.

Two knobs, applied to every web wallpaper through a small script that
Chromium runs before each page's own code (QWebEngineScript at
DocumentCreation):

    Render quality  (100 / 75 / 50 / 35 %)
        Reports a smaller window.devicePixelRatio to the page. Canvas and
        WebGL wallpapers size their drawing buffers from it, so they render
        fewer pixels and the browser scales the result up to fill the screen:
        a bit softer, much less GPU work. Most wallpapers honour it (all the
        built-in ones do); a page that ignores devicePixelRatio is unaffected.

    Frame-rate limit  (unlimited / 60 / 30 / 20 fps)
        Wraps requestAnimationFrame so animation callbacks run at most N times
        a second. Halving the frame rate roughly halves the GPU/CPU load.

Videos are decoded by the graphics card's video engine and are cheap
already, so they aren't affected. See DECISIONS.md D20.
"""
from __future__ import annotations

import logging

log = logging.getLogger("graphics")
SCRIPT_NAME = "livedesk-graphics"

QUALITY_CHOICES = [("Full (100%)", 1.0), ("High (75%)", 0.75), ("Balanced (50%)", 0.5),
                   ("Low (35%) - for older or integrated graphics", 0.35)]
FPS_CHOICES = [("No limit (match the screen)", 0), ("60 frames per second", 60),
               ("30 frames per second", 30), ("20 frames per second", 20)]


def page_script(scale: float, fps: int) -> str:
    """The JavaScript injected into every wallpaper page."""
    parts = ["(function(){"]
    if scale and scale < 0.999:
        parts.append(f"""
  try {{
    var real = window.devicePixelRatio || 1, s = {scale:.3f};
    Object.defineProperty(window, 'devicePixelRatio', {{ get: function () {{ return real * s; }}, configurable: true }});
  }} catch (e) {{}}""")
    if fps and fps > 0:
        parts.append(f"""
  try {{
    var raf = window.requestAnimationFrame.bind(window), caf = window.cancelAnimationFrame.bind(window);
    var interval = 1000 / {int(fps)}, gate = 0, current = -1, nextId = 1, ids = {{}};
    function allowed(t) {{
      if (t === current) return true;
      if (t >= gate) {{ current = t; gate = t + interval - 2; return true; }}
      return false;
    }}
    window.requestAnimationFrame = function (cb) {{
      var id = nextId++;
      function tick(t) {{
        if (!(id in ids)) return;
        if (allowed(t)) {{ delete ids[id]; cb(t); }} else {{ ids[id] = raf(tick); }}
      }}
      ids[id] = raf(tick);
      return id;
    }};
    window.cancelAnimationFrame = function (id) {{ if (id in ids) {{ caf(ids[id]); delete ids[id]; }} }};
  }} catch (e) {{}}""")
    parts.append("\n})();")
    return "".join(parts)


def apply(profile, cfg: dict) -> None:
    """(Re)installs the graphics script on the wallpaper profile. Pages pick it
    up when they next load; the engine reloads running web wallpapers."""
    from PySide6.QtWebEngineCore import QWebEngineScript

    scripts = profile.scripts()
    for old in scripts.find(SCRIPT_NAME):
        scripts.remove(old)
    scale = float(cfg.get("graphics_scale", 1.0) or 1.0)
    fps = int(cfg.get("fps_limit", 0) or 0)
    if scale >= 0.999 and fps <= 0:
        return
    s = QWebEngineScript()
    s.setName(SCRIPT_NAME)
    s.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
    s.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
    s.setRunsOnSubFrames(True)
    s.setSourceCode(page_script(scale, fps))
    scripts.insert(s)
    log.info("Graphics: render quality %.0f%%, frame limit %s", scale * 100, fps or "none")
