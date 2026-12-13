"""Género sugerido y enlace manual de Discogs."""
import pytest

from analizador_makina import config, db, discogs_link, genres, library


def _track(conn, title="Flying Free", artist="Pastis"):
    tid = db.insert_track(conn, {"identity": "g", "path": "/m/a.mp3", "folder": "/m", "filename": "a.mp3"})
    db.set_field(conn, tid, "title", title, "tag")
    db.set_field(conn, tid, "artist", artist, "tag")
    return tid


def test_genre_suggestion_mapping_and_unmapped():
    conn = db.connect(library.db_path())
    cfg = config.load()
    assert genres.suggest(conn, cfg, ["Bumping", "Hard Trance"], "discogs") == "Hardtrance"
    assert genres.suggest(conn, cfg, ["Bumping"], "discogs") == "Bumping"      # tal cual
    assert [u["style"] for u in genres.unmapped(conn, cfg)] == ["Bumping"]
    tid = _track(conn)
    genres.apply_suggestion(conn, cfg, tid, ["Bumping"], "discogs")
    conn.commit()
    assert db.get_track(conn, tid)["genre_src"] == "suggested"
    assert genres.assign(conn, cfg, "Bumping", "Makina") == 1
    assert db.get_track(conn, tid)["genre"] == "Makina"
    assert genres.unmapped(conn, cfg) == []
    assert genres.suggest(conn, cfg, ["bumping"], "discogs") == "Makina"
    # lo manual manda
    db.set_field(conn, tid, "genre", "Otros", "manual")
    genres.apply_suggestion(conn, cfg, tid, ["Hardcore"], "online")
    assert db.get_track(conn, tid)["genre"] == "Otros"


@pytest.mark.parametrize("url,expected", [
    ("https://www.discogs.com/release/123456-Pastis-Buenri-Flying-Free", ("release", 123456)),
    ("https://www.discogs.com/es/release/123456", ("release", 123456)),
    ("https://www.discogs.com/master/98765-Pastis-Buenri-Flying-Free", ("master", 98765)),
    ("discogs.com/Pastis-Buenri-Flying-Free/release/555", ("release", 555)),
    ("https://www.discogs.com/es/master/98765?ev=rr", ("master", 98765)),
    ("[r123]", ("release", 123)),
])
def test_parse_url(url, expected):
    assert discogs_link.parse_url(url) == expected


def test_parse_url_invalid():
    with pytest.raises(discogs_link.LinkError):
        discogs_link.parse_url("https://www.discogs.com/artist/1234-Pastis")


class C:
    """Cliente simulado de Discogs."""
    def __init__(self, routes):
        self.routes = routes
        self.headers = []

    def request_json(self, method, url, **k):
        self.headers.append(k.get("headers"))
        for key, val in self.routes.items():
            if url.endswith(key):
                if isinstance(val, Exception):
                    raise val
                return val
        raise AssertionError(url)


RELEASE = {"year": 1999, "master_id": 7, "artists": [{"name": "Pastis & Buenri (2)", "join": ""}],
           "labels": [{"name": "Bit Music (3)"}], "styles": ["Makina"], "genres": ["Electronic"],
           "tracklist": [{"position": "A1", "title": "Flying Free (Original Mix)", "duration": "6:30"},
                         {"position": "A2", "title": "Otro Tema", "duration": "5:00"},
                         {"position": "", "title": "Side B", "type_": "heading"}]}


def test_link_release_apply_without_token():
    conn = db.connect(library.db_path())
    cfg = config.load()
    tid = _track(conn, title="Flying Free")
    c = C({"/releases/123": RELEASE, "/masters/7": {"year": 1997}})
    info = discogs_link.fetch(c, None, "https://www.discogs.com/release/123-x", "Flying Free")
    assert all(h == {} for h in c.headers)                       # sin token: sin cabecera
    assert info.tracks[0].title == "Flying Free (Original Mix)" and len(info.tracks) == 2
    assert info.year == 1999 and info.master_year == 1997 and info.label == "Bit Music"
    applied = discogs_link.apply(conn, cfg, tid, info, info.tracks[0], use_master_year=True)
    t = db.get_track(conn, tid)
    assert (t["year"], t["year_src"], t["year_status"]) == (1997, "discogs_manual", "ok")
    assert t["artist"] == "Pastis & Buenri" and t["label"] == "Bit Music"
    assert t["genre"] == "Makina" and t["genre_src"] == "suggested" and applied["genre"] == "Makina"
    # nada automático lo cambia
    assert db.set_field(conn, tid, "year", 2005, "online") is False


def test_link_without_token_rejected_message():
    from analizador_makina.online.http import ServiceError
    c = C({"/releases/9": ServiceError("x", 401)})
    with pytest.raises(discogs_link.LinkError, match="Conectar Discogs"):
        discogs_link.fetch(c, None, "discogs.com/release/9", "x")
