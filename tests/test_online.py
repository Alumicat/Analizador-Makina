"""Consultas reales (se ejecutan en GitHub Actions con el secreto ACOUSTID_API_KEY).

    RUN_ONLINE=1 ACOUSTID_API_KEY=... python -m pytest -m online tests/test_online.py
"""
import os

import pytest

from analizador_makina import db, library
from analizador_makina.online import acoustid, musicbrainz
from analizador_makina.online.http import Client

pytestmark = [pytest.mark.online,
              pytest.mark.skipif(os.environ.get("RUN_ONLINE") != "1", reason="solo con RUN_ONLINE=1")]


@pytest.fixture
def client():
    return Client(db.connect(library.db_path()))


def test_acoustid_key_valid(client):
    key = os.environ.get("ACOUSTID_API_KEY")
    if not key:
        pytest.skip("Falta el secreto ACOUSTID_API_KEY")
    clean = key.strip()
    if clean != key:
        print("Aviso: el secreto ACOUSTID_API_KEY tiene espacios o saltos de línea al principio o al final "
              "(la app los quita).")
    assert clean and clean.isascii() and " " not in clean, "El secreto tiene espacios en medio o caracteres raros"
    assert acoustid.check_key(client, clean), "AcoustID rechaza la clave: revisa el valor del secreto"


def test_acoustid_bad_key_rejected(client):
    assert not acoustid.check_key(client, "clave-falsa-123")


def test_musicbrainz_text_search(client):
    recs = musicbrainz.search_recordings(client, "Daft Punk", "One More Time")
    cands = musicbrainz.candidates_from_recordings(recs)
    assert cands, "MusicBrainz no devolvió candidatas"
    assert min(c["year"] for c in cands) <= 2001


def test_musicbrainz_user_agent_and_cache(client):
    musicbrainz.search_recordings(client, "Daft Punk", "Da Funk")
    assert "AnalizadorMakina" in client.session.headers["User-Agent"]
    n = client.conn.execute("SELECT COUNT(*) FROM online_cache").fetchone()[0]
    musicbrainz.search_recordings(client, "Daft Punk", "Da Funk")
    assert client.conn.execute("SELECT COUNT(*) FROM online_cache").fetchone()[0] == n
