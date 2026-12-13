"""Iconos vectoriales dibujados con QPainter (nítidos a cualquier escala de pantalla).

No se usan caracteres de texto (▷, 🔒...): su aspecto depende de la fuente del
sistema. Las formas se dibujan con trazados y antialiasing; en pantallas de alta
densidad Qt las rasteriza a la resolución real.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

ACCENT = QColor("#e08e00")          # acento de la app (ámbar oscuro: contrasta sobre blanco)
ACCENT_HOVER = QColor("#ffb000")
HOVER_BG = QColor("#fff0c7")
LOCK_ON = QColor("#2f4f7f")         # candado cerrado
LOCK_OFF = QColor("#9aa3ad")        # candado abierto


def play_path(center: QPointF, size: float = 18.0) -> QPainterPath:
    """Triángulo de play de `size` px de alto, centrado ópticamente."""
    h = size
    w = size * 0.86
    x0 = center.x() - w * 0.40       # el centro de masas de un triángulo está a 1/3
    p = QPainterPath()
    p.moveTo(x0, center.y() - h / 2)
    p.lineTo(x0 + w, center.y())
    p.lineTo(x0, center.y() + h / 2)
    p.closeSubpath()
    return p


def pause_path(center: QPointF, size: float = 18.0) -> QPainterPath:
    """Dos barras de pausa de `size` px de alto."""
    h = size * 0.9
    bw = size * 0.28
    gap = size * 0.22
    p = QPainterPath()
    for x in (center.x() - gap / 2 - bw, center.x() + gap / 2):
        p.addRoundedRect(QRectF(x, center.y() - h / 2, bw, h), 1.5, 1.5)
    return p


def draw_play_button(painter: QPainter, rect: QRectF, pause: bool, hover: bool, size: float = 18.0) -> None:
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    c = QPointF(rect.center())
    if hover:
        r = size * 0.85
        painter.setPen(Qt.NoPen)
        painter.setBrush(HOVER_BG)
        painter.drawEllipse(c, r, r)
    color = ACCENT_HOVER if hover else ACCENT
    path = pause_path(c, size) if pause else play_path(c, size)
    # borde redondeado del mismo color: esquinas suaves sin perder tamaño
    painter.setPen(QPen(color.darker(115) if hover else color, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(color)
    painter.drawPath(path)
    painter.restore()


def lock_path(rect: QRectF, closed: bool) -> tuple[QPainterPath, QPainterPath]:
    """(cuerpo, arco) de un candado que cabe en rect."""
    w, h = rect.width(), rect.height()
    bw, bh = w * 0.78, h * 0.50
    body = QPainterPath()
    bx = rect.left() + (w - bw) / 2
    by = rect.bottom() - bh
    body.addRoundedRect(QRectF(bx, by, bw, bh), 2, 2)
    shackle = QPainterPath()
    sw = bw * 0.62
    sx = rect.left() + (w - sw) / 2
    top = rect.top() + 1
    shackle.moveTo(sx, by)
    if closed:
        shackle.lineTo(sx, top + sw / 2)
        shackle.arcTo(QRectF(sx, top, sw, sw), 180, -180)
        shackle.lineTo(sx + sw, by)
    else:                    # abierto: la patilla derecha queda fuera del cuerpo
        shackle.lineTo(sx, top + sw / 2 + 2)
        shackle.arcTo(QRectF(sx, top + 2, sw, sw), 180, -180)
        shackle.lineTo(sx + sw, top + sw / 2 + 5)
    return body, shackle


def draw_lock(painter: QPainter, rect: QRectF, closed: bool) -> None:
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    color = LOCK_ON if closed else LOCK_OFF
    body, shackle = lock_path(rect, closed)
    painter.setPen(QPen(color, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(Qt.NoBrush)
    painter.drawPath(shackle)
    painter.setPen(Qt.NoPen)
    painter.setBrush(color)
    painter.drawPath(body)
    painter.restore()


def make_icon(kind: str, size: int = 18) -> QIcon:
    """QIcon con versiones a 1x, 2x y 3x ('play', 'pause', 'lock', 'unlock')."""
    icon = QIcon()
    box = size + 6
    for scale in (1, 2, 3):
        pm = QPixmap(box * scale, box * scale)
        pm.setDevicePixelRatio(scale)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        rect = QRectF(0, 0, box, box)
        if kind in ("play", "pause"):
            draw_play_button(p, rect, kind == "pause", False, size)
        else:
            draw_lock(p, rect.adjusted(4, 3, -4, -3), kind == "lock")
        p.end()
        icon.addPixmap(pm)
    return icon
