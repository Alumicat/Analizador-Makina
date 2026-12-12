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


def test_cancel_then_resume_pending(music_folder):
    import threading
    import time

    conn = db.connect(library.db_path())
    scanner.scan_folder(conn, str(music_folder))
    total = db.count_pending(conn, "analyze")
    runner = library.AnalysisRunner(library.db_path(), config.load(), workers=1)
    runner.pause()  # empieza en pausa: no debe procesar nada
    th = threading.Thread(target=runner.run)
    th.start()
    time.sleep(1.5)
    assert runner.done == 0
    runner.resume()
    while runner.done == 0:
        time.sleep(0.05)
    runner.cancel()
    th.join(60)
    left = db.count_pending(conn, "analyze")
    assert 0 < left < total  # canceló a medias, lo pendiente sigue en la cola
    # "al abrir la app de nuevo": otro runner retoma lo pendiente
    assert library.AnalysisRunner(library.db_path(), config.load(), workers=2).run() == "terminado"
    assert db.count_pending(conn, "analyze") == 0
