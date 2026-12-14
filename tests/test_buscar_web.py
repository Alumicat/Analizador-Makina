"""Botones del panel de detalle que abren la búsqueda en el navegador (la app no consulta esas webs)."""
import pytest

pytest.importorskip("PySide6.QtWidgets")

from analizador_makina import config, db, library  # noqa: E402


def test_web_search_urls():
    from analizador_makina.gui.detail_panel import web_search_url
    assert web_search_url("bandcamp", "DJ X - Tema & Co") == "https://bandcamp.com/search?q=DJ+X+-+Tema+%26+Co"
    assert web_search_url("discogs", "DJ X - Tema") == "https://www.discogs.com/search/?q=DJ+X+-+Tema&type=all"
    assert web_search_url("youtube", "DJ X - Tema") == "https://www.youtube.com/results?search_query=DJ+X+-+Tema"


def test_buttons_open_browser_with_search_text(qapp, monkeypatch):
    from analizador_makina.gui import detail_panel
    opened = []
    monkeypatch.setattr(detail_panel.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    conn = db.connect(library.db_path())
    tid = db.insert_track(conn, {"identity": "i", "path": "/m/a.mp3", "folder": "/m", "filename": "a.mp3"})
    db.set_field(conn, tid, "artist", "DJ X", "tag")
    db.set_field(conn, tid, "title", "Tema", "tag")
    conn.execute("UPDATE tracks SET locked=1 WHERE id=?", (tid,))
    conn.commit()
    p = detail_panel.DetailPanel(conn, config.Config())
    p.show_track(tid)
    assert [b.text() for b in p.web_buttons] == ["Bandcamp", "Discogs", "YouTube", "Web"]
    assert all(b.isEnabled() for b in p.web_buttons)        # también en filas «Completo»
    p.web_buttons[0].click()
    p.ed_search.setText("Otro - Nombre")
    p.web_buttons[2].click()
    assert opened == ["https://bandcamp.com/search?q=DJ+X+-+Tema",
                      "https://www.youtube.com/results?search_query=Otro+-+Nombre"]
    p.show_track(None)
    assert not any(b.isEnabled() for b in p.web_buttons)


# --- Discogs: segunda búsqueda con texto libre si la estricta no da nada ----------------

def test_discogs_free_text_fallback_finds_and_verifies():
    from test_identify import make
    hit = {"results": [{"id": 11, "title": "DJ X (2) - Makina EP", "year": "1997", "uri": "/release/11"}]}
    seen = []

    def search(params, data):
        seen.append(dict(params))
        return hit if "q" in params else {"results": []}

    rel = {"artists": [{"name": "DJ X (2)"}],
           "tracklist": [{"title": "Tema (Original Mix)", "duration": "6:01", "type_": "track"}]}
    conn, tid, ident = make({"musicbrainz": {"recordings": []}, "database/search": search, "releases/11": rel},
                            discogs_token="T", track={"artist": ("DJ X", "tag"), "title": ("Tema", "tag")})
    assert ident.identify_track(tid) == "online"
    assert db.get_track(conn, tid)["year"] == 1997
    assert "track" in seen[0] and seen[1]["q"] == "DJ X Tema"


def test_discogs_free_text_still_checks_tracklist():
    from test_identify import make
    hit = {"results": [{"id": 12, "title": "Otro - Disco", "year": "1995", "uri": "/release/12"}]}
    rel = {"artists": [{"name": "Otro"}], "tracklist": [{"title": "Nada Que Ver", "duration": "6:00",
                                                         "type_": "track"}]}
    conn, tid, ident = make({"musicbrainz": {"recordings": []},
                             "database/search": lambda p, d: hit if "q" in p else {"results": []},
                             "releases/12": rel},
                            discogs_token="T", track={"artist": ("DJ X", "tag"), "title": ("Tema", "tag")})
    assert ident.identify_track(tid) != "online"
    assert db.get_track(conn, tid)["year"] is None


# --- Botón «Web» con el buscador elegido en Ajustes ---------------------------------------

def test_web_button_uses_configured_engine(qapp, monkeypatch):
    from analizador_makina.gui import detail_panel
    opened = []
    monkeypatch.setattr(detail_panel.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    conn = db.connect(library.db_path())
    tid = db.insert_track(conn, {"identity": "i", "path": "/m/a.mp3", "folder": "/m", "filename": "a.mp3"})
    db.set_field(conn, tid, "artist", "DJ X", "tag")
    db.set_field(conn, tid, "title", "Tema", "tag")
    cfg = config.Config()
    assert cfg.web_search_engine == "google"
    p = detail_panel.DetailPanel(conn, cfg)
    p.show_track(tid)
    assert [b.text() for b in p.web_buttons][-1] == "Web"
    p.web_buttons[-1].click()
    cfg.web_search_engine = "duckduckgo"
    p.web_buttons[-1].click()
    assert opened == ["https://www.google.com/search?q=DJ+X+-+Tema",
                      "https://duckduckgo.com/?q=DJ+X+-+Tema"]


def test_settings_saves_search_engine(qapp):
    from analizador_makina.gui.dialogs import SettingsDialog
    cfg = config.Config()
    d = SettingsDialog(cfg)
    d.engine.setCurrentIndex(d.engine.findData("brave"))
    d.save()
    assert config.load().web_search_engine == "brave"
