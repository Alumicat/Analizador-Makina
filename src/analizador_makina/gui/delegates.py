"""Delegados de la tabla: casilla Escuchada grande y selector de género."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygon
from PySide6.QtWidgets import QComboBox, QStyledItemDelegate, QStyle

BOX = 24          # lado de la casilla, en píxeles (B3: al menos 24 px)
GREEN = QColor("#2e9e44")


class ListenedDelegate(QStyledItemDelegate):
    """Casilla de 24 px. Marcada: toda la celda verde y una ✓ blanca gruesa."""

    def paint(self, painter: QPainter, option, index):
        checked = index.data(Qt.CheckStateRole) in (Qt.Checked, 2)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        r = option.rect
        if checked:
            painter.fillRect(r, GREEN)
        elif option.state & QStyle.State_Selected:
            painter.fillRect(r, option.palette.highlight())
        box = QRect(r.center().x() - BOX // 2, r.center().y() - BOX // 2, BOX, BOX)
        if checked:
            painter.setPen(QPen(QColor("#ffffff"), 2))
            painter.setBrush(QColor("#1f7a33"))
            painter.drawRoundedRect(box, 4, 4)
            pen = QPen(QColor("#ffffff"), 4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            painter.setPen(pen)
            x, y = box.x(), box.y()
            painter.drawPolyline(QPolygon([QPoint(x + 5, y + 12), QPoint(x + 10, y + 18),
                                  QPoint(x + 19, y + 6)]))
        else:
            painter.setPen(QPen(QColor("#666666"), 2))
            painter.setBrush(QColor("#ffffff"))
            painter.drawRoundedRect(box, 4, 4)
        painter.restore()

    def sizeHint(self, option, index):
        s = super().sizeHint(option, index)
        s.setHeight(max(s.height(), BOX + 6))
        s.setWidth(max(s.width(), BOX + 12))
        return s


class GenreDelegate(QStyledItemDelegate):
    """Edición del género con la lista del usuario (se puede escribir otro)."""

    def __init__(self, genres_fn, parent=None):
        super().__init__(parent)
        self.genres_fn = genres_fn

    def createEditor(self, parent, option, index):
        cb = QComboBox(parent)
        cb.setEditable(True)
        cb.addItem("")
        cb.addItems(self.genres_fn())
        return cb

    def setEditorData(self, editor, index):
        editor.setCurrentText(index.data(Qt.EditRole) or "")

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentText(), Qt.EditRole)
