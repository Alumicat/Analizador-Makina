"""Calibración con temas de referencia, por secciones de género y tipo (0.2.2).

Secciones: una por cada género de Ajustes (salvo «Otros») y tipo: «Makina
melódico», «Makina vocal», etc. Añadir un tema a una sección le confirma a la vez
el tipo y el género (manual y verificado); moverlo los cambia; quitarlo de las
referencias no lo borra de la biblioteca ni toca el archivo (sus datos se quedan
como manuales, sin la marca de verificado).

Qué hace:
- Entrena el detector de tipo (melodía/vocal) con TODAS las secciones, usando el
  tipo de cada una, y mide su acierto en temas apartados (temas enteros).
- Entrena un clasificador de género con las secciones; solo se puede activar para
  sugerir el género si supera el 80 % en temas apartados y cada género tiene al
  menos 10 referencias (genre_model.py).
- Informe: acierto por sección, matriz de confusión y temas de referencia que el
  modelo no reconoce como de su sección.
- Propone además el rango de BPM con los BPM confirmados.

Qué NO hace: no mejora la identificación del año ni el modelo YAMNet de base, y no
usa automáticamente las filas completas: solo entrena con las secciones.
Nada se aplica sin confirmar.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, field

import numpy as np

from . import validation, config as config_mod, db, genre_model, library, scanner, vocal

MIN_REFS = 10
RECOMMENDED_REFS = 20
MIN_PER_CLASS = 5
MIN_PER_SECTION = 10       # aviso si una sección tiene menos
BPM_MARGIN = 0.10
TYPES = ("melodia", "vocal")
TYPE_SECTION_LABEL = {"melodia": "melódico", "vocal": "vocal"}
UNASSIGNED = "Sin género asignado"


def section_genres(cfg) -> list[str]:
    """Géneros con secciones: los de Ajustes salvo «Otros»."""
    return [g for g in (cfg.genres or []) if g.strip().lower() != "otros"]


def section_name(genre: str | None, vtype: str | None) -> str:
    if vtype not in TYPES:
        return "Referencias sin tipo"
    if not genre:
        return f"{UNASSIGNED} · {TYPE_SECTION_LABEL[vtype]}"
    return f"{genre} {TYPE_SECTION_LABEL[vtype]}"


def reference_rows(conn) -> list:
    return conn.execute(
        """SELECT t.*, (SELECT 1 FROM analysis a WHERE a.track_id=t.id) AS has_an
           FROM tracks t WHERE t.is_reference=1
           ORDER BY t.artist COLLATE NOCASE, t.title COLLATE NOCASE, t.filename COLLATE NOCASE""").fetchall()


def section_key(row, cfg) -> tuple[str | None, str | None]:
    """(género, tipo) de la sección en que se muestra una referencia. Un género que ya
    no está en Ajustes se muestra en «Sin género asignado»."""
    vt = row["ref_type"] if row["ref_type"] in TYPES else None
    g = row["ref_genre"]
    if vt is None:
        return None, None
    if g not in section_genres(cfg):
        g = None
    return g, vt


def sections(conn, cfg) -> dict:
    """{(género, tipo): [filas]} con todas las secciones (vacías incluidas) y, si tienen
    temas, las de «Sin género asignado» y «Referencias sin tipo»."""
    out: dict = {}
    for g in section_genres(cfg):
        for vt in TYPES:
            out[(g, vt)] = []
    extra: dict = {}
    for r in reference_rows(conn):
        key = section_key(r, cfg)
        (out if key in out else extra).setdefault(key, []).append(r)
    for vt in TYPES:
        if (None, vt) in extra:
            out[(None, vt)] = extra.pop((None, vt))
    out.update(extra)          # (None, None): sin tipo
    return out


@dataclass
class SectionChange:
    done: list = field(default_factory=list)
    locked: list = field(default_factory=list)       # filas completas que no se pudieron cambiar
    errors: list = field(default_factory=list)

    def message(self) -> str:
        parts = []
        if self.locked:
            parts.append(f"{len(self.locked)} temas están marcados como completos y no se han cambiado "
                         "(desmárcalos en la columna «Completo» si quieres hacerlo).")
        if self.errors:
            parts.append(f"{len(self.errors)} archivos no se pudieron leer.")
        return " ".join(parts)


def assign_section(conn, track_id: int, genre: str | None, vtype: str) -> bool:
    """Pone el tema en la sección (género, tipo): es referencia y su tipo y género quedan
    confirmados. Fila completa: solo si ya tiene ese tipo y ese género (no cambia nada)."""
    if vtype not in TYPES:
        raise ValueError("Tipo de sección no válido")
    t = db.get_track(conn, track_id)
    if t is None:
        return False
    if t["locked"]:
        if t["vtype"] != vtype or (genre and t["genre"] != genre):
            return False
    else:
        db.set_field(conn, track_id, "vtype", vtype, "manual", commit=False)
        db.set_verified(conn, track_id, "vtype", True)
        if genre:
            db.set_field(conn, track_id, "genre", genre, "manual", commit=False)
            db.set_verified(conn, track_id, "genre", True)
        else:
            db.set_verified(conn, track_id, "genre", False)
    conn.execute("UPDATE tracks SET is_reference=1, ref_genre=?, ref_type=? WHERE id=?",
                 (genre or None, vtype, track_id))
    if not t["locked"]:
        if not t["analyzed"]:
            db.enqueue(conn, [track_id], "analyze", priority=10)
        if not t["identified"]:
            db.enqueue(conn, [track_id], "identify", priority=10)
    conn.commit()
    return True


def add_to_section(conn, paths: list[str], genre: str | None, vtype: str) -> SectionChange:
    """Añade archivos (no se mueven ni se copian) a una sección."""
    ch = SectionChange()
    for p in paths:
        tid, _what = scanner.register_file(conn, p)
        conn.commit()
        if tid is None:
            ch.errors.append(p)
            continue
        (ch.done if assign_section(conn, tid, genre, vtype) else ch.locked).append(tid)
    return ch


def move_to_section(conn, track_ids: list[int], genre: str | None, vtype: str) -> SectionChange:
    ch = SectionChange()
    for tid in track_ids:
        (ch.done if assign_section(conn, tid, genre, vtype) else ch.locked).append(tid)
    return ch


def add_reference_files(conn, paths: list[str]) -> list[int]:
    """Compatibilidad: añade como referencias sin sección (sin tipo)."""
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
    """Deja de ser referencia; el tema y sus datos siguen en la biblioteca (tipo y género
    se quedan como manuales, sin la marca de verificado). En una fila completa no se
    cambia ningún dato: solo deja de ser referencia."""
    conn.execute("UPDATE tracks SET is_reference=0, ref_genre=NULL, ref_type=NULL WHERE id=?", (track_id,))
    conn.commit()
    if not db.is_locked(conn, track_id):
        db.set_verified(conn, track_id, "vtype", False)
        db.set_verified(conn, track_id, "genre", False)


def confirm_field(conn, track_id: int, field_name: str, value) -> None:
    """Guarda el dato real de una referencia como manual y verificado."""
    db.set_field(conn, track_id, field_name, value, "manual")
    db.set_verified(conn, track_id, field_name, True)


@dataclass
class SectionStat:
    genre: str | None
    vtype: str
    n: int = 0                  # referencias analizadas
    type_ok: int = 0            # tipo acertado en temas apartados
    type_n: int = 0
    genre_ok: int = 0           # género acertado en temas apartados (si se validó)
    genre_n: int = 0

    @property
    def name(self) -> str:
        return section_name(self.genre, self.vtype)


@dataclass
class Mismatch:
    track_id: int
    section: str
    says: str                   # qué cree el modelo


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
    # 0.2.2: por secciones
    section_stats: list = field(default_factory=list)      # SectionStat
    type_confusion: list | None = None         # [[mel→mel, mel→voc], [voc→mel, voc→voc]]
    genre: genre_model.GenreReport | None = None
    mismatches: list = field(default_factory=list)          # Mismatch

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
        lines.append(f"Modelo actual sobre las referencias — Melodía: {self.melodic_ok}/{self.melodic_total} "
                     f"({pct(self.melodic_pct)}) · Vocal: {self.vocal_ok}/{self.vocal_total} ({pct(self.vocal_pct)})")
        if self.bpm_total:
            lines.append(f"BPM: error medio {self.bpm_mae:.1f} BPM en {self.bpm_total} temas"
                         + (f" ({self.bpm_octave_errors} con error de mitad/doble)" if self.bpm_octave_errors else ""))
        else:
            lines.append("BPM: sin datos confirmados")
        lines.append(f"Año: {self.year_match}/{self.year_total} coinciden con lo identificado; "
                     f"{self.unidentified} sin identificar")
        return "\n".join(lines)

    def sections_text(self) -> str:
        if not self.section_stats:
            return ""
        lines = ["Acierto por sección (solo temas apartados):"]
        for st in self.section_stats:
            t = f"tipo {st.type_ok}/{st.type_n}" if st.type_n else "tipo —"
            g = f" · género {st.genre_ok}/{st.genre_n}" if st.genre_n else ""
            lines.append(f"  {st.name}: {st.n} referencias · {t}{g}")
        if self.type_confusion:
            (mm, mv), (vm, vv) = self.type_confusion
            lines += ["", "Matriz de confusión del tipo (filas: tu sección; columnas: lo que dice el modelo):",
                      f"  {'':10s}{'Melodía':>10s}{'Vocal':>10s}",
                      f"  {'Melódico':10s}{mm:>10d}{mv:>10d}",
                      f"  {'Vocal':10s}{vm:>10d}{vv:>10d}"]
        g = self.genre
        if g and g.validation is not None and not g.validation.error:
            names = g.validation.genres
            w = max(10, *(len(n) + 2 for n in names))
            lines += ["", "Matriz de confusión del género (filas: tu sección; columnas: lo que dice el modelo):",
                      "  " + " " * w + "".join(f"{n:>{w}s}" for n in names)]
            for n, row in zip(names, g.validation.confusion()):
                lines.append(f"  {n:{w}s}" + "".join(f"{x:>{w}d}" for x in row))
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
    sec_genres = section_genres(cfg)
    for r in rows:
        ver = db.verified_fields(conn, r["id"])
        f = library.track_inputs_from_row(r) if r["embedding"] is not None else None
        if f is not None:
            rep.n_analyzed += 1
        # tipo: el de la sección de calibración (todas las secciones con tipo)
        if r["ref_type"] in TYPES and f:
            truth = 1 if r["ref_type"] == "vocal" else 0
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
            it = dict(r)
            it["_genre"] = r["ref_genre"] if r["ref_genre"] in sec_genres else None
            items.append(it)
        # BPM y año: confirmados (verificados o manuales)
        if ("bpm" in ver or r["bpm_src"] in db.MANUAL_SOURCES) and r["bpm"]:
            verified_bpms.append(float(r["bpm"]))
            est = library.analysis_bpm(r["bpm_raw"], cfg)
            if est:
                e = abs(est - float(r["bpm"]))
                bpm_err.append(e)
                ratio = est / float(r["bpm"])
                if any(abs(ratio - k) < 0.04 for k in (0.5, 2.0, 2 / 3, 1.5)):
                    rep.bpm_octave_errors += 1
        if ("year" in ver or r["year_src"] in db.MANUAL_SOURCES) and r["year"]:
            rep.year_total += 1
            if r["ident_year"] and int(r["ident_year"]) == int(r["year"]):
                rep.year_match += 1
            if r["ident_conf"] in (None, "none"):
                rep.unidentified += 1
    rep.type_total = len(labels)
    rep.bpm_total = len(bpm_err)
    rep.bpm_mae = float(np.mean(bpm_err)) if bpm_err else None
    groups = validation.duplicate_groups(items) if items else []

    # estadísticas por sección (se rellenan con la validación)
    stats = {}
    for it in items:
        key = (it["_genre"], it["ref_type"])
        stats.setdefault(key, SectionStat(*key)).n += 1
    rep.section_stats = [stats[k] for k in sorted(stats, key=lambda k: (k[0] is None, sec_genres.index(k[0])
                                                                      if k[0] in sec_genres else 0, k[1]))]
    if rep.n_refs < RECOMMENDED_REFS:
        rep.warnings.append(f"Solo hay {rep.n_refs} temas de referencia: el resultado es orientativo "
                            f"(se recomiendan {RECOMMENDED_REFS}).")
    _genre_part(rep, items, feats, groups, sec_genres, cfg, stats)
    n_voc, n_mel = sum(labels), len(labels) - sum(labels)
    if n_voc < MIN_PER_CLASS or n_mel < MIN_PER_CLASS:
        rep.warnings.append(f"Hacen falta al menos {MIN_PER_CLASS} temas melódicos y {MIN_PER_CLASS} vocales "
                            f"en las secciones (hay {n_mel} y {n_voc}). No se propone reentrenar el tipo.")
    else:
        if clf is not None:
            before = [vocal.predict_track(clf, f) for f in feats]
            rep.current_accuracy = _balanced_acc(before, labels, cfg.vocal_threshold)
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
            rep.warnings.append(val.error + " No se propone reentrenar el tipo.")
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
                                "revisa que los temas estén en la sección correcta y añade más referencias.")
        conf = [[0, 0], [0, 0]]
        for t in val.tracks:
            it = items[t.index]
            conf[t.label][t.pred] += 1
            st = stats[(it["_genre"], it["ref_type"])]
            st.type_n += 1
            st.type_ok += int(t.ok)
            if not t.ok:
                says = f"{'vocal' if t.pred else 'melodía'} (prob. vocal {t.prob * 100:.0f} %)"
                rep.mismatches.append(Mismatch(it["id"], section_name(it["_genre"], it["ref_type"]), says))
        rep.type_confusion = conf
        t = validation.final_threshold(start, feats, labels, groups, k_inner=5, mode=best)
        rep.proposed_threshold = t
        new = vocal.fit(start, feats, labels, best)
        new.threshold = t
        new.description = (f"Calibrado con {len(labels)} temas de referencia ({vocal.AGGREGATIONS[best]}); "
                           f"acierto en temas apartados {100 * (val.balanced or 0):.0f} %")
        rep.proposed_classifier = new
        rep.library_distribution = _distribution(conn, new, cfg, t)
    return _bpm_proposal(rep, verified_bpms)


def _genre_part(rep: Report, items, feats, groups, sec_genres, cfg, stats) -> None:
    sel = [i for i, it in enumerate(items) if it["_genre"]]
    ginputs = [genre_model.inputs_with_bpm(feats[i], library.analysis_bpm(items[i]["bpm_raw"], cfg)) for i in sel]
    glabels = [items[i]["_genre"] for i in sel]
    rep.genre = gr = genre_model.evaluate(ginputs, glabels, [groups[i] for i in sel], sec_genres,
                                          [items[i]["id"] for i in sel])
    v = gr.validation
    if v is None or v.error:
        return
    by_id = {it["id"]: it for it in items}
    for tid, pred, lab in zip(gr.item_ids, v.preds, v.labels):
        it = by_id[tid]
        st = stats[(it["_genre"], it["ref_type"])]
        st.genre_n += 1
        st.genre_ok += int(pred == lab)
        if pred != lab:
            rep.mismatches.append(Mismatch(tid, section_name(it["_genre"], it["ref_type"]),
                                           f"género {pred or '—'}"))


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


def apply(conn, cfg: config_mod.Config, rep: Report, accept_classifier: bool, accept_bpm: bool,
          genre_action: str | None = None) -> None:
    """Aplica lo aceptado por el usuario y recalcula sin volver a analizar (las filas
    completas no se recalculan). genre_action: 'activate' | 'deactivate' | None."""
    if genre_action == "activate" and rep.genre is not None and rep.genre.eligible and rep.genre.proposed:
        rep.genre.proposed.save(genre_model.model_path())
    elif genre_action == "deactivate":
        genre_model.deactivate(conn)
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
    """Vuelve al modelo incluido, umbral 0,5 y rango 120-250, sin sugerencia de género por audio.
    Las secciones (referencias) no se tocan."""
    try:
        os.remove(library.user_model_path())
    except FileNotFoundError:
        pass
    genre_model.deactivate(conn)
    cfg.reset_calibration()
    config_mod.save(cfg)
    library.recompute_from_analysis(conn, cfg, library.load_classifier())
