"""Línea de comandos (fase 1 y utilidades de desarrollo).

  python -m analizador_makina.cli prototipo --melodia DIR --vocal DIR [--db f.sqlite] [--csv informe.csv]
      Analiza las dos carpetas, compara candidatos de detección de voz con
      validación cruzada y muestra acierto, distribución de BPM y tiempo por tema.

  python -m analizador_makina.cli entrenar --db f.sqlite --salida models/vocal_base.json
      Entrena el modelo base con los temas etiquetados en esa base de datos.

  python -m analizador_makina.cli identificar --db f.sqlite [--discogs TOKEN]
      Identificación online y porcentaje de temas identificados.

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

from . import config as config_mod, db, library, scanner, vocal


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
            """SELECT t.id, t.path, t.filename, a.vocal_features, a.embedding, a.bpm_raw, a.seconds, m.value AS label
               FROM tracks t JOIN analysis a ON a.track_id=t.id
               JOIN meta m ON m.key = 'label:' || t.id"""):
        out.append(r)
    return out


def _folds(labels: list[int], k: int, seed: int = 0) -> list[list[int]]:
    rng = np.random.default_rng(seed)
    folds: list[list[int]] = [[] for _ in range(k)]
    for cls in (0, 1):
        idx = [i for i, y in enumerate(labels) if y == cls]
        rng.shuffle(idx)
        for j, i in enumerate(idx):
            folds[j % k].append(i)
    return folds


def _cv_probs(make_and_train, X: list, y: list[int], k: int = 5) -> list[float]:
    probs = [0.0] * len(y)
    for fold in _folds(y, k):
        train = [i for i in range(len(y)) if i not in set(fold)]
        model = make_and_train([X[i] for i in train], [y[i] for i in train])
        for i in fold:
            probs[i] = model.predict_proba(X[i])
    return probs


def _acc(probs, y, t):
    p = np.array(probs) >= t
    y = np.array(y)
    mel = float(np.mean(~p[y == 0])) if (y == 0).any() else float("nan")
    voc = float(np.mean(p[y == 1])) if (y == 1).any() else float("nan")
    return mel, voc


def evaluate_candidates(conn) -> list[dict]:
    rows = _labeled(conn)
    y = [1 if r["label"] == "vocal" else 0 for r in rows]
    inputs = [library.track_inputs_from_row(r) for r in rows]
    results = []
    if len(set(y)) < 2 or min(sum(y), len(y) - sum(y)) < 3:
        print("Hacen falta al menos 3 temas de cada tipo analizados.")
        return results
    k = min(5, min(sum(y), len(y) - sum(y)))

    # A) reglas sobre clases de voz de YAMNet, sin entrenar
    rules = vocal.rules_classifier()
    pa = [rules.predict_proba(i) for i in inputs]
    results.append({"nombre": "A. Clases de voz YAMNet + reglas (sin entrenar), umbral 0,50", "probs": pa, "t": 0.5})
    candidates = [
        ("B", "Clases de voz YAMNet + logística (9 valores)", vocal.FEATURE_NAMES, 1.0),
        ("C", "Embeddings YAMNet + logística (1024 valores)", vocal.EMB_NAMES, 50.0),
        ("D", "Embeddings + clases de voz (1033 valores)", vocal.ALL_FEATURES, 50.0),
    ]
    for code, name, feats, l2 in candidates:
        start = vocal.empty_classifier(feats, l2=l2)
        probs = _cv_probs(lambda X, Y, s=start: s.trained(X, Y), inputs, y, k)
        t, _ = vocal.best_threshold(probs, y)
        results.append({"nombre": f"{code}. {name}, CV {k}, umbral {t:.2f}", "probs": probs, "t": t,
                        "features": feats, "l2": l2})
    for r in results:
        r["melodia"], r["vocal"] = _acc(r["probs"], y, r["t"])
    return results


def print_candidates(results):
    print("\n=== Detección melodía / vocal ===")
    print(f"{'Candidato':70s} {'Melodía':>8s} {'Vocal':>8s} {'Media':>8s}")
    for r in results:
        m = (r["melodia"] + r["vocal"]) / 2
        print(f"{r['nombre']:70s} {r['melodia']*100:7.1f}% {r['vocal']*100:7.1f}% {m*100:7.1f}%")
    if results:
        best = max(results, key=lambda r: r["melodia"] + r["vocal"])
        m = (best["melodia"] + best["vocal"]) / 2
        print(f"\nMejor: {best['nombre']} ({m*100:.1f} %)")
        if m < 0.85:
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
    rows = _labeled(conn)
    best = max(results, key=lambda r: r["melodia"] + r["vocal"]) if results else None
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["archivo", "etiqueta", "prob_vocal", "prediccion", "acierto", "bpm_raw", "segundos"])
        for i, r in enumerate(rows):
            p = best["probs"][i] if best else None
            pred = ("vocal" if p >= best["t"] else "melodia") if best else ""
            w.writerow([r["path"], r["label"], f"{p:.3f}" if p is not None else "", pred,
                        "sí" if pred == r["label"] else "NO", r["bpm_raw"], f"{r['seconds']:.1f}"])
    print(f"\nDetalle por tema en {path} (los fallos marcados con NO, para revisarlos)")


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
    rows = _labeled(conn)
    y = [1 if r["label"] == "vocal" else 0 for r in rows]
    inputs = [library.track_inputs_from_row(r) for r in rows]
    feats = {"clases": vocal.FEATURE_NAMES, "embeddings": vocal.EMB_NAMES, "todo": vocal.ALL_FEATURES}[args.entradas]
    l2 = 1.0 if args.entradas == "clases" else 50.0
    start = vocal.empty_classifier(feats, l2=l2)
    probs = _cv_probs(lambda X, Y: start.trained(X, Y), inputs, y, min(5, min(sum(y), len(y) - sum(y))))
    t, acc = vocal.best_threshold(probs, y)
    clf = start.trained(inputs, y)
    clf.threshold = t
    clf.description = f"Base entrenado con {len(y)} temas ({sum(y)} vocales); exactitud CV {acc*100:.1f} %"
    clf.save(args.salida)
    print(clf.description, "->", args.salida)


def cmd_identificar(args):
    from .online import identify

    cfg = config_mod.load()
    if args.discogs is not None:
        cfg.discogs_token = args.discogs
    conn = db.connect(args.db)
    ident = identify.Identifier(conn, cfg)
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
