"""Melodía/vocal 0.2.0: ventanas, mediana, saturación, dudosos, diagnóstico y carpeta nueva."""
import json
import zipfile

import numpy as np

from analizador_makina import calibration, cli, config, db, diagnostics, library, vocal

FEATS = vocal.FEATURE_NAMES


def _result(rng, direction, is_vocal, n_seg=6, strength=0.4, const_feats=False):
    sign = 1 if is_vocal else -1
    base = rng.standard_normal(vocal.EMB_DIM) * 0.5
    segs = np.array([base + rng.standard_normal(vocal.EMB_DIM) * 0.3 + sign * direction * strength
                     for _ in range(n_seg)], np.float32)
    # const_feats: clases de voz casi constantes entre referencias pero con una pizca
    # de relación con el tipo (lo que el modelo aprende y luego se dispara fuera)
    seg_feats = [{k: (0.01 + sign * 1e-4 * rng.random() if const_feats else float(rng.random() * 0.1))
                  for k in FEATS} for _ in range(n_seg)]
    return {"bpm_raw": 175.0, "vocal_features": {k: float(np.mean([f[k] for f in seg_feats])) for k in FEATS},
            "embedding": segs.mean(axis=0), "seg_embeddings": segs, "seg_features": seg_feats,
            "seg_positions": [[30.0 * (k + 1), 15.0] for k in range(n_seg)], "duration": 240.0}


def _track(conn, name, folder="/musica/Mis temas"):
    return db.insert_track(conn, {"identity": f"huella-{name}", "path": f"{folder}/{name}.mp3",
                                  "folder": folder, "filename": f"{name}.mp3"})


def _refs(conn, rng, direction, n=24, **kw):
    for i in range(n):
        v = i % 2 == 1
        tid = _track(conn, f"Artista Secreto {i} - Tema", "/musica/Referencias")
        conn.execute("UPDATE tracks SET is_reference=1, duration=240 WHERE id=?", (tid,))
        db.save_analysis(conn, tid, _result(rng, direction, v, **kw))
        calibration.assign_section(conn, tid, "Makina", "vocal" if v else "melodia")
    conn.commit()


def test_segments_saved_and_median_prediction():
    conn = db.connect(library.db_path())
    rng = np.random.default_rng(1)
    d = rng.standard_normal(vocal.EMB_DIM)
    tid = _track(conn, "x")
    db.save_analysis(conn, tid, _result(rng, d, True))
    r = conn.execute("SELECT * FROM analysis WHERE track_id=?", (tid,)).fetchone()
    assert r["analysis_version"] == 2
    inp = library.track_inputs_from_row(r)
    assert len(inp["segs"]) == 6
    assert vocal.decide(0.5, 0.5, 0.35, 0.65) == "dudoso"
    assert vocal.decide(0.7, 0.5, 0.35, 0.65) == "vocal"
    assert vocal.decide(0.2, 0.5, 0.35, 0.65) == "melodia"


def test_few_references_do_not_saturate_new_folder():
    """Regresión del fallo de 0.1.0: con 20 referencias cuyas clases de voz casi no
    varían, una carpeta nueva se iba entera a un lado (probabilidades 0 o 1)."""
    rng = np.random.default_rng(7)
    d = rng.standard_normal(vocal.EMB_DIM)
    refs = [_result(rng, d, i % 2 == 1, const_feats=True) for i in range(20)]
    inputs = [vocal.track_inputs(r["vocal_features"], r["embedding"], r["seg_features"], r["seg_embeddings"])
              for r in refs]
    labels = [i % 2 for i in range(20)]
    new, truth = [], []
    for i in range(200):
        r = _result(rng, d, i % 2 == 1)          # aquí las clases de voz sí varían
        new.append(vocal.track_inputs(r["vocal_features"], r["embedding"], r["seg_features"], r["seg_embeddings"]))
        truth.append(i % 2)
    for mode in ("media", "mediana"):
        m = vocal.fit(vocal.empty_classifier(), inputs, labels, mode=mode)
        probs = np.array([vocal.predict_track(m, x) for x in new])
        acc = np.mean((probs >= 0.5) == np.array(truth))
        wrong_sure = np.mean(((probs < 0.01) | (probs > 0.99)) & ((probs >= 0.5) != np.array(truth)))
        assert wrong_sure < 0.05, (mode, wrong_sure)
        assert 0.25 < np.mean(probs >= 0.5) < 0.75, mode    # no todo a un lado
        assert acc > 0.85, (mode, acc)


def test_calibration_compares_modes_and_new_folder_end_to_end():
    conn = db.connect(library.db_path())
    cfg = config.load()
    rng = np.random.default_rng(11)
    d = rng.standard_normal(vocal.EMB_DIM)
    _refs(conn, rng, d)
    rep = calibration.compute(conn, cfg)
    assert set(rep.mode_results) == {"media", "mediana"}
    assert rep.chosen_mode in ("media", "mediana")
    assert rep.proposed_classifier is not None and rep.proposed_classifier.aggregation == rep.chosen_mode
    calibration.apply(conn, cfg, rep, accept_classifier=True, accept_bpm=False)
    cfg = config.load()
    assert cfg.doubt_low < cfg.vocal_threshold < cfg.doubt_high
    clf = library.load_classifier()
    assert clf is not None and clf.aggregation == rep.chosen_mode

    # carpeta nueva añadida DESPUÉS de crear las referencias: se analiza con el modelo nuevo
    truth = {}
    for i in range(20):
        tid = _track(conn, f"nuevo{i}", "/musica/Carpeta nueva")
        truth[tid] = "vocal" if i % 2 else "melodia"
        library.apply_analysis(conn, tid, _result(rng, d, i % 2 == 1), cfg, clf)
    rows = conn.execute("SELECT id, vtype, vtype_src, vocal_prob FROM tracks WHERE folder='/musica/Carpeta nueva'")
    rows = rows.fetchall()
    assert all(r["vtype_src"] == "analysis" and r["vocal_prob"] is not None for r in rows)
    decided = [r for r in rows if r["vtype"] != "dudoso"]
    assert len(decided) >= 14
    assert sum(r["vtype"] == truth[r["id"]] for r in decided) / len(decided) >= 0.9
    # las referencias verificadas no cambian
    assert all(r["vtype_src"] == "manual" for r in conn.execute("SELECT vtype_src FROM tracks WHERE is_reference=1"))


def test_diagnostic_export_has_no_paths_or_names(tmp_path):
    conn = db.connect(library.db_path())
    cfg = config.load()
    rng = np.random.default_rng(5)
    d = rng.standard_normal(vocal.EMB_DIM)
    _refs(conn, rng, d, n=12)
    out = tmp_path / "diag.zip"
    info = diagnostics.export(conn, cfg, str(out))
    assert info == {"temas": 12, "segmentos": 72, "etiquetados": 12}
    with zipfile.ZipFile(out) as z:
        assert set(z.namelist()) == {"diagnostico.json", "embeddings.npy", "LEEME.txt"}
        raw = z.read("diagnostico.json").decode()
    for secret in ("musica", "Referencias", "Artista Secreto", ".mp3", "huella-"):
        assert secret not in raw
    meta = json.loads(raw)
    ids = [t["id"] for t in meta["temas"]]
    assert len(set(ids)) == 12 and all(len(i) == 16 for i in ids)
    assert all(len(t["segmentos"]) == 6 for t in meta["temas"])
    assert meta["temas"][0]["segmentos"][0]["posicion_relativa"] == 0.125
    # una segunda exportación usa otra sal: los ids no se pueden cruzar
    out2 = tmp_path / "diag2.zip"
    diagnostics.export(conn, cfg, str(out2))
    with zipfile.ZipFile(out2) as z:
        assert not set(ids) & {t["id"] for t in json.loads(z.read("diagnostico.json"))["temas"]}
    inputs, labels, _ = diagnostics.load(str(out))
    assert len(inputs) == 12 and sum(labels) == 6 and vocal.has_segments(inputs)
    assert cli.main(["diagnostico", str(out)]) is None
