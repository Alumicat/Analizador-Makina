"""Prueba de humo de la interfaz sin pantalla (QT_QPA_PLATFORM=offscreen)."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from analizador_makina import config, db, library, scanner  # noqa: E402


def test_main_window_flow(qapp, music_folder, tmp_path, monkeypatch):
    from PySide6.QtCore import Qt

    from analizador_makina.gui import main_window
    from analizador_makina.gui.table_model import COL

    monkeypatch.setattr(main_window.QMessageBox, "question", lambda *a, **k: main_window.QMessageBox.No)
    monkeypatch.setattr(main_window.QMessageBox, "information", lambda *a, **k: None)
    warnings = []
    monkeypatch.setattr(main_window.QMessageBox, "warning", lambda *a, **k: warnings.append(a[2] if len(a) > 2 else ""))
    conn = db.connect(library.db_path())
    db.add_folder(conn, str(music_folder))
    scanner.scan_folder(conn, str(music_folder))
    library.AnalysisRunner(library.db_path(), config.load(), workers=2).run()

    cfg = config.load()
    cfg.first_run_done = True
    cfg.online_enabled = False
    w = main_window.MainWindow(cfg)
    w._startup = lambda: None
    assert w.model.rowCount() == 6

    # filtros combinados y limpiar
    w.f_text.setText("tema")
    w.apply_filters()
    assert w.proxy.rowCount() == 5
    w.f_ext.setCurrentIndex(w.f_ext.findData("flac"))
    w.apply_filters()
    assert w.proxy.rowCount() == 1
    w.clear_filters()
    assert w.proxy.rowCount() == 6
    w.f_cmode.setCurrentIndex(w.f_cmode.findData("with"))
    w.apply_filters()
    assert w.proxy.rowCount() == 0
    w.clear_filters()

    # editar año, BPM, tono y comentario (quedan manuales)
    w.proxy.sort(COL["artist"], Qt.AscendingOrder)
    idx = w.proxy.index(0, COL["year"])
    assert w.proxy.setData(idx, "1996")
    tid = w.proxy.data(idx, Qt.UserRole + 2)
    assert db.get_track(w.conn, tid)["year_src"] == "manual"
    assert w.proxy.setData(w.proxy.index(0, COL["bpm"]), "174,5")
    assert w.proxy.setData(w.proxy.index(0, COL["musical_key"]), "La menor")
    assert db.get_track(w.conn, tid)["musical_key"] == "8A"
    assert not w.proxy.setData(w.proxy.index(0, COL["musical_key"]), "xyz")
    assert warnings
    assert w.proxy.setData(w.proxy.index(0, COL["comment"]), "para abrir sesión")

    # B1: un clic en Tipo no cambia nada; se cambia en el detalle con confirmación
    before = dict(db.get_track(w.conn, tid))
    w._cell_clicked(w.proxy.index(0, COL["vtype"]))
    after = db.get_track(w.conn, tid)
    assert (after["vtype"], after["vtype_src"]) == (before["vtype"], before["vtype_src"])
    from analizador_makina.gui import detail_panel
    w.detail.show_track(tid)
    w.detail.cmb_type.setCurrentIndex(1)
    monkeypatch.setattr(detail_panel.QMessageBox, "question", lambda *a, **k: detail_panel.QMessageBox.No)
    w.detail._change_type()
    assert db.get_track(w.conn, tid)["vtype_src"] == before["vtype_src"]      # cancelado
    monkeypatch.setattr(detail_panel.QMessageBox, "question", lambda *a, **k: detail_panel.QMessageBox.Yes)
    w.detail.cmb_type.setCurrentIndex(1)
    w.detail._change_type()
    t = db.get_track(w.conn, tid)
    assert (t["vtype"], t["vtype_src"]) == ("vocal", "manual")
    assert w.model.data(w.model.index(w.model.index_by_id[tid], COL["vtype"])) == "Vocal"

    # B9: género editable desde la tabla y filtrable
    row0 = w.proxy.mapFromSource(w.model.index(w.model.index_by_id[tid], COL["genre"]))
    assert w.proxy.setData(row0, "Makina")
    assert db.get_track(w.conn, tid)["genre_src"] == "manual"
    w.f_genre.setCurrentIndex(w.f_genre.findData("Makina"))
    w.apply_filters()
    assert w.proxy.rowCount() == 1
    w.clear_filters()

    # B7: fila que suena resaltada e "Ir al tema" aunque los filtros la oculten
    from analizador_makina.gui.delegates import PLAY_STATE_ROLE
    from analizador_makina.gui.table_model import LISTENED_BG, PLAYING_BG
    w.model.set_playing(tid)
    row = w.model.index_by_id[tid]
    # C1: icono vectorial; en la fila que suena, pausa (si suena) o play (si está en pausa)
    assert w.model.data(w.model.index(row, COL["play"])) == ""
    w.model.set_playing_active(True)
    assert w.model.data(w.model.index(row, COL["play"]), PLAY_STATE_ROLE) == "pause"
    w.model.set_playing_active(False)
    assert w.model.data(w.model.index(row, COL["play"]), PLAY_STATE_ROLE) == "play"
    other = next(r for r in range(w.model.rowCount()) if r != row)
    assert w.model.data(w.model.index(other, COL["play"]), PLAY_STATE_ROLE) == "play"
    assert w.model.data(w.model.index(row, COL["title"]), Qt.BackgroundRole).color() == PLAYING_BG
    assert w.model.data(w.model.index(row, COL["title"]), Qt.FontRole).bold()
    w.f_text.setText("zzz-no-coincide")
    w.apply_filters()
    assert w.proxy.rowCount() == 0
    w.goto_playing(tid)
    assert w.proxy.rowCount() == 6 and w.selected_ids() == [tid]

    # B3: escuchada -> celda verde
    db.set_listened(w.conn, [tid], True)
    w.model.refresh_track(tid)
    assert w.model.data(w.model.index(row, COL["listened"]), Qt.BackgroundRole).color() == LISTENED_BG
    db.set_listened(w.conn, [tid], False)
    w.model.refresh_track(tid)

    # B6: texto de búsqueda propio
    w.detail.show_track(tid)
    w.detail.ed_search.setText("Otro Artista - Otro Título")
    sent = []
    w.detail.reidentify_requested.disconnect()
    w.detail.reidentify_requested.connect(sent.append)
    w.detail._search_again()
    assert db.get_track(w.conn, tid)["search_text"] == "Otro Artista - Otro Título" and sent == [tid]

    # clic en Escuchada con varias filas seleccionadas
    w.table.selectAll()
    w._cell_clicked(w.proxy.index(1, COL["listened"]))
    assert all(r["listened"] for r in w.conn.execute("SELECT listened FROM tracks"))

    # exportar lo que se ve
    out = tmp_path / "export.csv"
    monkeypatch.setattr(main_window.QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
    w.f_text.setText("Tema Uno")
    w.apply_filters()
    w.export_csv()
    lines = out.read_text(encoding="utf-8-sig").strip().splitlines()
    assert len(lines) == 2 and "Tema Uno" in lines[1]

    # abrir carpeta de un archivo inexistente: avisa sin romper
    w.conn.execute("UPDATE tracks SET path='/no/existe.mp3' WHERE id=?", (tid,))
    w.conn.commit()
    n = len(warnings)
    w.open_folder_of(tid)
    assert len(warnings) == n + 1
    w.close()


def test_listen_tracker():
    from analizador_makina.listen import ListenTracker

    t = ListenTracker(15)
    assert not any(t.feed(1000, True) for _ in range(10))   # 10 s sonando
    assert not t.feed(60_000, False)                          # en pausa no cuenta
    assert not t.feed(3_600_000, True) or t.played_ms <= 12_000  # salto de reloj acotado
    assert sum(t.feed(1000, True) for _ in range(10)) == 1    # llega a 15 s una sola vez
    t.new_track()
    t.user_unmarked()
    assert not any(t.feed(1000, True) for _ in range(30))


def test_dialogs_smoke(qapp, monkeypatch):
    """Ajustes (General, Géneros, Acerca de), calibración, exportar, actualización y reproductor."""
    from analizador_makina import __version__, genres, updater
    from analizador_makina.gui import dialogs
    from analizador_makina.gui.export_dialog import TAGS_TEXT, ExportOptionsDialog
    from analizador_makina.gui.player import PlayerBar
    from analizador_makina.gui.update_dialog import UpdateDialog

    conn = db.connect(library.db_path())
    cfg = config.load()
    genres.register_unmapped(conn, "Breakbeat", "discogs")
    tid = db.insert_track(conn, {"identity": "x", "path": "/m/x.mp3", "folder": "/m", "filename": "x.mp3"})
    db.set_field(conn, tid, "genre", "Breakbeat", "suggested")
    conn.commit()
    d = dialogs.SettingsDialog(cfg, conn=conn, tab="about")
    assert d.tabs.count() == 3 and d.tabs.currentIndex() == 2
    assert d.unmapped.rowCount() == 1
    monkeypatch.setattr(dialogs.QMessageBox, "information", lambda *a, **k: None)
    d.unmapped.selectRow(0)
    d.cmb_assign.setCurrentText("Otros")
    d._assign_styles()
    assert db.get_track(conn, tid)["genre"] == "Otros" and d.unmapped.rowCount() == 0
    d.doubt_low.setValue(0.3)
    d.doubt_high.setValue(0.7)
    d.save()
    assert (config.load().doubt_low, config.load().doubt_high) == (0.3, 0.7)

    from analizador_makina.gui.calibration_view import CalibrationView
    cal = CalibrationView(conn, cfg)
    assert set(cal.boxes) == {(g, t) for g in ("Makina", "Hardtrance", "Hardcore") for t in ("melodia", "vocal")}

    e = ExportOptionsDialog(cfg, 3, 1)
    assert e.chk_tags.isChecked() and e.chk_tags.text() == TAGS_TEXT

    rel = updater.parse_release({"tag_name": "v9.0.0", "body": "- Algo nuevo", "assets": [
        {"name": "AnalizadorMakina-9.0.0-windows.zip", "browser_download_url": "https://x/z.zip"}]})
    u = UpdateDialog(rel)
    assert u.btn_now.text() == "Actualizar ahora"

    p = PlayerBar()
    got = []
    p.goto_requested.connect(got.append)
    assert not p.btn_goto.isEnabled()
    p.track_id = 7
    p.btn_goto.setEnabled(True)
    p.btn_goto.click()
    assert got == [7] and p.minimumHeight() >= 72
    from analizador_makina.gui.player import IDLE_TEXT
    p.stop_track()
    assert p.lbl_name.text() == IDLE_TEXT and p.track_id is None and not p.btn_goto.isEnabled()


def test_detail_discogs_link_multi_track(qapp, monkeypatch):
    from analizador_makina import discogs_link
    from analizador_makina.gui import detail_panel

    conn = db.connect(library.db_path())
    cfg = config.load()
    tid = db.insert_track(conn, {"identity": "y", "path": "/m/y.mp3", "folder": "/m", "filename": "y.mp3"})
    db.set_field(conn, tid, "title", "Tema B", "filename")
    conn.commit()
    info = discogs_link.LinkInfo(kind="release", id=1, url="https://www.discogs.com/release/1", year=1999,
                                 master_year=1997, artist="DJ X", label="Bit Music", styles=["Makina"],
                                 tracks=[discogs_link.TrackOption("A", "Tema A", "", "6:00", 0.1),
                                         discogs_link.TrackOption("B", "Tema B (Original Mix)", "", "6:10", 0.9)])
    panel = detail_panel.DetailPanel(conn, cfg)
    panel.show_track(tid)
    chosen = {}

    def fake_exec(dlg):
        chosen["row"] = dlg.list.currentRow()       # propone la que más se parece
        chosen["master"] = dlg.has_master_choice
        dlg.chk_master.setChecked(chosen.get("want_master", True))
        return 1

    monkeypatch.setattr(detail_panel.TrackChoiceDialog, "exec", fake_exec)
    monkeypatch.setattr(detail_panel.QMessageBox, "information", lambda *a, **k: None)
    panel._link_tid = tid
    panel._link_done(info, "")
    t = db.get_track(conn, tid)
    assert chosen == {"row": 1, "master": True}
    assert (t["year"], t["year_src"]) == (1997, "discogs_manual")
    assert (t["title"], t["artist"], t["label"]) == ("Tema B (Original Mix)", "DJ X", "Bit Music")
    assert (t["genre"], t["genre_src"]) == ("Makina", "suggested")
    chosen["want_master"] = False             # desmarcar: el año de esta edición
    panel._link_done(info, "")
    assert db.get_track(conn, tid)["year"] == 1999
