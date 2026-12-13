"""Números de pista al inicio del nombre: fuera de la búsqueda, sin comerse nombres reales."""
import pytest

from analizador_makina.filename_parser import parse_filename, split_search_text, strip_track_number

CASES = [
    ("01 - DJ Sammy - Rave.mp3", "DJ Sammy", "Rave", True),
    ("01. Pastis & Buenri - Flying Free.mp3", "Pastis & Buenri", "Flying Free", True),
    ("1-05 Xavi Metralla - Tema.flac", "Xavi Metralla", "Tema", True),
    ("A1 Chumi DJ - Mi Tema.mp3", "Chumi DJ", "Mi Tema", True),
    ("(01) Ramirez - Hablando.mp3", "Ramirez", "Hablando", True),
    ("01_DJ Ruboy - Bum.mp3", "DJ Ruboy", "Bum", True),
    ("CD1-12 Skudero - Makina.mp3", "Skudero", "Makina", True),
    ("Track 03 - Nando DJ - Loco.mp3", "Nando DJ", "Loco", True),
    ("B2. Pont Aeri - Uplifting.mp3", "Pont Aeri", "Uplifting", True),
    ("3) DJ X - Tema Y.mp3", "DJ X", "Tema Y", True),
    ("10 - Artista - Título.mp3", "Artista", "Título", True),
    ("01 Artista - Titulo.mp3", "Artista", "Titulo", True),
    ("1_Artista - Tema.mp3", "Artista", "Tema", True),
    ("007. DJ Napo - Sube.ogg", "DJ Napo", "Sube", True),
    # números que son parte del nombre: no se tocan
    ("2 Unlimited - No Limit.mp3", "2 Unlimited", "No Limit", False),
    ("4 Strings - Take Me Away.mp3", "4 Strings", "Take Me Away", False),
    ("808 State - Pacific.mp3", "808 State", "Pacific", False),
    ("100% Makina - Tema.mp3", "100% Makina", "Tema", False),
    ("A1 - Caught In The Middle.mp3", "A1", "Caught In The Middle", False),
    ("99 Luftballons.mp3", None, "99 Luftballons", False),
]


@pytest.mark.parametrize("name,artist,title,removed", CASES)
def test_track_numbers(name, artist, title, removed):
    r = parse_filename(name)
    assert (r["artist"], r["title"], r["number_removed"]) == (artist, title, removed)


def test_original_text_kept_for_fallback():
    r = parse_filename("01 - DJ Sammy - Rave.mp3", strip_number=False)
    assert r["artist"] == "01" and r["number_removed"] is False


def test_split_search_text():
    assert split_search_text("DJ X - Tema - Remix") == ("DJ X", "Tema - Remix")
    assert split_search_text("Solo título") == (None, "Solo título")
    assert strip_track_number("Tema") == ("Tema", False)
