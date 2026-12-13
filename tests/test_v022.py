"""0.2.2: migración con referencias, filas completas (C3), calibración por género y tipo (C2),
icono de reproducir (C1), nombre visible (B11) y canalización del icono (B12)."""
import json
import os
import re
import sqlite3
import struct
import zipfile

import numpy as np
import pytest

from analizador_makina import (APP_DIR_NAME, APP_NAME, calibration, config, db, diagnostics, genre_model, genres,
                               library, migrations, platform_utils, review, updater, vocal)

from test_migrations import dump, make_v010_db


# ---------------------------------------------------------------- migración
def test_migrate_021_to_022_keeps_everything_and_moves_references(tmp_path):
    """Base de datos de 0.2.1 (esquema 2) con referencias -> 0.2.2, sin perder nada."""
    p = str(tmp_path / "biblioteca.sqlite")
    make_v010_db(p)                       # temas 1 y 2 son referencias con el tipo verificado
    c = sqlite3.connect(p)
    migrations.migrate(c, p, target=2)
    assert migrations.current_version(c) == 2
    c.execute("UPDATE tracks SET genre='Makina', genre_src='manual', label='Sello' WHERE id=1")
    c.execute("UPDATE tracks SET is_reference=1, vtype_src='analysis' WHERE id=3")
    c.execute("DELETE FROM verified WHERE track_id=3")      # referencia SIN tipo confirmado
    c.commit()
    c.close()
    before = dump(p)
    conn = db.connect(p)
    assert migrations.current_version(conn) == migrations.LATEST == 3
    conn.close()
    after = dump(p)
    for table, rows in before.items():
        assert len(after[table]) == len(rows), table
        for old, new in zip(rows, after[table]):
            assert {k: new[k] for k in old} == old, (table, old.get("id"))
    t = {r["id"]: r for r in after["tracks"]}
    assert (t[1]["ref_type"], t[1]["ref_genre"]) == ("vocal", None)      # «Sin género asignado · vocal»
    assert (t[2]["ref_type"], t[2]["ref_genre"]) == ("melodia", None)
    assert t[3]["is_reference"] == 1 and t[3]["ref_type"] is None      # sigue siendo referencia (sin tipo)
    assert all(r["locked"] == 0 for r in after["tracks"])
    backups = migrations.list_backups(p)
    assert backups and dump(backups[-1])["tracks"] == before["tracks"]
    # se ven en la calibración, en las secciones temporales
    conn = db.connect(p)
    secs = calibration.sections(conn, config.Config())
    assert [r["id"] for r in secs[(None, "vocal")]] == [1]
    assert [r["id"] for r in secs[(None, "melodia")]] == [2]
    assert [r["id"] for r in secs[(None, None)]] == [3]


def test_sample_migration_selfcheck(tmp_path):
    assert "OK" in migrations.sample_check(str(tmp_path))


def test_later_migrations_respect_locked_rows():
    """Regla para el futuro: toda migración (desde la 3) que cambie tracks excluye las filas completas."""
    for v, (_desc, stmts) in migrations.MIGRATIONS.items():
        if v < 3:
            continue
        for sql in stmts:
            if re.match(r"\s*UPDATE\s+tracks\b", sql, re.I):
                assert "locked=0" in sql.replace(" ", ""), (v, sql)


# ---------------------------------------------------------------- C3: filas completas
def _track(conn, i, **fields):
    tid = db.insert_track(conn, {"identity": f"h{i}", "path": f"/m/{i}.mp3", "folder": "/m", "filename": f"{i}.mp3"})
    for k, v in fields.items():
        db.set_field(conn, tid, k, v, "tag", commit=False)
    conn.commit()
    return tid


def test_locked_row_is_not_modified_by_anything():
    conn = db.connect(library.db_path())
    cfg = config.load()
    tid = _track(conn, 1, artist="DJ", title="Tema", year=1997, vtype="vocal", genre="Makina", bpm=175.0)
    db.save_analysis(conn, tid, {"bpm_raw": 175.0, "vocal_features": {}, "embedding": np.zeros(1024)})
    db.set_locked(conn, [tid], True)
    snap = dict(db.get_track(conn, tid))
    an = dict(db.get_analysis(conn, tid))
    # edición manual, comentario, verificación, búsqueda
    assert not db.set_field(conn, tid, "year", 1999, "manual")
    assert not db.set_comment(conn, tid, "x")
    assert not db.set_verified(conn, tid, "vtype", True)
    assert not db.set_search_text(conn, tid, "otra cosa")
    # análisis y recálculo
    library.apply_analysis(conn, tid, {"bpm_raw": 140.0, "key": "8A", "vocal_features": {},
                                       "embedding": np.ones(1024)}, cfg, None)
    library.recompute_from_analysis(conn, cfg, None)
    assert library.enqueue_reanalysis(conn, [tid]) == 1
    # identificación
    db.set_year_status(conn, tid, "review")
    db.mark_retry(conn, tid, "HTTP 503")
    db.save_ident(conn, tid, 2001, "x", "high")
    db.replace_candidates(conn, tid, [{"year": 2001, "source": "discogs"}])
    # revisar años, enlace de Discogs, estilos sin asignar, género por audio
    assert review.accept_best(conn, [tid]) == (0, 1)
    from analizador_makina import discogs_link
    info = discogs_link.LinkInfo("release", 1, "u", 2001, None, "Otro", "Sello", ["Hardcore"], [])
    with pytest.raises(discogs_link.LinkError):
        discogs_link.apply(conn, cfg, tid, info, None, True)
    conn.execute("UPDATE tracks SET genre_src='suggested' WHERE id=?", (tid,))    # (solo para probar assign)
    conn.commit()
    snap["genre_src"] = "suggested"
    genres.assign(conn, cfg, "Makina", "Hardcore")
    assert not genre_model.set_audio_genre(conn, tid, "Hardtrance")
    assert not calibration.assign_section(conn, tid, "Hardcore", "melodia")      # cambiaría tipo y género
    now = dict(db.get_track(conn, tid))
    assert {k: now[k] for k in snap if k != "updated_at"} == {k: snap[k] for k in snap if k != "updated_at"}
    assert dict(db.get_analysis(conn, tid)) == an
    assert db.get_candidates(conn, tid) == []
    # siguen operativos: escuchada, el estado «no encontrado» y la propia marca
    db.set_listened(conn, [tid], True)
    db.mark_status(conn, tid, "not_found")
    t = db.get_track(conn, tid)
    assert t["listened"] == 1 and t["status"] == "not_found"
    db.set_locked(conn, [tid], False)
    assert db.set_field(conn, tid, "year", 1999, "manual")


def test_identify_queue_skips_locked():
    from test_identify import make

    conn, tid, ident = make({"musicbrainz": {"recordings": []}}, track={"title": ("Raro", "filename")})
    db.enqueue(conn, [tid], "identify")
    db.set_locked(conn, [tid], True)
    assert ident.process_pending() == "terminado"
    t = db.get_track(conn, tid)
    assert t["year_status"] == "pending" and t["identified"] == 0


def test_missing_key_fields():
    conn = db.connect(library.db_path())
    tid = _track(conn, 2, year=1997, vtype="dudoso")
    assert db.missing_key_fields(db.get_track(conn, tid)) == ["tipo", "género"]
    assert db.count_locked(conn) == (0, 1)
    assert db.split_locked(conn, [tid]) == ([tid], 0)


# ---------------------------------------------------------------- C2: secciones
def test_sections_assign_move_remove():
    conn = db.connect(library.db_path())
    cfg = config.load()
    secs = calibration.sections(conn, cfg)
    assert list(secs) == [(g, t) for g in ("Makina", "Hardtrance", "Hardcore") for t in ("melodia", "vocal")]
    assert calibration.section_name("Makina", "melodia") == "Makina melódico"
    cfg.genres = ["Makina", "Hardtrance", "Hardcore", "Jumpstyle", "Otros"]    # un género nuevo en Ajustes
    assert ("Jumpstyle", "vocal") in calibration.sections(conn, cfg)
    assert not any(g == "Otros" for g, _ in calibration.sections(conn, cfg))

    tid = _track(conn, 3, artist="DJ", title="Tema", vtype="melodia", genre="Hardcore")
    assert calibration.assign_section(conn, tid, "Makina", "vocal")
    t = db.get_track(conn, tid)
    assert (t["vtype"], t["vtype_src"], t["genre"], t["genre_src"]) == ("vocal", "manual", "Makina", "manual")
    assert db.verified_fields(conn, tid) >= {"vtype", "genre"} and t["is_reference"] == 1
    assert db.count_pending(conn, "analyze") == 1             # sin analizar: a la cola
    ch = calibration.move_to_section(conn, [tid], "Hardtrance", "melodia")
    t = db.get_track(conn, tid)
    assert ch.done == [tid] and (t["vtype"], t["genre"], t["ref_genre"], t["ref_type"]) == \
        ("melodia", "Hardtrance", "Hardtrance", "melodia")
    calibration.remove_reference(conn, tid)
    t = db.get_track(conn, tid)
    assert t["is_reference"] == 0 and t["ref_type"] is None
    assert (t["vtype"], t["genre"]) == ("melodia", "Hardtrance")          # los datos se quedan
    assert not ({"vtype", "genre"} & db.verified_fields(conn, tid))
    # fila completa: se puede poner en la sección que ya coincide, no en otra
    db.set_locked(conn, [tid], True)
    ch = calibration.move_to_section(conn, [tid], "Makina", "vocal")
    assert ch.locked == [tid] and "completos" in ch.message()
    assert calibration.assign_section(conn, tid, "Hardtrance", "melodia")
    assert db.get_track(conn, tid)["is_reference"] == 1


def test_add_files_to_section(music_folder):
    conn = db.connect(library.db_path())
    files = sorted(str(p) for p in music_folder.rglob("*.flac")) + [str(music_folder / "Roto - Corrupto.mp3")]
    ch = calibration.add_to_section(conn, files + ["/no/existe.mp3"], "Hardcore", "vocal")
    assert len(ch.done) == 2 and ch.errors == ["/no/existe.mp3"] and "no se pudieron leer" in ch.message()
    t = db.get_track(conn, ch.done[0])
    assert (t["ref_genre"], t["ref_type"], t["vtype"], t["genre"]) == ("Hardcore", "vocal", "vocal", "Hardcore")


def _emb(rng, gdir, vdir, v):
    return rng.standard_normal(vocal.EMB_DIM) * 0.5 + gdir * 0.6 + (1 if v else -1) * vdir * 0.4


def _make_refs(conn, per_genre=12, genres_=("Makina", "Hardtrance", "Hardcore"), seed=5, mislabel=None):
    rng = np.random.default_rng(seed)
    vdir = rng.standard_normal(vocal.EMB_DIM)
    gdirs = {g: rng.standard_normal(vocal.EMB_DIM) for g in genres_}
    bpm = {"Makina": 175.0, "Hardtrance": 145.0, "Hardcore": 190.0}
    ids = []
    for g in genres_:
        n = per_genre[g] if isinstance(per_genre, dict) else per_genre
        for i in range(n):
            v = i % 2 == 1
            tid = db.insert_track(conn, {"identity": f"{g}{i}", "path": f"/r/{g}{i}.mp3", "folder": "/r",
                                         "filename": f"{g} {i}.mp3"})
            db.set_field(conn, tid, "artist", f"Art {g} {i}", "tag")
            db.set_field(conn, tid, "title", f"Tit {i}", "tag")
            db.save_analysis(conn, tid, {"bpm_raw": bpm[g] + rng.normal(0, 2), "vocal_features":
                                         {k: 0.0 for k in vocal.FEATURE_NAMES}, "embedding": _emb(rng, gdirs[g], vdir, v)})
            sec = (g, "vocal" if v else "melodia")
            if mislabel is not None and len(ids) == mislabel:
                sec = ("Hardcore" if g != "Hardcore" else "Makina", sec[1])
            calibration.assign_section(conn, tid, *sec)
            ids.append(tid)
    return ids, rng, gdirs, vdir


def test_retrain_report_sections_genre_and_apply():
    conn = db.connect(library.db_path())
    cfg = config.load()
    ids, rng, gdirs, vdir = _make_refs(conn, mislabel=0)
    # biblioteca: uno sin género, uno con género manual, uno sugerido por Discogs y uno completo
    lib = []
    for i, src in enumerate((None, "manual", "suggested", "locked")):
        tid = db.insert_track(conn, {"identity": f"lib{i}", "path": f"/b/{i}.mp3", "folder": "/b",
                                     "filename": f"{i}.mp3"})
        db.save_analysis(conn, tid, {"bpm_raw": 190.0, "vocal_features": {}, "embedding":
                                     _emb(rng, gdirs["Hardcore"], vdir, True)})
        if src in ("manual", "suggested"):
            db.set_field(conn, tid, "genre", "Makina", src)
        if src == "locked":
            db.set_locked(conn, [tid], True)
        lib.append(tid)
    rep = calibration.compute(conn, cfg)
    assert rep.type_total == 36 and rep.proposed_classifier is not None
    assert {(s.genre, s.vtype) for s in rep.section_stats} == {(g, t) for g in gdirs for t in ("melodia", "vocal")}
    assert sum(s.type_n for s in rep.section_stats) == 36 and sum(s.genre_n for s in rep.section_stats) == 36
    assert rep.type_confusion is not None and sum(map(sum, rep.type_confusion)) == 36
    g = rep.genre
    assert g.counts == {"Makina": 11, "Hardtrance": 12, "Hardcore": 13}
    assert g.eligible and g.validation.balanced > 0.8 and g.proposed is not None
    assert any(m.track_id == ids[0] and m.says.startswith("género") for m in rep.mismatches)   # el mal puesto
    text = rep.sections_text()
    assert "Makina melódico" in text and "Matriz de confusión del género" in text

    calibration.apply(conn, cfg, rep, accept_classifier=True, accept_bpm=False, genre_action="activate")
    assert genre_model.load_active() is not None
    t = [db.get_track(conn, x) for x in lib]
    assert (t[0]["genre"], t[0]["genre_src"]) == ("Hardcore", "audio_suggested")
    assert (t[1]["genre"], t[1]["genre_src"]) == ("Makina", "manual")
    assert (t[2]["genre"], t[2]["genre_src"]) == ("Makina", "suggested")
    assert t[3]["genre"] is None                                   # fila completa: nada
    # las referencias siguen con su género de sección
    assert all(db.get_track(conn, x)["genre_src"] == "manual" for x in ids)

    calibration.apply(conn, cfg, rep, False, False, genre_action="deactivate")
    assert genre_model.load_active() is None and db.get_track(conn, lib[0])["genre"] is None


def test_genre_not_suggested_without_10_per_genre():
    conn = db.connect(library.db_path())
    _make_refs(conn, per_genre={"Makina": 12, "Hardtrance": 9, "Hardcore": 12})
    rep = calibration.compute(conn, config.load())
    assert not rep.genre.eligible and rep.genre.proposed is None
    assert any("Hardtrance (9)" in r for r in rep.genre.reasons)
    assert "No se sugerirá" in rep.genre.text()


def test_genre_not_suggested_below_80_percent():
    rng = np.random.default_rng(0)
    inputs = [{"feats": {"bpm": 170.0}, "emb": rng.standard_normal(vocal.EMB_DIM)} for _ in range(36)]
    labels = ["Makina", "Hardtrance", "Hardcore"] * 12
    rep = genre_model.evaluate(inputs, labels, list(range(36)), ["Makina", "Hardtrance", "Hardcore"])
    assert not rep.eligible and any("debe superar el 80" in r for r in rep.reasons)


def test_diagnostics_include_genre(tmp_path):
    conn = db.connect(library.db_path())
    _make_refs(conn, per_genre=3)
    out = tmp_path / "d.zip"
    info = diagnostics.export(conn, config.load(), str(out))
    assert info["temas"] == 9
    meta = json.loads(zipfile.ZipFile(out).read("diagnostico.json"))
    assert meta["formato"] == 2 and meta["generos"] == ["Makina", "Hardtrance", "Hardcore"]
    t = meta["temas"][0]
    assert t["genero_usuario"] == "Makina" and t["seccion"] in ("Makina melódico", "Makina vocal")
    assert t["bpm"] and "Art " not in json.dumps(meta)                # sin artistas ni títulos
    inputs, labels, _ids = diagnostics.load(str(out))
    assert len(inputs) == 9


# ---------------------------------------------------------------- GUI
def test_lock_flow_in_main_window(qapp, monkeypatch):
    from PySide6.QtCore import Qt

    from analizador_makina.gui import detail_panel, main_window
    from analizador_makina.gui.table_model import COL, LOCKED_BG

    conn = db.connect(library.db_path())
    a = _track(conn, 10, artist="A", title="Uno", year=1997, vtype="vocal", genre="Makina")
    b = _track(conn, 11, artist="B", title="Dos")                     # le faltan año, tipo y género
    cfg = config.load()
    cfg.first_run_done = True
    cfg.online_enabled = False
    w = main_window.MainWindow(cfg)
    w._startup = lambda: None
    from analizador_makina import __version__
    assert w.windowTitle().startswith(f"Ordena tu música {__version__}")
    asked = []
    answer = {"v": main_window.QMessageBox.No}

    def question(*args, **kw):
        asked.append(args[2])
        return answer["v"]

    monkeypatch.setattr(main_window.QMessageBox, "question", question)
    warnings = []
    monkeypatch.setattr(main_window.QMessageBox, "warning", lambda *x, **k: warnings.append(x[2]))
    w.model.on_error = warnings.append

    def idx(tid, col):
        return w.proxy.mapFromSource(w.model.index(w.model.index_by_id[tid], COL[col]))

    # A tiene los datos clave: se marca sin preguntar
    w._cell_clicked(idx(a, "locked"))
    assert db.is_locked(w.conn, a) and asked == []
    # B: «Faltan datos: ¿marcar como completo igualmente?»; No -> no se marca
    w._cell_clicked(idx(b, "locked"))
    assert asked and asked[-1].startswith("Faltan datos: ¿marcar como completo igualmente?")
    assert "año, tipo, género" in asked[-1] and not db.is_locked(w.conn, b)
    answer["v"] = main_window.QMessageBox.Yes
    w._cell_clicked(idx(b, "locked"))
    assert db.is_locked(w.conn, b)
    assert w.lbl_locked.text() == "🔒 2 de 2 completos"
    # no editable desde la tabla
    assert not (w.proxy.flags(idx(a, "year")) & Qt.ItemIsEditable)
    assert not w.proxy.setData(idx(a, "year"), "2000") and warnings
    assert db.get_track(w.conn, a)["year"] == 1997
    assert w.model.data(w.model.index(w.model.index_by_id[a], COL["title"]), Qt.BackgroundRole).color() == LOCKED_BG
    # ni desde el panel de detalle (reproducir y abrir carpeta siguen)
    w.detail.show_track(a)
    assert w.detail.lbl_locked.isVisibleTo(w.detail) and not w.detail.btn_type.isEnabled()
    assert not w.detail.btn_link.isEnabled() and w.detail.comment.isReadOnly()
    monkeypatch.setattr(detail_panel.QMessageBox, "information", lambda *x, **k: None)
    w.detail.comment.setPlainText("cambio")
    w.detail._save_comment()
    assert db.get_track(w.conn, a)["comment"] == ""
    # escuchada sigue funcionando
    w._cell_clicked(idx(a, "listened"))
    assert db.get_track(w.conn, a)["listened"] == 1
    # filtro Completo
    w.f_locked.setCurrentIndex(2)
    w.apply_filters()
    assert w.proxy.rowCount() == 0
    w.f_locked.setCurrentIndex(1)
    w.apply_filters()
    assert w.proxy.rowCount() == 2
    w.clear_filters()
    # acciones masivas: saltan las completas e informan
    w.reanalyze([a, b])
    assert "2 completos saltados" in w.statusBar().currentMessage()
    # desbloquear pide confirmación
    answer["v"] = main_window.QMessageBox.No
    w._cell_clicked(idx(a, "locked"))
    assert "¿Desbloquear 1 tema?" in asked[-1] and db.is_locked(w.conn, a)
    answer["v"] = main_window.QMessageBox.Yes
    w._cell_clicked(idx(a, "locked"))
    assert not db.is_locked(w.conn, a)
    w.close()


def test_calibration_tab_play_and_sections(qapp, monkeypatch):
    from analizador_makina.gui import calibration_view, main_window

    conn = db.connect(library.db_path())
    ids, *_ = _make_refs(conn, per_genre=2)
    cfg = config.load()
    cfg.first_run_done = True
    cfg.online_enabled = False
    w = main_window.MainWindow(cfg)
    w._startup = lambda: None
    w.open_calibration()
    assert w.tabs.currentWidget() is w.calibration and w.player.isVisibleTo(w)   # la barra sigue ahí
    cal = w.calibration
    box = cal.boxes[("Makina", "vocal")]
    assert box.table.rowCount() == 1 and "Menos de 10" in box.lbl_warn.text()
    # play -> se pide reproducir ese tema; el icono pasa a pausa en la fila que suena
    played = []
    monkeypatch.setattr(w, "play_or_pause", played.append)
    cal.play_requested.disconnect()
    cal.play_requested.connect(w.play_or_pause)
    btn = box.table.cellWidget(0, 0)
    btn.click()
    assert played == [box.ids[0]]
    pause_key = cal._icons["pause"].cacheKey()
    cal.set_playing(box.ids[0], True)
    assert btn.icon().cacheKey() == pause_key
    cal.set_playing(box.ids[0], False)
    assert btn.icon().cacheKey() != pause_key
    # mover y quitar varios
    monkeypatch.setattr(calibration_view.QMessageBox, "question", lambda *a, **k: calibration_view.QMessageBox.Yes)
    monkeypatch.setattr(calibration_view.QMessageBox, "information", lambda *a, **k: None)
    tid = box.ids[0]
    cal.move([tid], ("Hardcore", "melodia"))
    assert tid in cal.boxes[("Hardcore", "melodia")].ids
    cal.remove([tid])
    assert tid not in cal.boxes[("Hardcore", "melodia")].ids and db.get_track(conn, tid) is not None
    # un género nuevo en Ajustes trae sus dos secciones
    cfg.genres = ["Makina", "Hardtrance", "Hardcore", "Jumpstyle", "Otros"]
    cal.reload()
    assert ("Jumpstyle", "melodia") in cal.boxes and ("Jumpstyle", "vocal") in cal.boxes
    # reentrenar con pocas referencias: informe sin propuesta de género y con el motivo
    cal.retrain()
    assert "No se sugerirá ningún género" in cal.txt.toPlainText()
    w.close()


def test_play_icon_is_vector_and_sharp(qapp):
    """C1: triángulo de unos 18 px dibujado (no un carácter), nítido a escala 2."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QImage, QPainter

    from analizador_makina.gui import icons

    def render(pause, hover, scale):
        img = QImage(40 * scale, 40 * scale, QImage.Format_ARGB32)
        img.setDevicePixelRatio(scale)
        img.fill(Qt.white)
        p = QPainter(img)
        icons.draw_play_button(p, QRectF(0, 0, 40, 40), pause, hover)
        p.end()
        return img

    def accent_box(img):
        xs, ys = [], []
        for y in range(img.height()):
            for x in range(img.width()):
                c = img.pixelColor(x, y)
                if c.red() > 180 and c.blue() < 80 and c.green() < 190:      # ámbar
                    xs.append(x)
                    ys.append(y)
        return min(xs), max(xs), min(ys), max(ys)

    x0, x1, y0, y1 = accent_box(render(False, False, 2))
    assert 34 <= y1 - y0 <= 42          # ~18 px de alto (a escala 2: ~36 px reales)
    assert icons.play_path(icons.QPointF(20, 20)).elementCount() >= 3
    hover = render(False, True, 1)
    assert hover.pixelColor(20, 6) != render(False, False, 1).pixelColor(20, 6)     # resalte
    pause = render(True, False, 1)
    assert pause.pixelColor(20, 20) == pause.pixelColor(0, 0)       # hueco entre las dos barras


# ---------------------------------------------------------------- B11 y B12
def test_name_change_keeps_internal_identifiers():
    """B11: cambia el nombre visible; nada de lo que usa el actualizador cambia."""
    assert APP_NAME == "Ordena tu música" and APP_DIR_NAME == "AnalizadorMakina"
    assert updater.EXE_NAME.startswith("AnalizadorMakina")
    assert platform_utils.data_dir().endswith("datos_app")           # pruebas: carpeta propia
    rel = updater.parse_release({"tag_name": "v0.2.2", "body": "", "assets": [
        {"name": "AnalizadorMakina-0.2.2-windows.zip", "browser_download_url": "https://x/z.zip"},
        {"name": "AnalizadorMakina-0.2.2-windows.zip.sha256", "browser_download_url": "https://x/z.sha256"}]})
    assert rel.version == "0.2.2" and rel.sha_url
    spec = open(os.path.join(os.path.dirname(__file__), "..", "scripts", "AnalizadorMakina.spec"),
                encoding="utf-8").read()
    assert 'name="AnalizadorMakina"' in spec
    ps1 = open(os.path.join(os.path.dirname(__file__), "..", "scripts", "build_exe.ps1"), encoding="utf-8").read()
    assert "AnalizadorMakina-$version-windows.zip" in ps1


def test_icon_pipeline(qapp, tmp_path):
    """B12: PNG -> .ico con varios tamaños que Windows (y Qt) saben leer."""
    import importlib.util

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage, QImageReader

    spec = importlib.util.spec_from_file_location(
        "make_icon", os.path.join(os.path.dirname(__file__), "..", "scripts", "make_icon.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    png = tmp_path / "icono.png"
    img = QImage(600, 400, QImage.Format_ARGB32)       # no cuadrado: se centra
    img.fill(QColor("#e08e00"))
    assert img.save(str(png))
    ico = tmp_path / "icono.ico"
    sizes = mod.png_to_ico(str(png), str(ico))
    assert sizes == [16, 20, 24, 32, 40, 48, 64, 128, 256]
    data = ico.read_bytes()
    assert struct.unpack("<HHH", data[:6]) == (0, 1, len(sizes))
    r = QImageReader(str(ico))
    if r.canRead():
        assert not r.read().isNull()
    from analizador_makina import app

    assert app.app_icon_path() is None or app.app_icon_path().endswith("icono.png")
    assert Qt.transparent is not None
