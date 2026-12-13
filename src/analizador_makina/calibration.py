"""Calibración con temas de referencia de cada usuario.

Qué hace:
- Mide el acierto de melodía/vocal, el error de BPM, los años que coinciden con
  lo identificado y cuántos quedaron sin identificar.
- Propone: reentrenar el clasificador de voz con las referencias (partiendo del
  modelo actual), el umbral de vocal y el rango de BPM para el plegado.

Qué NO hace: no mejora la identificación del año ni el modelo YAMNet de base.
Con menos de 20 temas el resultado es orientativo. Nada se aplica sin confirmar.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, field

import numpy as np

from . import validation, config as config_mod, db, library, scanner, vocal

MIN_REFS = 10
RECOMMENDED_REFS = 20
MIN_PER_CLASS = 5
BPM_MARGIN = 0.10


def add_reference_files(conn, paths: list[str]) -> list[int]:
    """Añade temas sueltos como referencia. No se mueven ni se copian."""
    ids = []
    for p in paths:
        tid, what = scanner.register_file(conn, p)
        if tid is None:
            continue
        conn.execute("UPDATE tracks SET is_reference=1 WHERE id=?", (tid,))
        db.enqueue(conn, [tid], "analyze", priority=10)
        db.enqueue(conn, [tid], "identify", priority=10)
        ids.append(tid)
    conn.commit()
    return ids


def remove_reference(conn, track_id: int) -> None:
    """Deja de ser referencia; el tema y sus datos siguen en la biblioteca."""
    conn.execute("UPDATE tracks SET is_reference=0 WHERE id=?", (track_id,))
    conn.commit()


def confirm_field(conn, track_id: int, field_name: str, value) -> None:
    """Guarda el dato real de una referencia como manual y verificado."""
    db.set_field(conn, track_id, field_name, value, "manual")
    db.set_verified(conn, track_id, field_name, True)


@dataclass
class Report:
    n_refs: int = 0
    n_analyzed: int = 0
    type_total: int = 0
    melodic_total: int = 0
    melodic_ok: int = 0
    vocal_total: int = 0
    vocal_ok: int = 0
    bpm_total: int = 0
    bpm_mae: float | None = None
    bpm_octave_errors: int = 0
    year_total: int = 0
    year_match: int = 0
    unidentified: int = 0
    # propuestas
    proposed_classifier: vocal.VocalClassifier | None = None
    proposed_threshold: float | None = None
    current_accuracy: float | None = None      # modelo actual sobre las referencias
    heldout_accuracy: float | None = None      # reentrenado, solo temas apartados
    validation: object | None = None           # validation.ValidationResult del modo elegido
    mode_results: dict = field(default_factory=dict)   # modo -> ValidationResult
    chosen_mode: str | None = None
    library_distribution: dict | None = None   # resto de la biblioteca con el modelo propuesto
    old_refs: int = 0
    proposed_bpm_min: float | None = None
    proposed_bpm_max: float | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def melodic_pct(self):
        return 100.0 * self.melodic_ok / self.melodic_total if self.melodic_total else None

    @property
    def vocal_pct(self):
        return 100.0 * self.vocal_ok / self.vocal_total if self.vocal_total else None

    def as_text(self) -> str:
        def pct(v):
            return "—" if v is None else f"{v:.0f} %"

        lines = [f"Temas de referencia usados: {self.n_analyzed} de {self.n_refs}"]
        lines += [f"⚠ {w}" for w in self.warnings]
        lines.append("")
        lines.append(f"Melodía: {self.melodic_ok}/{self.melodic_total} aciertos ({pct(self.melodic_pct)})")
        lines.append(f"Vocal: {self.vocal_ok}/{self.vocal_total} aciertos ({pct(self.vocal_pct)})")
        if self.bpm_total:
            lines.append(f"BPM: error medio {self.bpm_mae:.1f} BPM en {self.bpm_total} temas"
                         + (f" ({self.bpm_octave_errors} con error de mitad/doble)" if self.bpm_octave_errors else ""))
        else:
            lines.append("BPM: sin datos verificados")
        lines.append(f"Año: {self.year_match}/{self.year_total} coinciden con lo identificado; "
                     f"{self.unidentified} sin identificar")
        return "\n".join(lines)


def _ref_rows(conn):
    return conn.execute(
        """SELECT t.*, a.bpm_raw, a.vocal_features, a.embedding, a.fingerprint, a.seg_embeddings, a.seg_features,
                  a.analysis_version, i.year AS ident_year, i.confidence AS ident_conf
           FROM tracks t LEFT JOIN analysis a ON a.track_id=t.id LEFT JOIN ident i ON i.track_id=t.id
           WHERE t.is_reference=1 AND t.status != 'not_found'""").fetchall()


def _balanced_acc(probs, labels, t) -> float:
    p = np.array(probs) >= t
    y = np.array(labels)
    accs = [float(np.mean(p[y == c] == bool(c))) for c in (0, 1) if (y == c).any()]
    return float(np.mean(accs)) if accs else 0.0


def compute(conn, cfg: config_mod.Config, clf: vocal.VocalClassifier | None = None) -> Report:
    clf = clf or library.load_classifier()
    # Se entrena SIEMPRE desde el modelo base (o vacío), nunca desde el modelo del usuario:
    # ese ya vio estas referencias y la validación saldría optimista.
    start = library.load_base_classifier() or vocal.empty_classifier()
    rows = _ref_rows(conn)
    rep = Report(n_refs=len(rows))
    feats, labels, items = [], [], []
    bpm_err = []
    verified_bpms = []
    for r in rows:
        ver = db.verified_fields(conn, r["id"])
        f = library.track_inputs_from_row(r) if r["embedding"] is not None else None
        if f is not None:
            rep.n_analyzed += 1
        # tipo (sin modelo entrenado, la predicción actual cuenta como fallo)
        if "vtype" in ver and r["vtype"] in ("melodia", "vocal") and f:
            truth = 1 if r["vtype"] == "vocal" else 0
            p = vocal.predict_track(clf, f) if clf is not None else None
            pred = None if p is None else int(p >= cfg.vocal_threshold)
            if truth:
                rep.vocal_total += 1
                rep.vocal_ok += int(pred == 1)
            else:
                rep.melodic_total += 1
                rep.melodic_ok += int(pred == 0)
            feats.append(f)
            labels.append(truth)
            items.append(dict(r))
        # BPM
        if "bpm" in ver and r["bpm"]:
            verified_bpms.append(float(r["bpm"]))
            est = library.analysis_bpm(r["bpm_raw"], cfg)
            if est:
                e = abs(est - float(r["bpm"]))
                bpm_err.append(e)
                ratio = est / float(r["bpm"])
                if any(abs(ratio - k) < 0.04 for k in (0.5, 2.0, 2 / 3, 1.5)):
                    rep.bpm_octave_errors += 1
        # año
        if "year" in ver and r["year"]:
            rep.year_total += 1
            if r["ident_year"] and int(r["ident_year"]) == int(r["year"]):
                rep.year_match += 1
            if r["ident_conf"] in (None, "none"):
                rep.unidentified += 1
    rep.type_total = len(labels)
    rep.bpm_total = len(bpm_err)
    rep.bpm_mae = float(np.mean(bpm_err)) if bpm_err else None

    if rep.n_refs < RECOMMENDED_REFS:
        rep.warnings.append(f"Solo hay {rep.n_refs} temas de referencia: el resultado es orientativo "
                            f"(se recomiendan {RECOMMENDED_REFS}).")
    n_voc, n_mel = sum(labels), len(labels) - sum(labels)
    if n_voc < MIN_PER_CLASS or n_mel < MIN_PER_CLASS:
        rep.warnings.append(f"Hacen falta al menos {MIN_PER_CLASS} temas melódicos y {MIN_PER_CLASS} vocales "
                            f"con el tipo confirmado (hay {n_mel} y {n_voc}). No se propone reentrenar.")
    else:
        if clf is not None:
            before = [vocal.predict_track(clf, f) for f in feats]
            rep.current_accuracy = _balanced_acc(before, labels, cfg.vocal_threshold)
        groups = validation.duplicate_groups(items)
        modes = ["media"] + (["mediana"] if vocal.has_segments(feats) else [])
        old = sum(1 for it in items if (it.get("analysis_version") or 1) < db.ANALYSIS_VERSION)
        if old:
            rep.old_refs = old
            rep.warnings.append(f"{old} referencias se analizaron con la versión anterior (sin las 6 ventanas): "
                                "pulsa 'Reanalizar referencias' para comparar también la mediana por ventana.")
        for mode in modes:
            rep.mode_results[mode] = validation.validate(start, feats, labels, groups, k_outer=10, k_inner=3,
                                                         mode=mode)
        ok = {m: v for m, v in rep.mode_results.items() if not v.error}
        if not ok:
            val = rep.mode_results["media"]
            rep.validation = val
            rep.warnings.append(val.error + " No se propone reentrenar.")
            return _bpm_proposal(rep, verified_bpms)
        # la mejor por acierto equilibrado en temas apartados; a igualdad, la más simple (media)
        best = max(ok, key=lambda m: (round(ok[m].balanced or 0, 6), m == "media"))
        val = ok[best]
        rep.chosen_mode = best
        rep.validation = val
        rep.heldout_accuracy = val.balanced
        voc = sum(t.pred for t in val.tracks) / max(len(val.tracks), 1)
        if voc > 0.85 or voc < 0.15:
            rep.warnings.append(f"En la validación casi todo cae a un lado ({val.side_summary()}): "
                                "revisa que los tipos confirmados sean correctos y añade más referencias.")
        t = validation.final_threshold(start, feats, labels, groups, k_inner=5, mode=best)
        rep.proposed_threshold = t
        new = vocal.fit(start, feats, labels, best)
        new.threshold = t
        new.description = (f"Calibrado con {len(labels)} temas de referencia ({vocal.AGGREGATIONS[best]}); "
                           f"acierto en temas apartados {100 * (val.balanced or 0):.0f} %")
        rep.proposed_classifier = new
        rep.library_distribution = _distribution(conn, new, cfg, t)
    return _bpm_proposal(rep, verified_bpms)


def _distribution(conn, model, cfg, threshold) -> dict:
    """Cómo quedaría el resto de la biblioteca con el modelo propuesto."""
    low, high = _doubt_zone(cfg, threshold)
    out = {"vocal": 0, "melodia": 0, "dudoso": 0}
    for r in conn.execute("""SELECT a.vocal_features, a.embedding, a.seg_embeddings, a.seg_features FROM analysis a
                             JOIN tracks t ON t.id=a.track_id WHERE t.is_reference=0 AND a.embedding IS NOT NULL
                             LIMIT 3000"""):
        d = vocal.decide(vocal.predict_track(model, library.track_inputs_from_row(r)), threshold, low, high)
        if d:
            out[d] += 1
    return out


def _doubt_zone(cfg, threshold) -> tuple[float, float]:
    """La zona de dudosos se centra en el umbral, con la anchura configurada."""
    half = (cfg.doubt_high - cfg.doubt_low) / 2
    return max(0.0, threshold - half), min(1.0, threshold + half)


def _bpm_proposal(rep: Report, verified_bpms: list[float]) -> Report:
    if len(verified_bpms) >= 3:
        lo = math.floor(min(verified_bpms) * (1 - BPM_MARGIN))
        hi = math.ceil(max(verified_bpms) * (1 + BPM_MARGIN))
        rep.proposed_bpm_min, rep.proposed_bpm_max = float(lo), float(hi)
    else:
        rep.warnings.append("Hacen falta al menos 3 temas con BPM confirmado para proponer un rango.")
    return rep


def apply(conn, cfg: config_mod.Config, rep: Report, accept_classifier: bool, accept_bpm: bool) -> None:
    """Aplica lo aceptado por el usuario y recalcula sin volver a analizar."""
    if accept_classifier and rep.proposed_classifier is not None:
        rep.proposed_classifier.save(library.user_model_path())
        cfg.vocal_threshold = float(rep.proposed_threshold)
        cfg.doubt_low, cfg.doubt_high = _doubt_zone(cfg, cfg.vocal_threshold)
    if accept_bpm and rep.proposed_bpm_min is not None:
        cfg.bpm_min = rep.proposed_bpm_min
        cfg.bpm_max = rep.proposed_bpm_max
    config_mod.save(cfg)
    library.recompute_from_analysis(conn, cfg, library.load_classifier())


def reset_defaults(conn, cfg: config_mod.Config) -> None:
    """Vuelve al modelo incluido, umbral 0,5 y rango 120-250."""
    try:
        os.remove(library.user_model_path())
    except FileNotFoundError:
        pass
    cfg.reset_calibration()
    config_mod.save(cfg)
    library.recompute_from_analysis(conn, cfg, library.load_classifier())
