import numpy as np

from analizador_makina import calibration, config, db, library, vocal


def _ref(conn, i, vocal_flag, bpm_true, bpm_raw, rng, direction):
    tid = db.insert_track(conn, {"identity": f"id{i}", "path": f"/r/{i}.mp3", "folder": "/r", "filename": f"{i}.mp3"})
    conn.execute("UPDATE tracks SET is_reference=1 WHERE id=?", (tid,))
    emb = rng.standard_normal(vocal.EMB_DIM) * 0.5 + (1 if vocal_flag else -1) * direction * 0.4
    db.save_analysis(conn, tid, {"bpm_raw": bpm_raw, "vocal_features": {k: 0.0 for k in vocal.FEATURE_NAMES},
                                 "embedding": emb})
    calibration.assign_section(conn, tid, "Makina", "vocal" if vocal_flag else "melodia")
    calibration.confirm_field(conn, tid, "bpm", bpm_true)
    calibration.confirm_field(conn, tid, "year", 1997)
    db.save_ident(conn, tid, 1997 if i % 3 else None, "tag" if i % 3 else "none", "high" if i % 3 else "none")
    return tid


def test_calibration_report_and_apply():
    conn = db.connect(library.db_path())
    cfg = config.load()
    rng = np.random.default_rng(3)
    direction = rng.standard_normal(vocal.EMB_DIM)
    for i in range(12):
        true = 170.0 + i
        raw = true / 2 if i == 0 else true  # uno con mitad de tempo (se pliega bien)
        _ref(conn, i, i % 2 == 1, true, raw, rng, direction)
    rep = calibration.compute(conn, cfg)
    assert rep.n_refs == 12 and rep.type_total == 12
    assert any("orientativo" in w for w in rep.warnings)  # < 20 temas
    assert rep.bpm_mae is not None and rep.bpm_mae < 0.5
    assert rep.year_total == 12 and rep.year_match == 8 and rep.unidentified == 4
    assert rep.proposed_classifier is not None and rep.heldout_accuracy >= 0.75
    assert rep.validation.n_folds >= 2 and len(rep.validation.tracks) == 12
    assert rep.proposed_bpm_min == 153 and rep.proposed_bpm_max == 200
    text = rep.as_text()
    assert "Temas de referencia usados: 12" in text

    calibration.apply(conn, cfg, rep, accept_classifier=True, accept_bpm=True)
    assert library.load_classifier() is not None
    assert config.load().bpm_min == 153
    # los datos verificados no se tocan al recalcular
    assert all(r["vtype_src"] == "manual" for r in conn.execute("SELECT vtype_src FROM tracks"))

    calibration.reset_defaults(conn, cfg)
    assert library.load_classifier() is None
    assert config.load().bpm_min == 120


def test_too_few_per_class():
    conn = db.connect(library.db_path())
    rng = np.random.default_rng(0)
    d = rng.standard_normal(vocal.EMB_DIM)
    for i in range(6):
        _ref(conn, i, i == 0, 175.0, 175.0, rng, d)
    rep = calibration.compute(conn, config.load())
    assert rep.proposed_classifier is None
    assert any("al menos 5" in w for w in rep.warnings)
