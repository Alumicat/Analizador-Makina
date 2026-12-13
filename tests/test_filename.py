import pytest

from analizador_makina.filename_parser import parse_filename, same_artist, same_title

CASES = [
    ("01 - Pastis & Buenri - Exta-Sis (Original Mix).mp3", "Pastis & Buenri", "Exta-Sis"),
    ("A1 DJ Skudero - Me Voy [Bit Music].flac", "DJ Skudero", "Me Voy"),
    ("03. Chasis - Marathon [FREE].mp3", "Chasis", "Marathon"),
    ("2 Unlimited - No Limit.mp3", "2 Unlimited", "No Limit"),
    ("Xavi Metralla_-_Bombastic (1999).mp3", "Xavi Metralla", "Bombastic"),
    ("Ramirez - Hablando (Remix) [BLANCO Y NEGRO MX-123].wav", "Ramirez", "Hablando (Remix)"),
    ("DJ Napo - Scorpia (DJ Sakin Remix) (Extended Mix).m4a", "DJ Napo", "Scorpia (DJ Sakin Remix)"),
    ("07 Rave Channel - Oh! Shit (Free Download).mp3", "Rave Channel", "Oh! Shit"),
    ("Artista-Titulo.ogg", "Artista", "Titulo"),
    ("B2. Central Rock – Flash (Radio Edit).mp3", "Central Rock", "Flash"),
    # sin cero ni separador: por regla no se quita (podría ser "2 Unlimited");
    # la búsqueda alternativa sin el número lo cubre (alt_query)
    ("12 Dj Sammy - Sunlight [www.makinamania.com].mp3", "12 Dj Sammy", "Sunlight"),
    ("(05) Bit Pulse - Destination.mp3", "Bit Pulse", "Destination"),
]


@pytest.mark.parametrize("name,artist,title", CASES)
def test_parse(name, artist, title):
    r = parse_filename(name)
    assert r["artist"] == artist
    assert r["title"] == title


def test_only_title():
    r = parse_filename("solo titulo.mp3")
    assert r["artist"] is None and r["title"] == "solo titulo"


def test_year_hint():
    assert parse_filename("Xavi Metralla - Bombastic (1999).mp3")["year_hint"] == 1999


def test_normalized_matching():
    assert same_title("Exta-Sis (Original Mix)", "exta sis")
    assert same_title("Él Tema feat. Otro", "El Tema")
    assert same_artist("Pastis & Buenri", "Buenri")
    assert same_artist("DJ Skudero vs. Ramirez", "ramirez")
    assert not same_title("Tema Uno", "Tema Dos")


def test_alt_query():
    from analizador_makina.filename_parser import alt_query
    assert alt_query("12 Dj Sammy - Sunlight.mp3") == ("Dj Sammy", "Sunlight")
    assert alt_query("01 - DJ Sammy - Rave.mp3") == ("01", "DJ Sammy - Rave")
    assert alt_query("DJ Sammy - Rave.mp3") is None
