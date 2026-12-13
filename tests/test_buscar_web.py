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
    assert [b.text() for b in p.web_buttons] == ["Bandcamp", "Discogs", "YouTube"]
    assert all(b.isEnabled() for b in p.web_buttons)        # también en filas «Completo»
    p.web_buttons[0].click()
    p.ed_search.setText("Otro - Nombre")
    p.web_buttons[2].click()
    assert opened == ["https://bandcamp.com/search?q=DJ+X+-+Tema",
                      "https://www.youtube.com/results?search_query=Otro+-+Nombre"]
    p.show_track(None)
    assert not any(b.isEnabled() for b in p.web_buttons)
