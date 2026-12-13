"""Exportar selección: copias con etiquetas; los originales quedan idénticos."""
import os
import pathlib
import shutil

import pytest

from analizador_makina import db, export, library, tags
from test_readonly import snapshot

pytestmark = pytest.mark.usefixtures("music_folder")


def _setup(conn, folder):
    ids = {}
    for p in sorted(pathlib.Path(folder).rglob("*")):
        if p.suffix.lower() not in (".mp3", ".flac", ".wav", ".m4a", ".ogg") or "Corrupto" in p.name:
            continue
        tid = db.insert_track(conn, {"identity": p.name, "path": str(p), "folder": str(p.parent),
                                     "filename": p.name, "ext": p.suffix[1:].lower()})
        db.set_field(conn, tid, "year", 1997, "manual")
        db.set_field(conn, tid, "genre", "Makina", "manual")
        db.set_field(conn, tid, "bpm", 175.4, "analysis")
        db.set_field(conn, tid, "musical_key", "8A", "analysis")
        db.set_field(conn, tid, "vtype", "vocal", "analysis")
        db.set_comment(conn, tid, "Temazo de Pont Aeri")
        ids[p.suffix.lower()] = tid
    return ids


def test_export_tags_copies_and_never_touches_originals(music_folder, tmp_path):
    src = tmp_path / "originales"
    shutil.copytree(music_folder, src)
    before = snapshot(src)
    conn = db.connect(library.db_path())
    ids = _setup(conn, src)
    dest = tmp_path / "destino"
    res = export.export_tracks(conn, list(ids.values()), str(dest), with_tags=True)
    assert res.copied == 5 and res.tagged == 4 and res.untagged_wav == 1 and not res.errors
    assert snapshot(src) == before          # hash, mtime y tamaño idénticos

    import mutagen
    from mutagen.id3 import ID3
    from mutagen.mp4 import MP4

    id3 = ID3(str(dest / "01 - DJ Prueba - Tema Uno (Original Mix).mp3"))
    assert str(id3["TDRC"]) == "1997" and str(id3["TCON"]) == "Makina" and str(id3["TBPM"]) == "175"
    assert str(id3["TKEY"]) == "8A" and str(id3["TXXX:TIPO"]) == "Vocal"
    assert id3.getall("COMM")[0].text[0] == "Temazo de Pont Aeri"
    assert str(id3["TPE1"]) == "DJ Prueba"        # las etiquetas que ya tenía se conservan
    fl = mutagen.File(str(dest / "Artista Dos - Tema Dos [FREE].flac"))
    assert fl["GENRE"] == ["Makina"] and fl["INITIALKEY"] == ["8A"] and fl["TIPO"] == ["Vocal"]
    assert fl["DATE"] == ["1997"] and fl["BPM"] == ["175"] and fl["COMMENT"] == ["Temazo de Pont Aeri"]
    og = mutagen.File(str(dest / "Quinto - Tema Cinco.ogg"))
    assert og["TIPO"] == ["Vocal"] and og["DATE"] == ["1997"]
    m4 = MP4(str(dest / "Cuarto - Tema Cuatro.m4a"))
    assert m4["\xa9day"] == ["1997"] and m4["\xa9gen"] == ["Makina"] and m4["tmpo"] == [175]
    assert bytes(m4["----:com.apple.iTunes:initialkey"][0]) == b"8A"
    assert bytes(m4["----:com.apple.iTunes:TIPO"][0]) == "Vocal".encode()
    assert m4["\xa9cmt"] == ["Temazo de Pont Aeri"]
    # el lector de la app (tinytag, solo lectura) ve el año y el género escritos
    for name in ("01 - DJ Prueba - Tema Uno (Original Mix).mp3", "Cuarto - Tema Cuatro.m4a",
                 "Artista Dos - Tema Dos [FREE].flac"):
        info = tags.read_file_info(str(dest / name))
        assert info["year"] == 1997 and info["genre"] == "Makina"
    # la wav se copia tal cual
    wav = next(p for p in src.rglob("*.wav"))
    assert (dest / wav.name).read_bytes() == wav.read_bytes()


def test_export_never_overwrites_and_can_skip_tags(music_folder, tmp_path):
    src = tmp_path / "o"
    shutil.copytree(music_folder, src)
    conn = db.connect(library.db_path())
    ids = _setup(conn, src)
    dest = tmp_path / "d"
    dest.mkdir()
    mp3 = next(p for p in src.rglob("*.mp3") if "Corrupto" not in p.name)
    (dest / mp3.name).write_bytes(b"ya estaba")
    res = export.export_tracks(conn, [ids[".mp3"]], str(dest), with_tags=False)
    assert res.copied == 1 and res.tagged == 0
    assert (dest / mp3.name).read_bytes() == b"ya estaba"
    copy = dest / (mp3.stem + " (2)" + mp3.suffix)
    assert copy.read_bytes() == mp3.read_bytes()      # sin etiquetas: idéntica al original
    res = export.export_tracks(conn, [ids[".mp3"]], str(dest), with_tags=False)
    assert (dest / (mp3.stem + " (3)" + mp3.suffix)).exists()
    # destino = carpeta del original: se rechaza
    res = export.export_tracks(conn, [ids[".mp3"]], str(mp3.parent), with_tags=True)
    assert res.copied == 0 and res.errors


def test_export_cancel_leaves_no_partial_file(music_folder, tmp_path):
    src = tmp_path / "o"
    shutil.copytree(music_folder, src)
    conn = db.connect(library.db_path())
    ids = _setup(conn, src)
    dest = tmp_path / "d"
    calls = []
    res = export.export_tracks(conn, list(ids.values()), str(dest), True,
                               cancel=lambda: calls.append(1) or len(calls) > 3)
    assert res.cancelled
    for f in dest.iterdir():
        assert f.stat().st_size > 0 and f.name in {p.name for p in src.rglob("*")}


def test_mutagen_only_in_export_module():
    root = pathlib.Path(export.__file__).parent
    users = [p.relative_to(root).as_posix() for p in root.rglob("*.py")
             if "mutagen" in p.read_text(encoding="utf-8") and p.name != "export.py"]
    assert users == []
