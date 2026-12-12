"""Panel "Revisar años": temas con candidatas de confianza media.

Cada fila muestra la mejor candidata. Se acepta con un clic (botón de la fila)
o en bloque sobre los temas marcados. Lo aceptado pasa a año manual.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel,
                               QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from .. import db, review
from .table_model import fmt_duration

COLS = ["", "Artista", "Título", "Duración", "Mejor candidata", "Otras", ""]


class ReviewDialog(QDialog):
    changed = Signal(int)            # track_id modificado
    show_requested = Signal(int)     # ver el tema en la tabla principal

    def __init__(self, conn, parent=None):
        super().__init__(parent)
        self.conn = conn
        self.setWindowTitle("Revisar años")
        self.resize(1000, 600)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(
            "Temas cuyo año no se pudo confirmar con seguridad. La <b>mejor candidata</b> es la de más "
            "confianza (si varias empatan, la edición más antigua). Al aceptarla queda como año "
            "<b>manual</b> y ningún análisis posterior la cambia. Doble clic en una fila para ver el tema "
            "y todas sus candidatas."))
        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        hh.setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.cellDoubleClicked.connect(self._open_row)
        lay.addWidget(self.table, 1)

        row = QHBoxLayout()
        self.lbl = QLabel()
        row.addWidget(self.lbl, 1)
        b_all = QPushButton("Marcar todos")
        b_all.clicked.connect(lambda: self._check_all(True))
        b_none = QPushButton("Desmarcar todos")
        b_none.clicked.connect(lambda: self._check_all(False))
        self.b_accept = QPushButton("✔ Aceptar la mejor en los marcados")
        self.b_accept.clicked.connect(self.accept_checked)
        b_close = QPushButton("Cerrar")
        b_close.clicked.connect(self.close)
        for b in (b_all, b_none, self.b_accept, b_close):
            row.addWidget(b)
        lay.addLayout(row)
        self.ids: list[int] = []
        self.reload()

    # ---------------------------------------------------------------- datos
    def reload(self):
        self.ids = review.review_ids(self.conn)
        self.table.setRowCount(len(self.ids))
        for i, tid in enumerate(self.ids):
            t = db.get_track(self.conn, tid)
            ranked = review.rank(db.get_candidates(self.conn, tid))
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            chk.setCheckState(Qt.Unchecked)
            self.table.setItem(i, 0, chk)
            vals = [t["artist"] or "", t["title"] or t["filename"], fmt_duration(t["duration"]),
                    review.describe(ranked[0]) if ranked else "(sin candidatas)",
                    ", ".join(str(c["year"]) for _, c in ranked[1:6]) + (" …" if len(ranked) > 6 else "")]
            for j, v in enumerate(vals, start=1):
                it = QTableWidgetItem(v)
                it.setToolTip(v)
                self.table.setItem(i, j, it)
            b = QPushButton("Aceptar")
            b.setEnabled(bool(ranked))
            b.setToolTip("Aceptar la mejor candidata de este tema")
            b.clicked.connect(lambda _=False, tid=tid: self.accept_ids([tid]))
            self.table.setCellWidget(i, 6, b)
        self.table.resizeColumnToContents(0)
        self.table.resizeColumnToContents(3)
        self.lbl.setText(f"{len(self.ids)} temas por revisar")
        self.b_accept.setEnabled(bool(self.ids))

    def checked_ids(self) -> list[int]:
        out = [self.ids[i] for i in range(self.table.rowCount())
               if self.table.item(i, 0).checkState() == Qt.Checked]
        if not out:   # sin casillas: lo seleccionado
            out = [self.ids[r.row()] for r in self.table.selectionModel().selectedRows()]
        return out

    def _check_all(self, val: bool):
        for i in range(self.table.rowCount()):
            self.table.item(i, 0).setCheckState(Qt.Checked if val else Qt.Unchecked)

    # ---------------------------------------------------------------- acciones
    def accept_checked(self, confirm: bool = True):
        ids = self.checked_ids()
        if not ids:
            QMessageBox.information(self, "Revisar años", "Marca (o selecciona) los temas a aceptar.")
            return
        if confirm and len(ids) > 1:
            r = QMessageBox.question(
                self, "Revisar años",
                f"¿Aceptar la mejor candidata en {len(ids)} temas?\n"
                "Quedarán como año manual (se puede cambiar después a mano).")
            if r != QMessageBox.Yes:
                return
        self.accept_ids(ids)

    def accept_ids(self, ids: list[int]):
        done, skipped = review.accept_best(self.conn, ids)
        for tid in ids:
            self.changed.emit(tid)
        self.reload()
        if skipped:
            QMessageBox.information(self, "Revisar años",
                                    f"Aceptados: {done}. Omitidos: {skipped} (sin candidatas o con año manual).")

    def _open_row(self, row, _col):
        if 0 <= row < len(self.ids):
            self.show_requested.emit(self.ids[row])
