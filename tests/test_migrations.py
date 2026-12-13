"""Migración desde una base de datos de la versión 0.1.0 sin perder nada."""
import os
import sqlite3

import numpy as np
import pytest

from analizador_makina import db, library, migrations

SCHEMA_V010 = os.path.join(os.path.dirname(__file__), "data", "esquema_v0_1_0.sql")


def make_v010_db(path):
    """Base de datos con el esquema exacto de 0.1.0 y datos de ejemplo."""
    c = sqlite3.connect(path)
    c.executescript(open(SCHEMA_V010, encoding="utf-8").read())
    c.execute("INSERT INTO meta VALUES('schema','1')")
    c.execute("INSERT INTO folders VALUES('D:\\\\Musica\\\\Makina', 1.0)")
    emb = np.arange(1024, dtype=np.float16).tobytes()
    for i in range(1, 6):
        c.execute("""INSERT INTO tracks(id, identity, path, folder, filename, ext, file_size, duration, bitrate,
                     artist, artist_src, title, title_src, year, year_src, year_status, vtype, vtype_src,
                     vocal_prob, bpm, bpm_src, musical_key, musical_key_src, listened, comment, is_reference,
                     analyzed, added_at)
                     VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (i, f"id{i}", f"D:\\Musica\\Makina\\{i:02d} - DJ {i} - Tema.mp3", "D:\\Musica\\Makina",
                   f"{i:02d} - DJ {i} - Tema.mp3", "mp3", 1000 + i, 300.0 + i, 320, f"DJ {i}", "tag",
                   f"Tema {i}", "manual" if i == 2 else "tag", 1995 + i, "manual" if i == 3 else "tag",
                   "ok", "vocal" if i % 2 else "melodia", "manual", 0.7, 170.0 + i, "manual",
                   "8A", "analysis", i % 2, f"comentario ñ {i}", 1 if i <= 2 else 0, 1, 1.0))
        c.execute("INSERT INTO verified VALUES(?, 'vtype')", (i,))
        c.execute("""INSERT INTO analysis(track_id, bpm_raw, vocal_features, vocal_prob, embedding, fingerprint,
                     fp_duration, seconds, analyzed_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                  (i, 85.0 + i, '{"speech_mean": 0.1}', 0.7, emb, "AQAAfp", 120.0, 2.0, 1.0))
        c.execute("INSERT INTO year_candidates(track_id, year, source, score) VALUES(?, 1996, 'acoustid', 0.8)", (i,))
    # un tema que en 0.1.0 se quedó sin respuesta por un 503
    c.execute("UPDATE tracks SET year_status='pending', year=NULL, year_src=NULL WHERE id=5")
    c.execute("INSERT INTO queue VALUES(5, 'identify', 'pending', 3, 0, 'Sin respuesta tras reintentos: HTTP 503', 0)")
    c.execute("INSERT INTO online_cache VALUES('k', '{}', 1.0)")
    c.commit()
    c.close()


def dump(path):
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    out = {}
    for t in ("folders", "tracks", "verified", "analysis", "year_candidates", "queue", "online_cache"):
        out[t] = [dict(r) for r in c.execute(f"SELECT * FROM {t} ORDER BY rowid")]
    c.close()
    return out


def test_migrate_from_v010_keeps_every_field(tmp_path):
    p = str(tmp_path / "biblioteca.sqlite")
    make_v010_db(p)
    before = dump(p)
    conn = db.connect(p)
    assert migrations.current_version(conn) == migrations.LATEST
    conn.close()
    after = dump(p)
    for table, rows in before.items():
        assert len(after[table]) == len(rows), table
        for old, new in zip(rows, after[table]):
            for k, v in old.items():
                if table == "tracks" and k == "year_status" and old["id"] == 5:
                    continue
                assert new[k] == v, (table, k, old.get("id"))
    t5 = next(r for r in after["tracks"] if r["id"] == 5)
    assert t5["year_status"] == "retry"           # el 503 de 0.1.0 no es "sin identificar"
    assert "genre" in after["tracks"][0] and "seg_embeddings" in after["analysis"][0]
    backups = migrations.list_backups(p)
    assert len(backups) == 1 and dump(backups[0])["tracks"] == before["tracks"]


def test_failed_migration_rolls_back(tmp_path):
    p = str(tmp_path / "biblioteca.sqlite")
    make_v010_db(p)
    before = dump(p)
    conn = sqlite3.connect(p)
    with pytest.raises(migrations.MigrationError):
        migrations.migrate(conn, p, fail_at=2)
    assert migrations.current_version(conn) == 1
    conn.close()
    assert dump(p) == before
    cols = [r[1] for r in sqlite3.connect(p).execute("PRAGMA table_info(tracks)")]
    assert "genre" not in cols                     # nada a medias


def test_keeps_last_5_backups(tmp_path):
    p = str(tmp_path / "biblioteca.sqlite")
    for i in range(7):
        make_v010_db(p) if not os.path.exists(p) else None
        conn = sqlite3.connect(p)
        conn.execute("UPDATE meta SET value='1' WHERE key='schema'")
        conn.commit()
        migrations.make_backup(conn, p, 1)
        conn.close()
    assert len(migrations.list_backups(p)) == 5


def test_newer_schema_refused(tmp_path):
    p = str(tmp_path / "b.sqlite")
    conn = db.connect(p)
    conn.execute("UPDATE meta SET value='999' WHERE key='schema'")
    conn.commit()
    conn.close()
    with pytest.raises(migrations.MigrationError):
        db.connect(p)


def test_new_database_goes_through_all_migrations():
    conn = db.connect(library.db_path())
    assert migrations.current_version(conn) == migrations.LATEST
    assert migrations.list_backups(library.db_path()) == []   # vacía: no hace falta copia
