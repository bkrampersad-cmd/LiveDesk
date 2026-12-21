"""
generate_manual.py - Builds "User Manual.pdf" for LiveDesk with reportlab.

    python generate_manual.py

The PDF is generated, never hand-edited: re-run this whenever features
change. The version history is read straight from ui.VERSION_HISTORY so the
manual and the About page can't drift apart. Screenshots come from docs/.
"""
from __future__ import annotations

import os
import sys

from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (Image, KeepTogether, ListFlowable, ListItem, PageBreak, Paragraph,
                                SimpleDocTemplate, Spacer, Table, TableStyle)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from theme import ACCENT, APP_NAME, APP_VERSION, ORG_NAME  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from ui import VERSION_HISTORY  # noqa: E402

OUT = os.path.join(HERE, "User Manual.pdf")
NAVY = HexColor("#1F1A4D")
ACC = HexColor(ACCENT)
BODY_C = HexColor("#2D3048")
MUTED = HexColor("#5A5E72")
LINE = HexColor("#D9DBE8")
TINT = HexColor("#F1EFFF")

H1 = ParagraphStyle("H1", fontName="Helvetica-Bold", fontSize=19, leading=23, textColor=NAVY, spaceBefore=14, spaceAfter=10, keepWithNext=1)
H2 = ParagraphStyle("H2", fontName="Helvetica-Bold", fontSize=13, leading=17, textColor=NAVY,
                    spaceBefore=12, spaceAfter=5, keepWithNext=1)
BODY = ParagraphStyle("Body", fontName="Helvetica", fontSize=10, leading=14.5, textColor=BODY_C, spaceAfter=7)
NOTE = ParagraphStyle("Note", parent=BODY, backColor=TINT, borderColor=LINE, borderWidth=0.6,
                      borderPadding=7, spaceBefore=6, spaceAfter=12)
CAP = ParagraphStyle("Cap", fontName="Helvetica-Oblique", fontSize=8.5, leading=11, textColor=MUTED,
                     alignment=TA_CENTER, spaceBefore=3, spaceAfter=12)
COVER_T = ParagraphStyle("CT", fontName="Helvetica-Bold", fontSize=30, leading=34, textColor=ACC,
                         alignment=TA_CENTER)
COVER_S = ParagraphStyle("CS", fontName="Helvetica", fontSize=14, leading=18, textColor=MUTED,
                         alignment=TA_CENTER)


# Helvetica (WinAnsi) has no "⋯" or "→" - reportlab would silently draw a
# tofu box. DejaVu Sans (bundled in fonts/) renders just those glyphs.
pdfmetrics.registerFont(TTFont("DejaVuSans", os.path.join(HERE, "fonts", "DejaVuSans.ttf")))
_UNI = ("⋯", "→")


def P(text, style=BODY):
    for ch in _UNI:
        text = text.replace(ch, f'<font name="DejaVuSans">{ch}</font>')
    return Paragraph(text, style)


def bullets(items):
    return ListFlowable([ListItem(P(t), leftIndent=12) for t in items],
                        bulletType="bullet", start="•", leftIndent=12, bulletFontSize=9)


def shot(name, width, caption):
    path = os.path.join(HERE, "docs", name)
    if not os.path.exists(path):
        return []
    from PIL import Image as PILImage
    w, h = PILImage.open(path).size
    img = Image(path, width=width, height=width * h / w)
    return [KeepTogether([img, P(caption, CAP)])]


def table(rows, widths):
    t = Table(rows, colWidths=widths)
    t.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 9.5),
        ("FONT", (0, 1), (-1, -1), "Helvetica", 9.5),
        ("TEXTCOLOR", (0, 0), (-1, -1), BODY_C),
        ("BACKGROUND", (0, 0), (-1, 0), TINT),
        ("GRID", (0, 0), (-1, -1), 0.5, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    return t


def cell(text):
    return P(text, ParagraphStyle("cell", parent=BODY, fontSize=9.5, leading=13, spaceAfter=0))


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(MUTED)
    if doc.page > 1:
        canvas.drawString(0.85 * inch, 0.55 * inch, f"{APP_NAME} {APP_VERSION} - User Manual")
        canvas.drawRightString(letter[0] - 0.85 * inch, 0.55 * inch, f"Page {doc.page}")
    canvas.restoreState()


def build():
    s = []
    # ---- cover ----
    s.append(Spacer(1, 1.6 * inch))
    logo = os.path.join(HERE, "logo.png")
    if os.path.exists(logo):
        s.append(Image(logo, width=1.5 * inch, height=1.5 * inch))
        s.append(Spacer(1, 0.3 * inch))
    s += [P(APP_NAME, COVER_T), Spacer(1, 8), P("Live &amp; interactive wallpapers for Windows", COVER_S),
          Spacer(1, 4), P(f"User Manual - version {APP_VERSION}", COVER_S), Spacer(1, 2.2 * inch),
          P(f"© 2026 {ORG_NAME}. All rights reserved.", CAP), PageBreak()]

    # ---- 1 ----
    s.append(P("1. Getting started", H1))  # noqa
    s.append(P(f"{APP_NAME} plays videos, animated GIFs, pictures and live web pages <b>behind your desktop "
               "icons</b>, in place of the normal Windows wallpaper. Web wallpapers are <b>interactive</b>: "
               "they respond to your mouse on the desktop."))
    s.append(bullets([
        "Open LiveDesk from the Start menu. The <b>Library</b> shows every wallpaper you have.",
        "<b>Click a wallpaper</b> to put it on your desktop. The card turns purple and says where it's playing.",
        "The <b>Displays</b> panel at the top lists each screen on its own line: the wallpaper on it, "
        "whether it's running or paused (and why), and a <b>Remove</b> button for that screen.",
        "With more than one screen, choose how they're used with <b>Displays</b> at the top of the Library "
        "(see section 5). <b>Identify</b> shows each screen's number on it.",
        "Close the window when you're done. The wallpaper keeps running and LiveDesk stays in the tray "
        "(bottom-right of the taskbar).",
    ]))
    s += shot("screenshot.png", 6.2 * inch, "The Library. The highlighted card is the wallpaper currently playing.")
    s.append(P("27 wallpapers come built in, so the Library is full from the first start, with no other app or "
               "download needed. See <b>Built-in wallpapers</b> below.", NOTE))

    # ---- 2 ----
    s.append(P("2. Adding wallpapers", H1))
    s.append(P("Use <b>+ Add wallpaper</b> (top right of the Library) or simply drag files onto the window."))
    s.append(table([
        [cell("<b>Add…</b>"), cell("<b>What it accepts</b>"), cell("<b>Notes</b>")],
        [cell("Video, GIF or picture file"), cell("MP4, M4V, MOV, MKV, WebM, AVI, WMV, MPG; GIF; JPG, PNG, "
                                                  "BMP, WebP"),
         cell("Linked where it is (unless Settings says to copy). Don't move or delete the original.")],
        [cell("Web wallpaper folder"), cell("A folder with an <i>index.html</i>"),
         cell("Copied into the library. Interactive.")],
        [cell("Web page address"), cell("Any https:// address"), cell("Needs an internet connection.")],
        [cell("Lively Wallpaper .zip"), cell("Lively packages of type video, GIF, picture, web or URL"),
         cell("App/game wallpapers (Unity, Godot, .exe) aren't supported and are refused with a message.")],
        [cell("Import all wallpapers from Lively Wallpaper"),
         cell("Every wallpaper in an installed Lively (Microsoft Store or regular install)"),
         cell("Your Lively settings for each come too. Running it again skips ones already imported. "
              "LiveDesk also offers this automatically the first time it starts.")],
    ], [1.55 * inch, 2.35 * inch, 2.6 * inch]))
    s.append(Spacer(1, 8))
    s.append(P("Each card's <b>⋯</b> button (or right-click) offers: <b>Preview…</b> (try it in a window first: "
               "the mouse and Customize work there just as on the desktop, and <b>Use as wallpaper</b> applies it), Set as wallpaper, Set on a specific "
               "display, Customize (when the wallpaper has settings), Rename, Refresh thumbnail, Show files, and "
               "Remove from library. Removing a linked video never deletes your original file."))

    # ---- 2b ----
    s.append(P("Built-in wallpapers", H2))
    s.append(table([
        [cell("<b>Wallpaper</b>"), cell("<b>What it does</b>")],
        [cell("Live Sky"), cell("Real sun position for your location (sunrise to starry night) and your real weather: clouds, "
                                "rain, snow, fog, storms. Moving the mouse blows like wind. Customize sets a city, °C/°F, or "
                                "forces a weather/time to preview.")],
        [cell("Ocean Waves"), cell("Sweep the mouse across the water to build a wave; it crashes on the rocks. Click for a big one.")],
        [cell("Galaxy"), cell("A spiral galaxy; the mouse is a gravity well, click for a supernova.")],
        [cell("Code Rain"), cell("Falling code; the mouse lights up and slows the streams, click for a shockwave.")],
        [cell("Particle Field, Ripple Pond"), cell("Push particles around; leave a wake in the water.")],
        [cell("Fluids"), cell("Swirl color with the mouse; click for a supernova burst.")],
        [cell("The Hill"), cell("A clock over a rolling hill; the hill swells under your mouse and a click sends "
                                "a ripple through it.")],
        [cell("Triangles &amp; Light"), cell("A light follows your mouse across low-poly triangles; click to leave "
                                             "a colored light behind.")],
        [cell("Aquarium"), cell("Fish swim in schools and dart away from your cursor; click to sprinkle food.")],
        [cell("Firefly Meadow"), cell("Fireflies gather round your cursor like a lantern; click to scatter them.")],
        [cell("Lava Lamp"), cell("The cursor is a heat lamp that lifts the wax; click to drop in a new blob.")],
        [cell("Sand Garden"), cell("Move the mouse to rake the sand (it slowly settles); click to place a stone.")],
        [cell("Northern Lights"), cell("Aurora over a mountain lake; it bends around the cursor, click for a corona burst.")],
        [cell("Fireworks"), cell("Click to launch a shell that bursts where you clicked; the show also runs on its own.")],
        [cell("Snow Globe"), cell("Shake the mouse quickly to whip up the snow; click for a gust of wind.")],
        [cell("Starfield Warp"), cell("The mouse steers through space; click to jump to hyperspace.")],
        [cell("Aurora Clock, Neon Drift"), cell("A live clock under drifting auroras; a looping video.")],
        [cell("From the Lively collection"), cell("Rain (raindrops on a window), Fluids, Medusae, The Hill, Triangles &amp; Light, Parallax, Periodic Table, "
                                                  "Simple System (live CPU/RAM/network), and the music wallpapers Living Room, "
                                                  "Music TV and Music Tunnel, which react to whatever is playing on your PC. "
                                                  "These keep their authors' licenses (About → Wallpaper credits &amp; licenses).")],
    ], [1.7 * inch, 4.8 * inch]))

    # ---- 3 ----
    s.append(P("3. Interactive wallpapers", H1))
    s.append(P("Web wallpapers receive your mouse whenever the pointer is over the visible desktop: movement "
               "for hover effects and left-clicks. Clicks still reach your desktop icons as normal. Moving the "
               "pointer over an app window never affects the wallpaper behind it."))
    s.append(bullets([
        "<b>Particle Field</b>: the mouse pushes (or pulls) the particles; click for a burst.",
        "<b>Ripple Pond</b>: the pointer leaves a wake in the water; click to drop a stone.",
        "<b>Aurora Clock</b>: the aurora's glow slowly follows the pointer.",
        "<b>Live Sky</b>: sweeping the mouse blows wind - rain and snow slant, clouds race, trees bend.",
        "<b>Ocean Waves</b>, <b>Galaxy</b>, <b>Code Rain</b>, <b>Fluids</b>: see Built-in wallpapers.",
    ]))
    s.append(P("To let one wallpaper just play on its own (Code Rain or Live Sky, say), open its ⋯ menu and untick "
               "<b>React to mouse</b>; its card then says \"mouse off\". To switch mouse input off for every "
               "wallpaper, use Settings → Interactive wallpapers.", NOTE))

    # ---- 4 ----
    s.append(P("4. Customizing a wallpaper", H1))
    s.append(P("Wallpapers that come with settings (all the samples, and many Lively web wallpapers) show "
               "<b>Customize…</b> in their ⋯ menu. Changes apply live and are remembered. "
               "<b>Reset to defaults</b> restores the author's original values."))
    s += shot("customize.png", 3.6 * inch, "Customize panel for Particle Field.")

    # ---- 5 ----
    s.append(P("5. Multiple monitors", H1))
    s.append(P("Choose how displays are used with <b>Displays</b> at the top of the Library. <b>Identify</b> "
               "shows a big number on each screen so you know which is which:"))
    s.append(bullets([
        "<b>Each display has its own</b>: pick a screen's line in the Displays panel (the round button), "
        "then click a wallpaper. Pick <i>All displays</i> to set them all at once. Each line's <b>Remove</b> "
        "clears just that screen.",
        "<b>Same wallpaper on every display</b>: one click sets every screen (a separate copy each).",
        "<b>One wallpaper stretched across all</b>: a single wallpaper over the whole desktop. Fluids and "
        "the other interactive ones flow from one screen into the next.",
    ]))
    s.append(P("Plugging in or removing a monitor, or changing resolution, is picked up automatically. "
               "LiveDesk recognizes each monitor itself (not just Windows' display number, which can change "
               "after sleep), so each screen keeps its own wallpaper."))

    # ---- 6 ----
    s.append(P("6. Settings", H1))
    s += shot("settings.png", 5.6 * inch, "Settings.")
    s.append(table([
        [cell("<b>Setting</b>"), cell("<b>What it does</b>")],
        [cell("Scaling"), cell("<b>Fill</b> crops to cover the screen (default); <b>Fit</b> shows the whole "
                               "picture with black bars; <b>Stretch</b> distorts to fit. Videos, GIFs and pictures.")],
        [cell("Wallpaper sound"), cell("Volume for videos and web pages. Muted by default.")],
        [cell("Render quality"), cell("Graphics. Lower it (75/50/35%) if wallpapers stutter or your graphics card "
                                      "runs hot or loud: web wallpapers draw fewer pixels and look a little softer.")],
        [cell("Frame-rate limit"), cell("Graphics. Caps animations at 60/30/20 frames per second; 30 roughly halves "
                                        "the work. Videos aren't affected.")],
        [cell("Pause when an app is maximized"), cell("Pauses the display that's fully covered.")],
        [cell("Pause when fullscreen"), cell("Pauses while a game, video player or presentation is fullscreen.")],
        [cell("Pause every display"), cell("Pauses all displays when any one is covered.")],
        [cell("Pause on battery"), cell("Saves battery on laptops.")],
        [cell("Start with Windows"), cell("LiveDesk starts in the tray when you sign in and restores your "
                                          "wallpapers.")],
        [cell("When I close this window"), cell("<b>Ask me each time</b> (default): a prompt offers Keep running in tray "
                                               "or Exit LiveDesk. <b>Keep wallpapers running in the tray</b>, or "
                                               "<b>Exit LiveDesk</b>: wallpapers stop and your normal Windows wallpaper "
                                               "comes back. Ticking Remember my choice in the prompt sets this for you.")],
        [cell("Window size and position"), cell("Remembered automatically, including whether the window was maximized.")],
        [cell("Copy added files"), cell("Copies videos/GIFs/pictures into the library instead of linking them.")],
        [cell("Appearance"), cell("Dark, light, or match Windows.")],
        [cell("Reset LiveDesk to defaults"), cell("Puts every setting back to default and brings back any built-in "
                                                  "wallpaper you removed, clearing their customizations. Wallpapers "
                                                  "you added yourself are kept.")],
    ], [2.0 * inch, 4.5 * inch]))

    # ---- 7 ----
    s.append(P("7. Tray icon", H1))
    s.append(P("The first time you close the LiveDesk window it asks whether to keep your wallpapers running in "
               "the tray or exit. If you tick Remember my choice it won't ask again; change your mind any time in "
               "Settings → General → When I close this window."))
    s.append(P("Click the tray icon to open LiveDesk. Right-click for: <b>Pause wallpapers</b> (remembered "
               "across restarts), <b>Remove wallpapers</b> (back to your normal Windows wallpaper), and "
               "<b>Exit</b>. Exiting stops the wallpapers and restores the normal one."))

    # ---- 8 ----
    s.append(P("8. Troubleshooting", H1))
    s.append(table([
        [cell("<b>Problem</b>"), cell("<b>Try this</b>")],
        [cell("Wallpaper shows in front of the icons, or not at all"),
         cell("Exit LiveDesk from the tray and start it again. If Explorer was just restarting, LiveDesk "
              "re-attaches by itself within a few seconds.")],
        [cell("A video won't play"), cell("Some rare codecs aren't supported. Convert to MP4 (H.264) and add it "
                                          "again.")],
        [cell("\"File not found\" on a card"), cell("The original video/picture was moved or deleted. Remove "
                                                    "the card and add the file from its new place.")],
        [cell("Web wallpaper doesn't react to the mouse"),
         cell("Check Settings → Interactive wallpapers is on, and that the pointer is over the desktop itself, "
              "not over a window.")],
        [cell("High CPU/GPU use"), cell("Lower Settings → Graphics (Render quality 50% and 30 fps is a good start), "
                                        "turn on pause-when-maximized, or use a video instead.")],
        [cell("Something else"), cell("Settings → Open log file, and send the log to Kevin.")],
    ], [2.2 * inch, 4.3 * inch]))

    # ---- 9 ----
    s.append(PageBreak())
    s.append(P("9. Version history", H1))
    for ver, date, notes in VERSION_HISTORY:
        s.append(P(f"v{ver} - {date}", H2))
        s.append(bullets(notes))

    s.append(P("10. License", H1))
    s.append(P(f"{APP_NAME} is free to use and share as unmodified copies. Modifying, decompiling or charging "
               f"for it requires permission from {ORG_NAME}. The full license and third-party notices (Qt, Qt "
               "WebEngine/Chromium and FFmpeg, all LGPL) are in LICENSE.md and under About → License "
               "information. The eleven wallpapers from the Lively collection are not covered by that license; each "
               "keeps its own (mostly MIT) license; Rain is licensed for non-commercial use only, listed in LICENSE.md and in the wallpaper's folder. Live Sky's "
               "weather data is by Open-Meteo.com (CC BY 4.0)."))

    doc = SimpleDocTemplate(OUT, pagesize=letter, leftMargin=0.85 * inch, rightMargin=0.85 * inch,
                            topMargin=0.8 * inch, bottomMargin=0.85 * inch, title=f"{APP_NAME} User Manual",
                            author=ORG_NAME)
    doc.build(s, onFirstPage=footer, onLaterPages=footer)
    print("Wrote", OUT)


if __name__ == "__main__":
    build()
