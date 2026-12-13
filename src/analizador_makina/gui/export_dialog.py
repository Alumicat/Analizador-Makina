"""Exportar selección: elegir destino, copiar con progreso y cancelar, resumen final."""
from __future__ import annotations

import os
import threading

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QProgressDialog, QPushButton, QVBoxLayout)

from .. import APP_NAME, config as config_mod, db, library, platform_utils

TAGS_TEXT = ("Añadir la información de Analizador Makina como etiquetas (año, género, BPM, tonalidad, tipo y "
             "comentario) en las copias. Los originales no se modifican")


class ExportOptionsDialog(QDialog):
    def __init__(self, cfg, n_tracks: int, n_wav: int, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.setWindowTitle("Exportar selección")
        self.resize(560, 220)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"Se <b>copiarán</b> {n_tracks} temas a la carpeta que elijas. Los originales no se "
                             "mueven ni se tocan, y en el destino nunca se sobrescribe nada (si un nombre ya "
                             "existe se añade un número)."))
        row = QHBoxLayout()
        self.ed_dest = QLineEdit(cfg.export_dir)
        self.ed_dest.setPlaceholderText("Carpeta de destino")
        b = QPushButton("Elegir...")
        b.clicked.connect(self._choose)
        row.addWidget(self.ed_dest, 1)
        row.addWidget(b)
        lay.addLayout(row)
        self.chk_tags = QCheckBox(TAGS_TEXT)
        self.chk_tags.setChecked(True)
        self.chk_tags.setStyleSheet("QCheckBox { spacing: 8px }")
        lay.addWidget(self.chk_tags)
        if n_wav:
            w = QLabel(f"⚠ {n_wav} archivos WAV: se copian sin etiquetas (el formato WAV no las admite de forma "
                       "fiable en los programas de DJ).")
            w.setWordWrap(True)
            w.setStyleSheet("color:#7a4a00")
            lay.addWidget(w)
        for i in range(lay.count()):
            wd = lay.itemAt(i).widget()
            if isinstance(wd, QLabel):
                wd.setWordWrap(True)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Exportar")
        bb.button(QDialogButtonBox.Cancel).setText("Cancelar")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _choose(self):
        d = QFileDialog.getExistingDirectory(self, "Carpeta de destino", self.ed_dest.text() or "")
        if d:
            self.ed_dest.setText(os.path.normpath(d))

    def _ok(self):
        d = self.ed_dest.text().strip()
        if not d:
            QMessageBox.information(self, APP_NAME, "Elige la carpeta de destino.")
            return
        self.cfg.export_dir = d
        config_mod.save(self.cfg)
        self.accept()


class ExportWorker(QThread):
    progress = Signal(int, int, str)
    finished_export = Signal(object)

    def __init__(self, ids, dest, with_tags, parent=None):
        super().__init__(parent)
        self.ids, self.dest, self.with_tags = ids, dest, with_tags
        self._stop = threading.Event()

    def cancel(self):
        self._stop.set()

    def run(self):
        from .. import export

        conn = db.connect(library.db_path())
        try:
            res = export.export_tracks(conn, self.ids, self.dest, self.with_tags,
                                       progress=lambda i, n, name: self.progress.emit(i, n, name),
                                       cancel=self._stop.is_set)
        except Exception as e:  # noqa: BLE001
            res = export.ExportResult(errors=[f"Error inesperado: {e}"])
        finally:
            conn.close()
        self.finished_export.emit(res)


def run_export(parent, conn, cfg, ids: list[int]):
    if not ids:
        QMessageBox.information(parent, APP_NAME, "Selecciona primero los temas que quieres exportar.")
        return
    rows = [db.get_track(conn, i) for i in ids]
    n_wav = sum(1 for r in rows if r and (r["ext"] or "").lower() == "wav")
    dlg = ExportOptionsDialog(cfg, len(ids), n_wav, parent)
    if not dlg.exec():
        return
    dest, with_tags = cfg.export_dir, dlg.chk_tags.isChecked()
    prog = QProgressDialog("Copiando...", "Cancelar", 0, len(ids), parent)
    prog.setWindowTitle("Exportar selección")
    prog.setMinimumDuration(0)
    prog.setAutoClose(False)
    prog.setAutoReset(False)
    worker = ExportWorker(ids, dest, with_tags, parent)
    worker.progress.connect(lambda i, n, name: (prog.setValue(i), prog.setLabelText(f"Copiando {i + 1} de {n}\n{name}")))
    prog.canceled.connect(worker.cancel)

    def done(res):
        prog.close()
        lines = [f"Copiados: {res.copied}"]
        if with_tags:
            lines.append(f"Con etiquetas: {res.tagged}")
            if res.untagged_wav:
                lines.append(f"WAV copiados sin etiquetas: {res.untagged_wav}")
        lines.append(f"Errores: {len(res.errors)}")
        if res.cancelled:
            lines.append("\nCancelado: lo ya copiado se queda en el destino.")
        if res.errors:
            lines.append("\n" + "\n".join(res.errors[:15]) + ("\n..." if len(res.errors) > 15 else ""))
        box = QMessageBox(parent)
        box.setWindowTitle("Exportar selección")
        box.setText("\n".join(lines))
        open_btn = box.addButton("Abrir carpeta de destino", QMessageBox.ActionRole)
        box.addButton("Cerrar", QMessageBox.AcceptRole)
        box.exec()
        if box.clickedButton() is open_btn:
            platform_utils.open_folder(dest)

    worker.finished_export.connect(done)
    parent._export_worker = worker          # que no lo recoja el recolector
    worker.start()
