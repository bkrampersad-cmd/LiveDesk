"""
gen_icon.py - Rebuilds logo.png and icon.ico from logo.svg (the single
source of truth for the app mark - never hand-edit the PNG/ICO).

    python gen_icon.py
"""
import sys
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

HERE = Path(__file__).resolve().parent


def render(size: int) -> Image.Image:
    r = QSvgRenderer(QByteArray((HERE / "logo.svg").read_bytes()))
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    r.render(p)
    p.end()
    tmp = HERE / f"_tmp_{size}.png"
    img.save(str(tmp))
    out = Image.open(tmp).convert("RGBA")
    out.load()
    tmp.unlink()
    return out


if __name__ == "__main__":
    app = QGuiApplication(sys.argv)
    big = render(512)
    big.save(HERE / "logo.png")
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    render(256).save(HERE / "icon.ico", sizes=[(s, s) for s in sizes])
    print("logo.png + icon.ico written")
