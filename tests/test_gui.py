"""Prueba de humo de la interfaz sin pantalla (QT_QPA_PLATFORM=offscreen)."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from analizador_makina import config, db, library, scanner  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app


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

    # clic en Tipo -> manual; clic en Escuchada con varias filas seleccionadas
    w._cell_clicked(w.proxy.index(0, COL["vtype"]))
    assert db.get_track(w.conn, tid)["vtype_src"] == "manual"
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
