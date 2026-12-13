"""Interfaz del actualizador: comprobación en segundo plano, aviso con notas y descarga."""
from __future__ import annotations

import os
import sys
import tempfile
import threading

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QMessageBox, QProgressDialog, QPushButton,
                               QTextBrowser, QVBoxLayout)

from .. import APP_NAME, __version__, platform_utils, updater


class CheckWorker(QThread):
    found = Signal(object)          # ReleaseInfo | None
    failed = Signal(str)

    def __init__(self, cfg, manual: bool, parent=None):
        super().__init__(parent)
        self.cfg, self.manual = cfg, manual

    def run(self):
        try:
            self.found.emit(updater.check(self.cfg, force=self.manual))
        except Exception as e:  # noqa: BLE001  (solo llega aquí en la comprobación manual)
            self.failed.emit(str(e))


class DownloadWorker(QThread):
    progress = Signal(int, int)
    done = Signal(str, str)         # carpeta nueva preparada, error

    def __init__(self, rel, app_dir, parent=None):
        super().__init__(parent)
        self.rel, self.app_dir = rel, app_dir
        self._stop = threading.Event()

    def cancel(self):
        self._stop.set()

    def run(self):
        import requests

        tmp = tempfile.mkdtemp(prefix="am_actualizacion_")
        zip_path = os.path.join(tmp, self.rel.zip_name)
        try:
            if not self.rel.sha_url:
                raise updater.UpdateError("La versión publicada no trae su SHA-256: no se instala sin comprobarla.")
            s = requests.Session()
            r = s.get(self.rel.sha_url, headers={"User-Agent": updater.USER_AGENT}, timeout=20)
            r.raise_for_status()
            expected = updater.parse_sha_file(r.text)
            updater.download(self.rel.zip_url, zip_path, progress=lambda d, t: self.progress.emit(d, t),
                             cancel=self._stop.is_set, session=s)
            updater.verify(zip_path, expected)
            new_dir = updater.extract(zip_path, self.app_dir)
            self.done.emit(new_dir, "")
        except Exception as e:  # noqa: BLE001
            self.done.emit("", str(e))
        finally:
            try:
                os.remove(zip_path)
            except OSError:
                pass


class UpdateDialog(QDialog):
    def __init__(self, rel, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Actualización disponible")
        self.resize(560, 440)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"<h3>Hay una versión nueva: {rel.version}</h3>Tienes la {__version__}. "
                             "Tus datos (biblioteca, escuchadas, comentarios, ajustes, referencias y token de "
                             "Discogs) no se tocan: están fuera de la carpeta del programa."))
        notes = QTextBrowser()
        notes.setOpenExternalLinks(True)
        notes.setMarkdown(rel.notes or "(sin notas)")
        lay.addWidget(notes, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.btn_now = QPushButton("Actualizar ahora")
        self.btn_now.setDefault(True)
        self.btn_now.clicked.connect(self.accept)
        later = QPushButton("Más tarde")
        later.clicked.connect(self.reject)
        row.addWidget(self.btn_now)
        row.addWidget(later)
        lay.addLayout(row)


def start_update(win, rel) -> None:
    """Descarga, verifica, prepara y cede el control al ayudante; luego cierra la app."""
    if not getattr(sys, "frozen", False):
        QMessageBox.information(win, APP_NAME, "Estás ejecutando el código fuente: la actualización automática "
                                "solo funciona en el programa empaquetado.\n\n" + rel.page_url)
        return
    app_dir = platform_utils.app_root()
    prog = QProgressDialog("Descargando la versión nueva...", "Cancelar", 0, 100, win)
    prog.setWindowTitle("Actualizar")
    prog.setMinimumDuration(0)
    prog.setAutoClose(False)
    prog.setAutoReset(False)
    worker = DownloadWorker(rel, app_dir, win)

    def on_progress(done, total):
        if total:
            prog.setValue(int(done * 100 / total))
            prog.setLabelText(f"Descargando la versión nueva... {done / 1e6:.0f} de {total / 1e6:.0f} MB")

    def on_done(new_dir, error):
        prog.close()
        if error:
            QMessageBox.warning(win, APP_NAME, f"No se pudo actualizar:\n{error}\n\nNo se ha cambiado nada.")
            return
        QMessageBox.information(win, APP_NAME, "Descarga comprobada. La aplicación se cerrará, se instalará la "
                                f"versión {rel.version} y se volverá a abrir sola (tarda unos segundos; si "
                                "la nueva no arranca bien, se vuelve a la actual).")
        try:
            updater.launch_helper(new_dir, app_dir)
        except OSError as e:
            QMessageBox.warning(win, APP_NAME, f"No se pudo iniciar el instalador de la actualización:\n{e}")
            return
        win.close()

    worker.progress.connect(on_progress)
    worker.done.connect(on_done)
    prog.canceled.connect(worker.cancel)
    win._update_worker = worker
    worker.start()


def show_result_if_any(win) -> None:
    res = updater.pop_result()
    if not res:
        return
    if res.get("ok"):
        QMessageBox.information(win, APP_NAME, res.get("message") or "Actualizado.")
    else:
        QMessageBox.warning(win, APP_NAME, (res.get("message") or "La actualización falló.") +
                            "\n\nSi quieres, usa 'Copiar informe de errores' y envíalo.")
