"""Convierte el icono PNG de la app en un .ico de Windows con varios tamaños (B12).

Uso (desde la raíz del repositorio):
    python scripts/make_icon.py src/analizador_makina/assets/icono.png build/icono.ico

Usa Qt (PySide6, ya es dependencia de la app) para redimensionar con buena calidad y
guarda cada tamaño como PNG dentro del .ico (formato admitido desde Windows Vista).
"""
from __future__ import annotations

import os
import struct
import sys

SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def png_to_ico(src: str, dst: str, sizes=SIZES) -> list[int]:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
    from PySide6.QtGui import QGuiApplication, QImage

    if QGuiApplication.instance() is None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        QGuiApplication([])
    img = QImage(src)
    if img.isNull():
        raise ValueError(f"No se pudo leer la imagen: {src}")
    img = img.convertToFormat(QImage.Format_ARGB32)
    if img.width() != img.height():                # centrar en un lienzo cuadrado transparente
        side = max(img.width(), img.height())
        canvas = QImage(side, side, QImage.Format_ARGB32)
        canvas.fill(Qt.transparent)
        from PySide6.QtGui import QPainter

        p = QPainter(canvas)
        p.drawImage((side - img.width()) // 2, (side - img.height()) // 2, img)
        p.end()
        img = canvas
    blobs = []
    used = [s for s in sizes if s <= max(img.width(), 16)] or [16]
    for s in used:
        scaled = img.scaled(s, s, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.WriteOnly)
        scaled.save(buf, "PNG")
        buf.close()
        blobs.append(bytes(ba))
    header = struct.pack("<HHH", 0, 1, len(used))
    offset = 6 + 16 * len(used)
    entries, data = b"", b""
    for s, blob in zip(used, blobs):
        dim = 0 if s >= 256 else s                  # 0 significa 256 en el formato ICO
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(blob), offset + len(data))
        data += blob
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    with open(dst, "wb") as fh:
        fh.write(header + entries + data)
    return used


if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else os.path.join("src", "analizador_makina", "assets", "icono.png")
    dst = sys.argv[2] if len(sys.argv) > 2 else os.path.join("build", "icono.ico")
    print("Icono:", dst, "tamaños", png_to_ico(src, dst))
