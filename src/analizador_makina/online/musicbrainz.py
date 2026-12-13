"""MusicBrainz: búsqueda de grabaciones por texto (1 petición por segundo)."""
from __future__ import annotations

import re

from .http import MUSICBRAINZ_LIMIT, Client, cache_key

URL = "https://musicbrainz.org/ws/2/recording"


def _lucene_escape(s: str) -> str:
    return re.sub(r'([+\-&|!(){}\[\]^"~*?:\\/])', r"\\\1", s)


def search_recordings(client: Client, artist: str | None, title: str, limit: int = 10) -> list[dict]:
    q = f'recording:"{_lucene_escape(title)}"'
    if artist:
        q += f' AND artist:"{_lucene_escape(artist)}"'
    res = client.request_json("GET", URL, limiter=MUSICBRAINZ_LIMIT,
                              params={"query": q, "fmt": "json", "limit": str(limit)},
                              cache="mb:search:" + cache_key(artist, title, limit))
    return res.get("recordings") or []


def _year(s) -> int | None:
    if s and len(str(s)) >= 4 and str(s)[:4].isdigit():
        return int(str(s)[:4])
    return None


def candidates_from_recordings(recs: list[dict]) -> list[dict]:
    out = []
    for rec in recs:
        artist = "".join((ac.get("name", "") + ac.get("joinphrase", "")) for ac in rec.get("artist-credit") or [])
        length = rec.get("length")
        years = []
        for rel in rec.get("releases") or []:
            y = _year(rel.get("date"))
            if y:
                years.append((y, rel.get("title")))
        first = _year(rec.get("first-release-date"))
        if first:
            years.append((first, "Primera edición"))
        if not years:
            continue
        y, rel_title = min(years)
        out.append({
            "year": y, "source": "musicbrainz", "artist": artist, "title": rec.get("title"),
            "release": rel_title, "score": (rec.get("score") or 0) / 100.0, "ext_id": rec.get("id"),
            "url": f"https://musicbrainz.org/recording/{rec.get('id')}",
            "duration": (length / 1000.0) if length else None,
            "styles": [t.get("name") for t in sorted(rec.get("tags") or [], key=lambda t: -(t.get("count") or 0))
                       if t.get("name")],
        })
    return out
