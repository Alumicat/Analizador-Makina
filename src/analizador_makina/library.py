"""Lógica de biblioteca: aplicar resultados, recalcular y motor de análisis.

Sin dependencias de Qt, para poder probarlo y usarlo desde la línea de comandos.
"""
from __future__ import annotations

import json
import logging
import multiprocessing
import os
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from typing import Callable

from . import analysis, config as config_mod, db, platform_utils, vocal

log = logging.getLogger("analizador.library")


def db_path() -> str:
    return os.path.join(platform_utils.data_dir(), "biblioteca.sqlite")


def user_model_path() -> str:
    return os.path.join(platform_utils.data_dir(), "modelo_vocal_usuario.json")


def base_model_path() -> str:
    return platform_utils.resource_path("models", "vocal_base.json")


def load_classifier() -> vocal.VocalClassifier | None:
    """Modelo del usuario (calibración) > modelo base incluido > ninguno.

    Sin modelo entrenado no se clasifica melodía/vocal: el tipo queda vacío y la
    interfaz pide calibrar. Unas reglas sin entrenar darían resultados engañosos.
    """
    for p in (user_model_path(), base_model_path()):
        if os.path.exists(p):
            try:
                clf = vocal.VocalClassifier.load(p)
                if clf.trained_on > 0:
                    return clf
            except (OSError, ValueError, TypeError) as e:
                log.warning("Modelo de voz dañado (%s): %s", p, e)
    return None


def load_base_classifier() -> vocal.VocalClassifier | None:
    """Solo el modelo base incluido en la app (nunca el del usuario)."""
    p = base_model_path()
    if os.path.exists(p):
        try:
            clf = vocal.VocalClassifier.load(p)
            return clf if clf.trained_on > 0 else None
        except (OSError, ValueError, TypeError) as e:
            log.warning("Modelo base dañado: %s", e)
    return None


def apply_analysis(conn, track_id: int, res: dict, cfg: config_mod.Config,
                   clf: vocal.VocalClassifier | None, commit: bool = True) -> None:
    """Guarda el análisis y actualiza BPM, tono y tipo, salvo los manuales.
    Una fila completa no se toca (ni su análisis)."""
    if db.is_locked(conn, track_id):
        return
    inp = vocal.track_inputs(res.get("vocal_features"), res.get("embedding"),
                             res.get("seg_features"), res.get("seg_embeddings"))
    prob = vocal.predict_track(clf, inp) if clf is not None else None
    res["vocal_prob"] = prob
    db.save_analysis(conn, track_id, res, commit=False)
    bpm = analysis_bpm(res.get("bpm_raw"), cfg)
    if bpm is not None:
        db.set_field(conn, track_id, "bpm", bpm, "analysis", commit=False)
    if res.get("key"):
        db.set_field(conn, track_id, "musical_key", res["key"], "analysis", commit=False)
    vt = vocal.decide(prob, cfg.vocal_threshold, cfg.doubt_low, cfg.doubt_high)
    if vt is not None:
        db.set_field(conn, track_id, "vtype", vt, "analysis", commit=False)
    if res.get("duration"):
        conn.execute("UPDATE tracks SET duration=COALESCE(duration, ?) WHERE id=?", (res["duration"], track_id))
    _audio_genre(conn, track_id, inp, res.get("bpm_raw"), cfg)
    if commit:
        conn.commit()


def _audio_genre(conn, track_id, inp, bpm_raw, cfg, model=None) -> None:
    """Género sugerido por el audio, solo si la calibración lo activó (validación > 80 %)."""
    from . import genre_model

    model = model if model is not None else genre_model.load_active()
    if model is None:
        return
    g = model.predict(genre_model.inputs_with_bpm(inp, analysis_bpm(bpm_raw, cfg)))
    if g:
        genre_model.set_audio_genre(conn, track_id, g[0])


def analysis_bpm(bpm_raw, cfg) -> float | None:
    from .tempo import fold_bpm

    return fold_bpm(bpm_raw, cfg.bpm_min, cfg.bpm_max)


def track_inputs_from_row(r) -> dict:
    keys = r.keys() if hasattr(r, "keys") else []
    segs = db.segs_from_blob(r["seg_embeddings"]) if "seg_embeddings" in keys else None
    sf = json.loads(r["seg_features"]) if "seg_features" in keys and r["seg_features"] else None
    return vocal.track_inputs(json.loads(r["vocal_features"] or "{}"), db.emb_from_blob(r["embedding"]), sf, segs)


def recompute_from_analysis(conn, cfg: config_mod.Config, clf: vocal.VocalClassifier | None) -> int:
    """Tras cambiar umbral, zona de dudosos, rango de BPM o modelo: recalcula sin volver a analizar.
    Las filas completas no se recalculan."""
    from . import genre_model

    gmodel = genre_model.load_active()
    n = 0
    for r in conn.execute("""SELECT a.track_id, a.bpm_raw, a.vocal_features, a.embedding, a.seg_embeddings,
                                    a.seg_features
                             FROM analysis a JOIN tracks t ON t.id=a.track_id WHERE t.locked=0""").fetchall():
        prob = vocal.predict_track(clf, track_inputs_from_row(r)) if clf is not None else None
        conn.execute("UPDATE analysis SET vocal_prob=? WHERE track_id=?", (prob, r["track_id"]))
        conn.execute("UPDATE tracks SET vocal_prob=? WHERE id=?", (prob, r["track_id"]))
        bpm = analysis_bpm(r["bpm_raw"], cfg)
        if bpm is not None:
            db.set_field(conn, r["track_id"], "bpm", bpm, "analysis", commit=False)
        vt = vocal.decide(prob, cfg.vocal_threshold, cfg.doubt_low, cfg.doubt_high)
        if vt is not None:
            db.set_field(conn, r["track_id"], "vtype", vt, "analysis", commit=False)
        if gmodel is not None:
            _audio_genre(conn, r["track_id"], track_inputs_from_row(r), r["bpm_raw"], cfg, gmodel)
        n += 1
    conn.commit()
    return n


def old_analysis_ids(conn) -> list[int]:
    """Temas analizados con una versión anterior (sin segmentos)."""
    return [r[0] for r in conn.execute(
        "SELECT a.track_id FROM analysis a JOIN tracks t ON t.id=a.track_id "
        "WHERE a.analysis_version < ? AND t.status='ok'", (db.ANALYSIS_VERSION,))]


class AnalysisRunner:
    """Analiza la cola 'analyze' con varios procesos. Pausa, reanudación y cancelación.

    on_progress(done, total, path) y on_result(track_id) se llaman desde el hilo
    del runner. La escritura en la base de datos la hace solo este hilo.
    """

    def __init__(self, database: str, cfg: config_mod.Config, folder: str | None = None,
                 on_progress: Callable[[int, int, str], None] | None = None,
                 on_result: Callable[[int], None] | None = None,
                 on_finished: Callable[[str], None] | None = None,
                 workers: int | None = None):
        self.database = database
        self.cfg = cfg
        self.folder = folder
        self.on_progress = on_progress
        self.on_result = on_result
        self.on_finished = on_finished
        self.workers = workers or platform_utils.cpu_workers(cfg.workers)
        self._pause = threading.Event()
        self._cancel = threading.Event()
        self.done = 0
        self.errors = 0
        self.total = 0

    def pause(self):
        self._pause.set()

    def resume(self):
        self._pause.clear()

    def cancel(self):
        self._cancel.set()
        self._pause.clear()

    @property
    def paused(self):
        return self._pause.is_set()

    def run(self) -> str:
        conn = db.connect(self.database)
        clf = load_classifier()
        self.total = db.count_pending(conn, "analyze", self.folder)
        if self.total == 0:
            if self.on_finished:
                self.on_finished("nada")
            return "nada"
        reason = "terminado"
        in_flight: dict = {}
        # 'spawn' como en Windows, también en Linux: mismo comportamiento en las pruebas
        ctx = multiprocessing.get_context("spawn")

        def new_pool():
            return ProcessPoolExecutor(max_workers=self.workers, initializer=analysis.worker_init,
                                       mp_context=ctx)

        ex = new_pool()
        restarts = 0
        queued: list[int] = []
        suspects: list[int] = []
        submitted: set[int] = set()
        try:
            while True:
                if self._cancel.is_set():
                    reason = "cancelado"
                    break
                broken = False
                # llenar la tubería si no está en pausa
                if not self._pause.is_set():
                    # Tras una caída, los sospechosos se analizan de uno en uno
                    if suspects:
                        source, limit = suspects, (0 if in_flight else 1)
                    else:
                        if not queued:
                            queued = [t for t in db.next_tasks(conn, "analyze", self.workers * 4, self.folder)
                                      if t not in submitted]
                        source, limit = queued, self.workers * 2
                    while source and len(in_flight) < limit:
                        tid = source.pop(0)
                        row = db.get_track(conn, tid)
                        if row is None or row["status"] == "not_found" or row["locked"]:
                            # fila completa: no se analiza ni se reanaliza
                            db.task_done(conn, tid, "analyze")
                            continue
                        submitted.add(tid)
                        try:
                            fut = ex.submit(analysis.analyze_file, tid, row["path"], row["duration"],
                                            list(self.cfg.fragment_positions), float(self.cfg.fragment_seconds))
                        except BrokenProcessPool:
                            source.insert(0, tid)
                            submitted.discard(tid)
                            broken = True
                            break
                        in_flight[fut] = (tid, row["path"], bool(suspects) or source is suspects)
                if not in_flight and not broken:
                    if self._pause.is_set():
                        time.sleep(0.2)
                        continue
                    if not suspects:
                        break
                if in_flight:
                    finished, _ = wait(list(in_flight), timeout=0.3, return_when=FIRST_COMPLETED)
                else:
                    finished = []
                crashed: list[tuple[int, str, bool]] = []
                for fut in finished:
                    tid, path, solo = in_flight.pop(fut)
                    try:
                        res = fut.result()
                    except BrokenProcessPool:
                        broken = True
                        crashed.append((tid, path, solo))
                        continue
                    except Exception as e:  # noqa: BLE001
                        res = {"track_id": tid, "error": f"{type(e).__name__}: {e}"}
                    self._store(conn, tid, path, res, clf)
                    self.done += 1
                    if self.on_progress:
                        self.on_progress(self.done, self.total, path)
                if broken:
                    restarts += 1
                    crashed += [(tid, path, solo) for tid, path, solo in in_flight.values()]
                    in_flight.clear()
                    for tid, path, solo in crashed:
                        submitted.discard(tid)
                        if solo:
                            # se estaba analizando solo: este tema es el que tumba el proceso
                            self.errors += 1
                            msg = "Este archivo hace que el análisis se cierre (¿archivo dañado?)"
                            log.warning("%s: %s", msg, path)
                            db.mark_status(conn, tid, "error", msg, commit=False)
                            db.task_failed(conn, tid, "analyze", msg, retry_in=None)
                            self.done += 1
                            if self.on_progress:
                                self.on_progress(self.done, self.total, path)
                        elif tid not in suspects:
                            suspects.append(tid)
                    queued.clear()
                    log.warning("Pool de análisis roto; reiniciando (%d). Sospechosos: %d", restarts, len(suspects))
                    ex.shutdown(wait=False, cancel_futures=True)
                    if restarts > 50:
                        reason = "error: los procesos de análisis se cierran una y otra vez"
                        break
                    ex = new_pool()
        finally:
            if self._cancel.is_set():
                for fut in in_flight:
                    fut.cancel()
            ex.shutdown(wait=True, cancel_futures=True)
        conn.close()
        if self.on_finished:
            self.on_finished(reason)
        return reason

    def _store(self, conn, tid: int, path: str, res: dict, clf) -> None:
        if res.get("error"):
            self.errors += 1
            log.warning("Error analizando %s: %s\n%s", path, res["error"], res.get("traceback", ""))
            db.mark_status(conn, tid, "error", res["error"], commit=False)
            db.task_failed(conn, tid, "analyze", res["error"], retry_in=None)
        else:
            apply_analysis(conn, tid, res, self.cfg, clf, commit=False)
            if res.get("fp_error"):
                log.warning("fpcalc falló en %s: %s", path, res["fp_error"])
            db.task_done(conn, tid, "analyze", commit=False)
            conn.commit()
            try:
                from .scanner import recover_by_fingerprint

                kept = recover_by_fingerprint(conn, tid)
                if kept:
                    tid = kept
            except Exception as e:  # noqa: BLE001
                log.warning("Recuperación por huella falló: %s", e)
        conn.commit()
        if self.on_result:
            self.on_result(tid)


def enqueue_reanalysis(conn, track_ids: list[int]) -> int:
    """Reanálisis a petición del usuario (lo manual sigue mandando).
    Las filas completas se saltan. Devuelve cuántas se saltaron."""
    ids, skipped = db.split_locked(conn, track_ids)
    db.enqueue(conn, ids, "analyze", force=True, priority=5)
    return skipped
