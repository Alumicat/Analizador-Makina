"""Decisiones de identificación con respuestas simuladas (sin red)."""
import pytest

from analizador_makina import config, db, library
from analizador_makina.online import http, identify


class FakeResp:
    def __init__(self, payload, status=200):
        self._p = payload
        self.status_code = status
        self.headers = {}
        self.text = str(payload)

    def json(self):
        return self._p


class FakeSession:
    def __init__(self, routes):
        self.routes = routes
        self.calls = []
        self.headers = {}

    def request(self, method, url, params=None, data=None, headers=None, timeout=None):
        self.calls.append((method, url, params, data, headers))
        for key, payload in self.routes.items():
            if key in url:
                if isinstance(payload, tuple):
                    return FakeResp(*payload)
                return FakeResp(payload(params, data) if callable(payload) else payload)
        return FakeResp({}, 404)


def make(routes, discogs_token="", track=None):
    conn = db.connect(library.db_path())
    tid = db.insert_track(conn, {"identity": "i", "path": "/m/a.mp3", "folder": "/m", "filename": "a.mp3",
                                 "duration": 360.0})
    for k, v in (track or {}).items():
        db.set_field(conn, tid, k, v[0], v[1])
    cfg = config.Config(acoustid_key="KEY")
    client = http.Client(conn, session=FakeSession(routes), sleep=lambda s: None, use_limits=False)
    return conn, tid, identify.Identifier(conn, cfg, client=client, discogs_token=discogs_token)


def ac_result(score, years):
    return {"status": "ok", "results": [{"id": "x", "score": score, "recordings": [{
        "id": "rec1", "title": "Tema", "artists": [{"name": "DJ X"}],
        "releases": [{"title": f"Edición {y}", "date": {"year": y}} for y in years]}]}]}


def add_fp(conn, tid):
    db.save_analysis(conn, tid, {"fingerprint": "AQAB", "fp_duration": 360.0, "vocal_features": {}})


def test_acoustid_high_takes_earliest():
    conn, tid, ident = make({"acoustid": ac_result(0.95, [2003, 1997, 1999])})
    add_fp(conn, tid)
    assert ident.identify_track(tid) == "online"
    t = db.get_track(conn, tid)
    assert t["year"] == 1997 and t["year_src"] == "online" and t["year_status"] == "ok"
    assert len(db.get_candidates(conn, tid)) == 3


def test_acoustid_medium_goes_to_review():
    conn, tid, ident = make({"acoustid": ac_result(0.7, [1998]), "musicbrainz": {"recordings": []}},
                            track={"title": ("Tema", "filename")})
    add_fp(conn, tid)
    assert ident.identify_track(tid) == "review"
    t = db.get_track(conn, tid)
    assert t["year"] is None and t["year_status"] == "review"


def test_text_match_with_duration_is_high():
    mb = {"recordings": [{"id": "r", "title": "Exta-Sis", "length": 362000, "score": 100,
                          "artist-credit": [{"name": "Pastis & Buenri"}],
                          "first-release-date": "1996-05-01", "releases": [{"title": "X", "date": "1998"}]}]}
    conn, tid, ident = make({"musicbrainz": mb},
                            track={"artist": ("Pastis & Buenri", "filename"), "title": ("Exta-Sis", "filename")})
    assert ident.identify_track(tid) == "online"
    assert db.get_track(conn, tid)["year"] == 1996


def test_text_match_bad_duration_is_review():
    mb = {"recordings": [{"id": "r", "title": "Exta-Sis", "length": 200000, "score": 100,
                          "artist-credit": [{"name": "Pastis & Buenri"}], "first-release-date": "1996"}]}
    conn, tid, ident = make({"musicbrainz": mb},
                            track={"artist": ("Pastis & Buenri", "filename"), "title": ("Exta-Sis", "filename")})
    assert ident.identify_track(tid) == "review"


def test_discogs_verified_by_tracklist():
    search = {"results": [{"id": 11, "title": "DJ X - Makina EP", "year": "1997", "uri": "/release/11",
                           "format": ["Vinyl"], "label": ["Bit Music"]}]}
    rel = {"artists": [{"name": "DJ X (2)"}], "tracklist": [{"title": "Tema (Original Mix)", "duration": "6:01",
                                                             "type_": "track"}]}
    conn, tid, ident = make({"musicbrainz": {"recordings": []}, "database/search": search, "releases/11": rel},
                            discogs_token="T", track={"artist": ("DJ X", "tag"), "title": ("Tema", "tag")})
    assert ident.identify_track(tid) == "online"
    assert db.get_track(conn, tid)["year"] == 1997


def test_discogs_without_duration_is_review():
    search = {"results": [{"id": 11, "title": "DJ X - Makina EP", "year": "1997", "uri": "/release/11"}]}
    rel = {"artists": [{"name": "DJ X"}], "tracklist": [{"title": "Tema", "duration": "", "type_": "track"}]}
    conn, tid, ident = make({"musicbrainz": {"recordings": []}, "database/search": search, "releases/11": rel},
                            discogs_token="T", track={"artist": ("DJ X", "tag"), "title": ("Tema", "tag")})
    assert ident.identify_track(tid) == "review"


def test_tag_year_kept_with_warning():
    conn, tid, ident = make({"acoustid": ac_result(0.95, [1995])}, track={"year": (2005, "tag")})
    add_fp(conn, tid)
    assert ident.identify_track(tid) == "tag"
    t = db.get_track(conn, tid)
    assert t["year"] == 2005 and t["year_src"] == "tag" and "1995" in t["year_warning"]


def test_manual_never_overwritten():
    conn, tid, ident = make({"acoustid": ac_result(0.99, [1995])}, track={"year": (1999, "manual")})
    add_fp(conn, tid)
    assert ident.identify_track(tid) == "manual"
    assert db.get_track(conn, tid)["year"] == 1999


def test_nothing_found():
    conn, tid, ident = make({"musicbrainz": {"recordings": []}}, track={"title": ("Raro", "filename")})
    assert ident.identify_track(tid) == "unidentified"
    assert db.get_track(conn, tid)["year_status"] == "unidentified"


def test_offline_keeps_queue():
    import requests

    class Down(FakeSession):
        def request(self, *a, **k):
            raise requests.ConnectionError("sin red")

    conn = db.connect(library.db_path())
    tid = db.insert_track(conn, {"identity": "i", "path": "/m/a.mp3", "folder": "/m", "filename": "a.mp3"})
    db.set_field(conn, tid, "title", "Tema", "filename")
    conn.execute("UPDATE tracks SET analyzed=1 WHERE id=?", (tid,))
    db.enqueue(conn, [tid], "identify")
    client = http.Client(conn, session=Down({}), sleep=lambda s: None, use_limits=False)
    ident = identify.Identifier(conn, config.Config(), client=client)
    assert ident.process_pending() == "sin conexión"
    q = conn.execute("SELECT state, next_try FROM queue WHERE track_id=?", (tid,)).fetchone()
    assert q["state"] == "pending" and q["next_try"] > 0


def test_cache_avoids_repeat():
    mb = {"recordings": []}
    conn, tid, ident = make({"musicbrainz": mb}, track={"title": ("Tema", "filename")})
    ident.identify_track(tid)
    n = len(ident.client.session.calls)
    ident.identify_track(tid)
    assert len(ident.client.session.calls) == n


def test_choose_candidate_is_manual():
    conn, tid, ident = make({"acoustid": ac_result(0.7, [1998, 2001]), "musicbrainz": {"recordings": []}})
    add_fp(conn, tid)
    ident.identify_track(tid)
    cand = [c for c in db.get_candidates(conn, tid) if c["year"] == 2001][0]
    identify.choose_candidate(conn, tid, cand["id"])
    t = db.get_track(conn, tid)
    assert t["year"] == 2001 and t["year_src"] == "manual" and t["year_status"] == "ok"


def test_rate_limiter_spacing():
    import time

    rl = http.RateLimiter(20.0)
    t0 = time.monotonic()
    for _ in range(5):
        rl.wait()
    assert time.monotonic() - t0 >= 0.19


def test_discogs_revoked_token_marks_invalid():
    from analizador_makina import discogs_account
    conn, tid, ident = make({"musicbrainz": {"recordings": []}, "database/search": ({}, 401)},
                            discogs_token="T", track={"artist": ("DJ X", "tag"), "title": ("Tema", "tag")})
    assert ident.identify_track(tid) == "unidentified"
    assert ident.use_discogs is False
    assert ident.cfg.discogs_status == discogs_account.STATUS_INVALID


def test_503_is_retry_not_unidentified(caplog):
    import logging
    conn, tid, ident = make({"musicbrainz": ({}, 503)}, track={"artist": ("DJ X", "tag"), "title": ("Tema", "tag")})
    db.enqueue(conn, [tid], "identify")
    conn.execute("UPDATE tracks SET analyzed=1")
    conn.commit()
    with caplog.at_level(logging.WARNING):
        ident.process_pending()
    t = db.get_track(conn, tid)
    assert t["year_status"] == "retry"
    assert "musicbrainz.org" in t["ident_error"] and "503" in t["ident_error"]
    assert any("MusicBrainz (musicbrainz.org): HTTP 503" in r.getMessage() for r in caplog.records)
    q = conn.execute("SELECT state, next_try FROM queue WHERE track_id=?", (tid,)).fetchone()
    assert q["state"] == "pending" and q["next_try"] > 0


def test_retry_after_and_limiter_counts_retries():
    from analizador_makina.online.http import RateLimiter, parse_retry_after
    assert parse_retry_after("7") == 7.0
    assert parse_retry_after("Wed, 21 Oct 2015 07:28:00 GMT") == 0.0
    assert parse_retry_after(None) is None
    lim = RateLimiter(1000.0)
    calls = {"n": 0}

    class S:
        headers = {}

        def request(self, *a, **k):
            calls["n"] += 1
            if calls["n"] < 3:
                r = FakeResp({}, 503)
                r.headers = {"Retry-After": "0"}     # sin esperas reales en la prueba
                return r
            return FakeResp({"ok": 1})
    conn = db.connect(library.db_path())
    c = http.Client(conn, session=S(), sleep=lambda s: None, backoff=0)
    assert c.request_json("GET", "https://musicbrainz.org/ws/2/x", limiter=lim) == {"ok": 1}
    assert lim.count == 3                          # los reintentos también cuentan


def test_long_retry_after_gives_up():
    class R(FakeResp):
        def __init__(self):
            super().__init__({}, 503)
            self.headers = {"Retry-After": "3600"}

    class S:
        headers = {}

        def request(self, *a, **k):
            return R()
    conn = db.connect(library.db_path())
    c = http.Client(conn, session=S(), sleep=lambda s: None, use_limits=False)
    with pytest.raises(http.ServiceError) as e:
        c.request_json("GET", "https://api.acoustid.org/v2/lookup", limiter=None)
    assert e.value.retry_after == 3600 and e.value.host == "api.acoustid.org"


def test_user_agent():
    from analizador_makina import USER_AGENT, __version__
    assert USER_AGENT == f"AnalizadorMakina/{__version__} (https://github.com/Alumicat/Analizador-Makina)"
    assert http.make_session().headers["User-Agent"] == USER_AGENT


def _mb_only_for(artist_wanted):
    def payload(params, data):
        if f'artist:"{artist_wanted}"' in params["query"]:
            return {"recordings": [{"id": "r", "title": "Sunlight", "score": 100, "length": 360000,
                                    "artist-credit": [{"name": artist_wanted}],
                                    "releases": [{"title": "EP", "date": "1998"}]}]}
        return {"recordings": []}
    return payload


def test_fallback_query_without_bare_number():
    conn, tid, ident = make({"musicbrainz": _mb_only_for("Dj Sammy")},
                            track={"artist": ("12 Dj Sammy", "filename"), "title": ("Sunlight", "filename")})
    conn.execute("UPDATE tracks SET filename='12 Dj Sammy - Sunlight.mp3'")
    assert ident.identify_track(tid) == "online"
    t = db.get_track(conn, tid)
    assert t["year"] == 1998 and t["last_search"] == "Dj Sammy - Sunlight"


def test_manual_search_text_wins():
    conn, tid, ident = make({"musicbrainz": _mb_only_for("Otro Artista")},
                            track={"artist": ("DJ X", "tag"), "title": ("Sunlight", "tag")})
    conn.execute("UPDATE tracks SET search_text='Otro Artista - Sunlight'")
    assert ident.identify_track(tid) == "online"
    assert db.get_track(conn, tid)["last_search"] == "Otro Artista - Sunlight"
