"""Si un proceso de análisis muere, el resto sigue y el tema culpable acaba con error."""
from analizador_makina import config, db, library, scanner


def test_worker_crash_recovers(music_folder, monkeypatch):
    monkeypatch.setenv("ANALIZADOR_TEST_CRASH_ON", "Tema Tres")
    conn = db.connect(library.db_path())
    scanner.scan_folder(conn, str(music_folder))
    runner = library.AnalysisRunner(library.db_path(), config.load(), workers=2)
    assert runner.run() == "terminado"
    rows = {r["filename"]: r for r in conn.execute("SELECT filename, status, analyzed FROM tracks")}
    assert rows["Tercero - Tema Tres.wav"]["status"] == "error"
    good = [r for n, r in rows.items() if "Tres" not in n and "Corrupto" not in n]
    assert len(good) == 4 and all(r["analyzed"] == 1 for r in good)
