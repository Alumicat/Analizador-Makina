"""Panel Revisar: mejor candidata, aceptar uno y en bloque; lo manual manda."""
from analizador_makina import db, library, review


def _track(conn, i, cands):
    tid = db.insert_track(conn, {"identity": f"r{i}", "path": f"/m/{i}.mp3", "folder": "/m",
                                 "filename": f"{i}.mp3", "artist": "A", "title": f"T{i}"})
    db.replace_candidates(conn, tid, cands)
    db.set_year_status(conn, tid, "review")
    return tid


def test_rank_prefers_confidence_then_oldest():
    c = [{"year": 2001, "source": "musicbrainz", "score": 1.0},
         {"year": 1996, "source": "discogs", "score": None},       # sin comprobar: 0,45
         {"year": 1997, "source": "acoustid", "score": 0.85},
         {"year": 1998, "source": "musicbrainz", "score": 0.95}]   # 0,855 ~ empata con 0,85 y 0,9
    ranked = review.rank(c)
    assert ranked[0][1]["year"] == 1997          # casi empatadas: la más antigua
    assert ranked[-1][1]["year"] == 1996


def test_two_sources_agree_bonus():
    c = [{"year": 1999, "source": "musicbrainz", "score": 0.7},
         {"year": 1999, "source": "discogs", "score": 1.0},
         {"year": 1995, "source": "musicbrainz", "score": 0.6}]
    assert review.rank(c)[0][1]["year"] == 1999


def test_accept_single_and_bulk_and_manual_wins():
    conn = db.connect(library.db_path())
    a = _track(conn, 1, [{"year": 1997, "source": "acoustid", "score": 0.8}])
    b = _track(conn, 2, [{"year": 2000, "source": "musicbrainz", "score": 0.9},
                         {"year": 1998, "source": "discogs", "score": 1.0}])
    c = _track(conn, 3, [{"year": 1999, "source": "acoustid", "score": 0.7}])
    d = _track(conn, 4, [])
    assert set(review.review_ids(conn)) == {a, b, c, d}
    assert review.accept_best(conn, [a]) == (1, 0)
    t = db.get_track(conn, a)
    assert t["year"] == 1997 and t["year_src"] == "manual" and t["year_status"] == "ok"
    db.set_field(conn, c, "year", 1990, "manual")           # el usuario ya lo corrigió
    done, skipped = review.accept_best(conn, [b, c, d])
    assert (done, skipped) == (1, 2)
    assert db.get_track(conn, b)["year"] == 2000           # 0,81 vs 0,6: gana MusicBrainz
    assert db.get_track(conn, c)["year"] == 1990           # lo manual manda
    # una identificación posterior no lo cambia
    assert db.set_field(conn, a, "year", 2005, "online") is False
    assert review.review_ids(conn) == [d]


def test_review_dialog(qapp):
    from analizador_makina.gui.review_dialog import ReviewDialog
    from PySide6.QtCore import Qt
    conn = db.connect(library.db_path())
    ids = [_track(conn, i, [{"year": 1990 + i, "source": "acoustid", "score": 0.8}]) for i in range(3)]
    dlg = ReviewDialog(conn)
    assert dlg.table.rowCount() == 3
    dlg.table.cellWidget(0, 6).click()                      # un clic en la fila
    assert dlg.table.rowCount() == 2
    dlg._check_all(True)
    dlg.accept_checked(confirm=False)                       # en bloque
    assert dlg.table.rowCount() == 0
    assert all(db.get_track(conn, t)["year_src"] == "manual" for t in ids)
