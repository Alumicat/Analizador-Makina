"""Hilos de trabajo: escaneo, análisis (procesos) e identificación online."""
from __future__ import annotations

import logging
import threading
import time

from PySide6.QtCore import QThread, Signal

from .. import config as config_mod, db, library, scanner

log = logging.getLogger("analizador.workers")


class ScanWorker(QThread):
    progress = Signal(int, str)
    finished_scan = Signal(dict)

    def __init__(self, folders: list[str], parent=None):
        super().__init__(parent)
        self.folders = folders
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def run(self):
        conn = db.connect(library.db_path())
        total = {"new": 0, "moved": 0, "same": 0, "updated": 0, "error": 0, "not_found": 0}
        count = 0
        try:
            for f in self.folders:
                def prog(i, path):
                    self.progress.emit(count + i, path)

                st = scanner.scan_folder(conn, f, progress=prog, should_stop=self._stop.is_set)
                count += sum(v for k, v in st.items() if k != "not_found")
                for k, v in st.items():
                    total[k] += v
                if self._stop.is_set():
                    break
        except Exception:  # noqa: BLE001
            log.exception("Error escaneando")
        finally:
            conn.close()
        self.finished_scan.emit(total)


class AnalysisWorker(QThread):
    progress = Signal(int, int, str)
    track_done = Signal(int)
    finished_analysis = Signal(str)

    def __init__(self, cfg: config_mod.Config, folder: str | None = None, parent=None):
        super().__init__(parent)
        self.runner = library.AnalysisRunner(
            library.db_path(), cfg, folder=folder,
            on_progress=lambda d, t, p: self.progress.emit(d, t, p),
            on_result=lambda tid: self.track_done.emit(tid))

    def pause(self):
        self.runner.pause()

    def resume(self):
        self.runner.resume()

    def cancel(self):
        self.runner.cancel()

    @property
    def paused(self):
        return self.runner.paused

    def run(self):
        try:
            reason = self.runner.run()
        except Exception as e:  # noqa: BLE001
            log.exception("Error en el análisis")
            reason = f"error: {e}"
        self.finished_analysis.emit(reason)


class IdentifyWorker(QThread):
    """Identificación online en segundo plano. Sin conexión, reintenta cada minuto.

    Sigue mientras haya análisis en marcha (van apareciendo temas con huella)."""

    track_done = Signal(int)
    status = Signal(str)
    finished_identify = Signal(str)

    def __init__(self, cfg: config_mod.Config, analysis_running=lambda: False, folder: str | None = None,
                 parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.folder = folder
        self.analysis_running = analysis_running
        self._stop = threading.Event()
        self._pause = threading.Event()

    def stop(self):
        self._stop.set()

    def pause(self):
        self._pause.set()

    def resume(self):
        self._pause.clear()

    def run(self):
        from ..online.identify import Identifier

        conn = db.connect(library.db_path())
        result = "terminado"
        try:
            while not self._stop.is_set():
                if self._pause.is_set():
                    time.sleep(0.3)
                    continue
                ident = Identifier(conn, self.cfg)
                if ident.offline:
                    result = "desactivada"
                    break
                pending = len(ident.pending_ids(1_000_000, self.folder))
                if pending:
                    self.status.emit(f"Identificando año online: {pending} pendientes")
                res = ident.process_pending(
                    folder=self.folder,
                    should_stop=lambda: self._stop.is_set() or self._pause.is_set(),
                    on_track=lambda tid: self.track_done.emit(tid))
                if res == "sin conexión":
                    self.status.emit("Sin conexión a internet: se reintentará la identificación en 1 minuto")
                    for _ in range(600):
                        if self._stop.is_set():
                            break
                        time.sleep(0.1)
                    continue
                if res == "detenido":
                    continue
                if self.analysis_running():
                    time.sleep(2)
                    continue
                break
        except Exception as e:  # noqa: BLE001
            log.exception("Error en la identificación")
            result = f"error: {e}"
        finally:
            conn.close()
        self.status.emit("")
        self.finished_identify.emit(result)


class TokenTestWorker(QThread):
    done = Signal(bool, str)

    def __init__(self, token: str, parent=None):
        super().__init__(parent)
        self.token = token

    def run(self):
        from ..online import discogs
        from ..online.http import Client

        conn = db.connect(library.db_path())
        try:
            ok, msg = discogs.test_token(Client(conn, max_retries=1), self.token)
        except Exception as e:  # noqa: BLE001
            ok, msg = False, f"No se pudo comprobar: {e}"
        finally:
            conn.close()
        self.done.emit(ok, msg)
