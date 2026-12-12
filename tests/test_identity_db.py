import os
import shutil

import pytest

from analizador_makina import db, identity, library, scanner


def _replace_id3v2(path, title: str):
    """Sustituye la cabecera ID3v2 por otra de distinto tamaño (como haría otro programa al
    reetiquetar). Solo en esta prueba y sobre una copia."""
    data = path.read_bytes()
    start = 0
    if data[:3] == b"ID3":
        size = (data[6] << 21) | (data[7] << 14) | (data[8] << 7) | data[9]
        start = 10 + size
    text = b"\x03" + title.encode("utf-8")
    frame = b"TIT2" + len(text).to_bytes(4, "big") + b"\x00\x00" + text
    body = frame + b"\x00" * 300  # relleno
    n = len(body)
    syncsafe = bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])
    path.write_bytes(b"ID3\x04\x00\x00" + syncsafe + body + data[start:])


def test_identity_ignores_tags_and_path(music_folder, tmp_path):
    src = music_folder / "01 - DJ Prueba - Tema Uno (Original Mix).mp3"
    a = tmp_path / "a.mp3"
    b = tmp_path / "otra" / "renombrado.mp3"
    b.parent.mkdir()
    shutil.copy(src, a)
    shutil.copy(src, b)
    _replace_id3v2(b, "Un título mucho más largo que cambia el tamaño de la cabecera ID3")
    assert os.path.getsize(a) != os.path.getsize(b)
    assert identity.compute_identity(str(a)) == identity.compute_identity(str(b))
    from analizador_makina import tags

    assert tags.read_file_info(str(b))["title"].startswith("Un título mucho")


@pytest.mark.parametrize("name", ["*.flac", "*.wav", "*.m4a", "*.ogg"])
def test_identity_other_formats(music_folder, name):
    path = next(p for p in music_folder.rglob(name))
    ident, size = identity.compute_identity(str(path))
    assert len(ident) == 32 and 0 < size < os.path.getsize(path)


def test_manual_wins():
    conn = db.connect(library.db_path())
    tid = db.insert_track(conn, {"identity": "x", "path": "/a.mp3", "folder": "/", "filename": "a.mp3"})
    assert db.set_field(conn, tid, "year", 1998, "tag")
    assert db.set_field(conn, tid, "year", 1997, "manual")
    assert not db.set_field(conn, tid, "year", 1996, "online")
    assert not db.set_field(conn, tid, "year", 1995, "tag")
    row = db.get_track(conn, tid)
    assert row["year"] == 1997 and row["year_src"] == "manual"
    # verificado = también protegido
    db.set_field(conn, tid, "bpm", 175.0, "analysis")
    db.set_verified(conn, tid, "bpm")
    assert not db.set_field(conn, tid, "bpm", 87.5, "analysis")
    assert db.get_track(conn, tid)["bpm"] == 175.0


def test_moved_folder_keeps_user_data(music_folder, tmp_path):
    conn = db.connect(library.db_path())
    old = tmp_path / "vieja"
    shutil.copytree(music_folder, old)
    scanner.scan_folder(conn, str(old))
    row = conn.execute("SELECT id FROM tracks WHERE filename LIKE 'Tercero%'").fetchone()
    db.set_listened(conn, [row["id"]], True)
    db.set_comment(conn, row["id"], "Temazo para cerrar")
    db.set_field(conn, row["id"], "year", 1996, "manual")
    # el usuario mueve la carpeta
    new = tmp_path / "nueva"
    shutil.move(str(old), str(new))
    stats = scanner.scan_folder(conn, str(old))
    assert stats["not_found"] == 6
    assert db.get_track(conn, row["id"])["status"] == "not_found"
    stats = scanner.scan_folder(conn, str(new))
    assert stats["moved"] == 6  # también el corrupto (misma identidad de contenido)
    t = db.get_track(conn, row["id"])
    assert t["status"] == "ok" and t["listened"] == 1 and t["comment"] == "Temazo para cerrar"
    assert t["year"] == 1996 and str(new) in t["path"]


def test_remove_folder_keeps_data(music_folder):
    conn = db.connect(library.db_path())
    db.add_folder(conn, str(music_folder))
    scanner.scan_folder(conn, str(music_folder))
    n = conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0]
    db.remove_folder(conn, str(music_folder))
    assert db.list_folders(conn) == []
    assert conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0] == n
