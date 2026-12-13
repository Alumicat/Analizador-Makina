"""Línea de comandos (fase 1 y utilidades de desarrollo).

  python -m analizador_makina.cli prototipo --melodia DIR --vocal DIR [--db f.sqlite] [--csv informe.csv]
      Analiza las dos carpetas, compara candidatos de detección de voz con
      validación cruzada y muestra acierto, distribución de BPM y tiempo por tema.

  python -m analizador_makina.cli entrenar --db f.sqlite --salida models/vocal_base.json
      Entrena el modelo base con los temas etiquetados en esa base de datos.

  python -m analizador_makina.cli identificar --db f.sqlite [--discogs TOKEN]
      Identificación online y porcentaje de temas identificados.

  python -m analizador_makina.cli diagnostico datos_diagnostico.zip
      Compara las formas de agregar las ventanas con los datos exportados desde Calibración.

  python -m analizador_makina.cli bpm --db f.sqlite --referencia bpm.csv
      Compara el BPM estimado con un CSV "archivo;bpm".
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time

import numpy as np

from . import config as config_mod, db, library, scanner, validation, vocal


def _label_tracks(conn, folder: str, label: str) -> int:
    folder = os.path.normpath(os.path.abspath(folder))
    prefix = folder.rstrip("\\/") + os.sep
    rows = conn.execute("SELECT id FROM tracks WHERE folder=? OR folder LIKE ?", (folder, prefix + "%")).fetchall()
    conn.executemany("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                     [(f"label:{r['id']}", label) for r in rows])
    conn.commit()
    return len(rows)


def _labeled(conn):
    out = []
    for r in conn.execute(
            """SELECT t.id, t.path, t.filename, t.identity, t.artist, t.title, a.fingerprint,
                      a.vocal_features, a.embedding, a.seg_embeddings, a.seg_features, a.bpm_raw, a.seconds,
                      m.value AS label
               FROM tracks t JOIN analysis a ON a.track_id=t.id
               JOIN meta m ON m.key = 'label:' || t.id"""):
        out.append(r)
    return out


def _groups(rows) -> list[int]:
    return validation.duplicate_groups([dict(r) for r in rows])


def _rules_result(probs, y, groups) -> validation.ValidationResult:
    """Candidato A no se entrena: se mide sobre todos los temas con umbral fijo 0,5."""
    res = validation.ValidationResult(n_folds=0, n_groups=len(set(groups)), thresholds=[0.5])
    res.tracks = [validation.TrackResult(i, y[i], float(p if p is not None else 0.0), 0.5, -1, groups[i])
                  for i, p in enumerate(probs)]
    return res


def evaluate_candidates(conn) -> list[dict]:
    rows = [r for r in _labeled(conn) if r["embedding"] is not None]
    y = [1 if r["label"] == "vocal" else 0 for r in rows]
    inputs = [library.track_inputs_from_row(r) for r in rows]
    results = []
    if len(set(y)) < 2 or min(sum(y), len(y) - sum(y)) < 3:
        print("Hacen falta al menos 3 temas de cada tipo analizados.")
        return results
    groups = _groups(rows)
    rules = vocal.rules_classifier()
    pa = [rules.predict_proba(i) for i in inputs]
    results.append({"nombre": "A. Clases de voz YAMNet + reglas (sin entrenar), umbral 0,50",
                    "val": _rules_result(pa, y, groups)})
    candidates = [
        ("B", "Clases de voz YAMNet + logística (9 valores)", vocal.FEATURE_NAMES, 1.0),
        ("C", "Embeddings YAMNet + logística (1024 valores)", vocal.EMB_NAMES, 50.0),
        ("D", "Embeddings + clases de voz (1033 valores)", vocal.ALL_FEATURES, 50.0),
    ]
    if vocal.has_segments(inputs):
        candidates.append(("E", "Embeddings + clases, mediana de las 6 ventanas", vocal.ALL_FEATURES, 50.0))
    for code, name, feats, l2 in candidates:
        start = vocal.empty_classifier(feats, l2=l2)
        mode = "mediana" if code == "E" else "media"
        val = validation.validate(start, inputs, y, groups, mode=mode)
        results.append({"nombre": f"{code}. {name}", "val": val, "features": feats, "l2": l2, "mode": mode})
    for r in results:
        r["rows"] = rows
    return results


def _score(r):
    b = r["val"].balanced
    return -1 if b is None else b


def print_candidates(results):
    print("\n=== Detección melodía / vocal (acierto solo en temas que el modelo NO vio) ===")
    print(f"{'Candidato':55s} {'Melodía':>12s} {'Vocal':>12s} {'Equilibrado':>12s}")
    for r in results:
        v = r["val"]
        if v.error:
            print(f"{r['nombre']:55s} {v.error}")
            continue
        (mo, mn), (vo, vn) = v.melodic, v.vocal
        print(f"{r['nombre']:55s} {mo:4d}/{mn:<4d}{100*mo/max(mn,1):3.0f}% {vo:4d}/{vn:<4d}{100*vo/max(vn,1):3.0f}%"
              f" {100*(v.balanced or 0):11.1f}%")
    ok = [r for r in results if not r["val"].error]
    if ok:
        best = max(ok, key=_score)
        print(f"\nMejor: {best['nombre']}")
        print(best["val"].summary())
        if (best["val"].balanced or 0) < 0.85:
            print("⚠ Por debajo del 85 % orientativo. Antes de seguir: revisar los fallos (pueden ser"
                  " errores de etiquetado) y probar más fragmentos, otro umbral u otro modelo.")


def print_bpm_and_time(conn, cfg):
    rows = conn.execute("SELECT a.bpm_raw, a.seconds FROM analysis a").fetchall()
    bpms = [library.analysis_bpm(r["bpm_raw"], cfg) for r in rows if r["bpm_raw"]]
    secs = [r["seconds"] for r in rows if r["seconds"]]
    print("\n=== Distribución de BPM (plegado %g-%g) ===" % (cfg.bpm_min, cfg.bpm_max))
    if bpms:
        edges = list(range(int(cfg.bpm_min) // 10 * 10, int(cfg.bpm_max) + 11, 10))
        hist, _ = np.histogram(bpms, bins=edges)
        for lo, n in zip(edges[:-1], hist):
            if n:
                print(f"{lo:3d}-{lo+9:3d}: {'#' * min(n, 60)} {n}")
    if secs:
        print(f"\nTiempo por tema: media {np.mean(secs):.1f} s, mediana {np.median(secs):.1f} s "
              f"(por proceso; con {library.platform_utils.cpu_workers(cfg.workers)} procesos en paralelo)")


def write_csv(conn, path, results):
    ok = [r for r in results if not r["val"].error]
    if not ok:
        return
    best = max(ok, key=_score)
    rows = best["rows"]
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["archivo", "etiqueta", "prob_vocal", "umbral", "prediccion", "acierto",
                    "particion", "grupo_duplicados", "bpm_raw", "segundos"])
        for t in best["val"].tracks:
            r = rows[t.index]
            pred = "vocal" if t.pred else "melodia"
            w.writerow([r["path"], r["label"], f"{t.prob:.3f}", f"{t.threshold:.2f}", pred,
                        "sí" if t.ok else "NO", t.fold + 1, t.group, r["bpm_raw"],
                        f"{r['seconds']:.1f}" if r["seconds"] else ""])
    print(f"\nDetalle por tema en {path} (cada fila es un tema apartado; fallos marcados con NO)")


def cmd_prototipo(args):
    cfg = config_mod.load()
    conn = db.connect(args.db)
    for folder, label in ((args.melodia, "melodia"), (args.vocal, "vocal")):
        st = scanner.scan_folder(conn, folder)
        n = _label_tracks(conn, folder, label)
        print(f"{label}: {n} temas ({st})")
    t0 = time.time()

    def prog(done, total, path):
        print(f"\r[{done}/{total}] {os.path.basename(path)[:60]:60s}", end="", flush=True)

    runner = library.AnalysisRunner(args.db, cfg, on_progress=prog)
    runner.run()
    print(f"\nAnálisis: {time.time() - t0:.0f} s en total, {runner.errors} errores")
    results = evaluate_candidates(conn)
    print_candidates(results)
    print_bpm_and_time(conn, cfg)
    if args.csv:
        write_csv(conn, args.csv, results)


def cmd_entrenar(args):
    conn = db.connect(args.db)
    rows = [r for r in _labeled(conn) if r["embedding"] is not None]
    y = [1 if r["label"] == "vocal" else 0 for r in rows]
    inputs = [library.track_inputs_from_row(r) for r in rows]
    feats = {"clases": vocal.FEATURE_NAMES, "embeddings": vocal.EMB_NAMES, "todo": vocal.ALL_FEATURES}[args.entradas]
    l2 = 1.0 if args.entradas == "clases" else 50.0
    start = vocal.empty_classifier(feats, l2=l2)
    groups = _groups(rows)
    val = validation.validate(start, inputs, y, groups)
    print(val.summary())
    if val.error:
        return 1
    t = validation.final_threshold(start, inputs, y, groups)
    clf = start.trained(inputs, y)
    clf.threshold = t
    (mo, mn), (vo, vn) = val.melodic, val.vocal
    clf.description = (f"Base entrenado con {len(y)} temas ({sum(y)} vocales). Validación por temas enteros: "
                       f"melodía {mo}/{mn}, vocal {vo}/{vn}")
    clf.save(args.salida)
    print(clf.description, "->", args.salida)
    return 0


def cmd_diagnostico(args):
    """Compara media y mediana con los datos exportados por un usuario (sin su música)."""
    from . import diagnostics

    inputs, y, ids = diagnostics.load(args.archivo)
    print(f"{len(y)} temas con tipo del usuario ({sum(y)} vocales, {len(y) - sum(y)} melodías)")
    groups = list(range(len(y)))    # los ids ya son únicos por tema
    for mode in ("media", "mediana"):
        if mode == "mediana" and not vocal.has_segments(inputs):
            print("mediana: el archivo no tiene ventanas (análisis anterior a 0.2.0)")
            continue
        for feats_name, feats in (("embeddings+clases", vocal.ALL_FEATURES), ("solo clases", vocal.FEATURE_NAMES)):
            val = validation.validate(vocal.empty_classifier(feats), inputs, y, groups, mode=mode)
            print(f"\n[{mode} · {feats_name}] " + (val.error or val.summary() + "\n  " + val.side_summary()))
    return 0


def cmd_identificar(args):
    from .online import identify

    cfg = config_mod.load()
    conn = db.connect(args.db)
    # --discogs TOKEN solo para esta ejecución (no se guarda); sin él, el token conectado en la app
    ident = identify.Identifier(conn, cfg, discogs_token=args.discogs)
    res = ident.process_pending(on_progress=lambda d, t: print(f"\r{d}/{t}", end="", flush=True))
    print(f"\n{res}: {ident.stats}")
    total = conn.execute("SELECT COUNT(*) FROM tracks WHERE status='ok'").fetchone()[0]
    for st in ("ok", "review", "unidentified", "pending"):
        n = conn.execute("SELECT COUNT(*) FROM tracks WHERE status='ok' AND year_status=?", (st,)).fetchone()[0]
        print(f"{db.YEAR_STATUS_LABELS[st] or 'Con año'}: {n} ({100*n/max(total,1):.0f} %)")


def cmd_bpm(args):
    cfg = config_mod.load()
    conn = db.connect(args.db)
    errs = []
    with open(args.referencia, encoding="utf-8-sig") as fh:
        for row in csv.reader(fh, delimiter=";"):
            if len(row) < 2 or not row[1].replace(".", "").replace(",", "").isdigit():
                continue
            name, true = row[0], float(row[1].replace(",", "."))
            r = conn.execute("SELECT a.bpm_raw FROM tracks t JOIN analysis a ON a.track_id=t.id "
                             "WHERE t.filename=? OR t.path=?", (os.path.basename(name), name)).fetchone()
            if not r:
                print(f"{name}: no analizado")
                continue
            est = library.analysis_bpm(r["bpm_raw"], cfg)
            errs.append(abs(est - true))
            flag = "" if abs(est - true) < 1 else "  <-- revisar"
            print(f"{os.path.basename(name)[:50]:50s} real {true:6.1f}  estimado {est:6.1f} (bruto {r['bpm_raw']:.1f}){flag}")
    if errs:
        print(f"\nError medio {np.mean(errs):.2f} BPM; {sum(e < 1 for e in errs)}/{len(errs)} a menos de 1 BPM")


def main(argv=None):
    p = argparse.ArgumentParser(prog="analizador_makina.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("prototipo")
    a.add_argument("--melodia", required=True)
    a.add_argument("--vocal", required=True)
    a.add_argument("--db", default="prototipo.sqlite")
    a.add_argument("--csv", default="informe_prototipo.csv")
    a.set_defaults(func=cmd_prototipo)
    e = sub.add_parser("entrenar")
    e.add_argument("--db", default="prototipo.sqlite")
    e.add_argument("--salida", required=True)
    e.add_argument("--entradas", choices=["clases", "embeddings", "todo"], default="todo")
    e.set_defaults(func=cmd_entrenar)
    i = sub.add_parser("identificar")
    i.add_argument("--db", default="prototipo.sqlite")
    i.add_argument("--discogs", default=None, help="token de Discogs ('' para desactivarlo)")
    i.set_defaults(func=cmd_identificar)
    d = sub.add_parser("diagnostico")
    d.add_argument("archivo")
    d.set_defaults(func=cmd_diagnostico)
    b = sub.add_parser("bpm")
    b.add_argument("--db", default="prototipo.sqlite")
    b.add_argument("--referencia", required=True)
    b.set_defaults(func=cmd_bpm)
    args = p.parse_args(argv)
    from . import errorlog

    errorlog.setup()
    args.func(args)


if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()
    sys.exit(main())
