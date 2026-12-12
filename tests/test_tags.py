"""tinytag: año, bitrate y duración en los 5 formatos, sin modificar el archivo."""
import hashlib
import os

import pytest

from analizador_makina import tags

from conftest import HAS_FFMPEG, click_track, write_audio

pytestmark = pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg no disponible")


@pytest.mark.parametrize("ext", ["mp3", "flac", "wav", "m4a", "ogg"])
def test_reads_year_bitrate_duration(tmp_path, ext):
    path = str(tmp_path / f"t.{ext}")
    write_audio(path, click_track(175, 12), metadata={"artist": "DJ Prueba", "title": "Tema", "date": "1997-05-12"})
    before = (hashlib.sha256(open(path, "rb").read()).hexdigest(), os.stat(path).st_mtime_ns)
    info = tags.read_file_info(path)
    assert info["year"] == 1997
    assert info["artist"] == "DJ Prueba" and info["title"] == "Tema"
    assert info["duration"] == pytest.approx(12.0, abs=0.2)
    assert info["bitrate"] and info["bitrate"] > 0
    assert info["samplerate"] == 16000
    assert before == (hashlib.sha256(open(path, "rb").read()).hexdigest(), os.stat(path).st_mtime_ns)


def test_original_year_has_priority(tmp_path):
    path = str(tmp_path / "o.flac")
    write_audio(path, click_track(175, 5), metadata={"date": "2004", "ORIGINALDATE": "1995-03-01"})
    assert tags.read_file_info(path)["year"] == 1995


def test_corrupt_file_raises(tmp_path):
    p = tmp_path / "roto.mp3"
    p.write_bytes(b"no es audio" * 50)
    with pytest.raises(Exception):
        tags.read_file_info(str(p))


@pytest.mark.parametrize("value,year", [("1997", 1997), ("1997-05-12", 1997), ("12/05/1999", 1999),
                                        ("", None), ("abc", None), ("3000", None)])
def test_parse_year(value, year):
    assert tags.parse_year(value) == year
