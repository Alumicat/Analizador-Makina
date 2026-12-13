"""Pruebas de las correcciones de la 0.2.3."""
import logging

from analizador_makina import db, library


def _fake_mp3(path):
    path.write_bytes(b"ID3" + b"\x00" * 64)


def test_scan_worker_varias_carpetas_sin_keyerror(tmp_path, caplog):
    """0.2.0-0.2.2: scan_folder devuelve la clave 'retry' y el hilo de escaneo no la
    tenía en su total: KeyError tras la primera carpeta, que dejaba sin escanear las demás."""
    from analizador_makina.gui.workers import ScanWorker

    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    _fake_mp3(a / "uno.mp3")
    _fake_mp3(b / "dos.mp3")
    conn = db.connect(library.db_path())
    db.add_folder(conn, str(a))
    db.add_folder(conn, str(b))
    conn.close()

    w = ScanWorker([str(a), str(b)])
    got = []
    w.finished_scan.connect(got.append)
    with caplog.at_level(logging.ERROR, logger="analizador.workers"):
        w.run()   # en este hilo: basta para probar la lógica

    assert not [r for r in caplog.records if r.levelno >= logging.ERROR], caplog.text
    assert got and got[0]["new"] == 2
    assert "retry" in got[0]
    conn = db.connect(library.db_path())
    paths = {r["path"] for r in conn.execute("SELECT path FROM tracks")}
    conn.close()
    assert any(p.endswith("uno.mp3") for p in paths)
    assert any(p.endswith("dos.mp3") for p in paths)
