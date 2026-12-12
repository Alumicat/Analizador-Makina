"""Regla inviolable: el análisis completo no modifica ningún archivo."""
import hashlib
import os
import shutil

from analizador_makina import config, db, library, scanner


def snapshot(folder):
    out = {}
    for root, _, files in os.walk(folder):
        for f in files:
            p = os.path.join(root, f)
            st = os.stat(p)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, folder)] = (hashlib.sha256(fh.read()).hexdigest(), st.st_mtime_ns, st.st_size)
    return out


def test_full_analysis_does_not_touch_files(music_folder, tmp_path, monkeypatch):
    work = tmp_path / "copia"
    shutil.copytree(music_folder, work)
    before = snapshot(work)

    conn = db.connect(library.db_path())
    db.add_folder(conn, str(work))
    stats = scanner.scan_folder(conn, str(work))
    assert stats["new"] == 6  # 5 válidos + 1 corrupto (marcado con error)
    cfg = config.load()
    runner = library.AnalysisRunner(library.db_path(), cfg, workers=2)
    assert runner.run() == "terminado"

    # identificación sin red: solo etiqueta / nombre, sin tocar archivos
    from analizador_makina.online import identify

    ident = identify.Identifier(conn, cfg, offline=True)
    ident.process_pending(limit=100)

    # reescaneo (no debe releer ni cambiar nada)
    scanner.scan_folder(conn, str(work))
    after = snapshot(work)
    assert before == after

    rows = conn.execute("SELECT filename, status, bpm, year, year_src FROM tracks").fetchall()
    by_name = {r["filename"]: r for r in rows}
    assert by_name["Roto - Corrupto.mp3"]["status"] == "error"
    assert by_name["01 - DJ Prueba - Tema Uno (Original Mix).mp3"]["year"] == 1997
    assert by_name["01 - DJ Prueba - Tema Uno (Original Mix).mp3"]["year_src"] == "tag"
    ok = [r for r in rows if r["status"] == "ok"]
    assert len(ok) == 5 and all(r["bpm"] for r in ok)
