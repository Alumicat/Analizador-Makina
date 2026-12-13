"""Enlace manual de Discogs pegado por el usuario en el panel de detalle.

Acepta URLs de /release/ y /master/ (con o sin texto después del número, con o
sin idioma: /es/release/123-Artista-Titulo). Propone la pista que mejor
coincide con el título y deja elegir. Lo aplicado tiene origen
'discogs_manual' (manual: nada automático lo cambia).
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

from . import db, genres
from .filename_parser import normalize_title
from .online import discogs
from .online.http import Client, OfflineError, ServiceError

_URL = re.compile(r"discogs\.com/(?:[a-z]{2}(?:-[a-z]{2})?/)?(?:[^/?#]+/)?(release|master)s?/(\d+)", re.I)
_SHORT = re.compile(r"^\s*\[?([rm])(\d+)\]?\s*$", re.I)       # "[r123]" o "m456" (formato de Discogs)


class LinkError(Exception):
    pass


def parse_url(text: str) -> tuple[str, int]:
    t = (text or "").strip()
    m = _URL.search(t)
    if m:
        return m.group(1).lower(), int(m.group(2))
    m = _SHORT.match(t)
    if m:
        return ("release" if m.group(1).lower() == "r" else "master"), int(m.group(2))
    raise LinkError("No parece un enlace de Discogs. Copia la dirección de una página de "
                    "discogs.com/release/... o discogs.com/master/...")


def clean_artist(name: str) -> str:
    """'DJ X (2)' -> 'DJ X'; 'Pont Aeri*' -> 'Pont Aeri' (convenciones de Discogs)."""
    name = re.sub(r"\s*\(\d+\)$", "", (name or "").strip())
    return name.rstrip("*").strip()


def join_artists(arts: list[dict]) -> str:
    out = ""
    for a in arts or []:
        out += clean_artist(a.get("anv") or a.get("name") or "")
        j = (a.get("join") or "").strip()
        out += f" {j} " if j and j != "," else (", " if j == "," else "")
    return re.sub(r"\s+", " ", out).strip(" ,")


@dataclass
class TrackOption:
    position: str
    title: str
    artist: str
    duration: str
    score: float


@dataclass
class LinkInfo:
    kind: str
    id: int
    url: str
    year: int | None
    master_year: int | None
    artist: str
    label: str | None
    styles: list[str] = field(default_factory=list)
    tracks: list[TrackOption] = field(default_factory=list)


def _score(track_title: str, wanted: str | None) -> float:
    a, b = normalize_title(track_title), normalize_title(wanted)
    if not a or not b:
        return 0.0
    return 1.0 if a == b else difflib.SequenceMatcher(None, a, b).ratio()


def fetch(client: Client, token: str | None, url_text: str, wanted_title: str | None) -> LinkInfo:
    kind, num = parse_url(url_text)
    try:
        if kind == "master":
            m = discogs.master(client, token, num)
            rel = None
            if m.get("main_release"):
                try:
                    rel = discogs.release(client, token, int(m["main_release"]))
                except ServiceError:
                    rel = None
            data, year, master_year = m, _int(m.get("year")), _int(m.get("year"))
            labels = (rel or {}).get("labels") or []
        else:
            rel = discogs.release(client, token, num)
            data, year = rel, _int(rel.get("year"))
            master_year = None
            if rel.get("master_id"):
                try:
                    master_year = _int(discogs.master(client, token, int(rel["master_id"])).get("year"))
                except ServiceError:
                    master_year = None
            labels = rel.get("labels") or []
    except ServiceError as e:
        if e.status in (401, 403, 429) and not token:
            raise LinkError("Discogs no ha respondido sin token. Conecta tu cuenta en Herramientas → "
                            "Conectar Discogs y vuelve a intentarlo.") from e
        if e.status == 404:
            raise LinkError("Discogs no encuentra esa ficha (¿el número es correcto?).") from e
        raise LinkError(f"Discogs no respondió: {e}") from e
    except OfflineError as e:
        raise LinkError("Sin conexión con Discogs.") from e
    album_artist = join_artists(data.get("artists"))
    tracks = []
    for t in data.get("tracklist") or []:
        if t.get("type_", "track") != "track" or not t.get("title"):
            continue
        tracks.append(TrackOption(t.get("position") or "", t["title"],
                                  join_artists(t.get("artists")) or album_artist,
                                  t.get("duration") or "", _score(t["title"], wanted_title)))
    tracks.sort(key=lambda o: -o.score)
    styles = list(data.get("styles") or []) + list(data.get("genres") or [])
    label = clean_artist(labels[0].get("name")) if labels else None
    return LinkInfo(kind, num, f"https://www.discogs.com/{kind}/{num}", year, master_year, album_artist,
                    label, styles, tracks)


def _int(v):
    try:
        v = int(v)
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


def apply(conn, cfg, track_id: int, info: LinkInfo, track: TrackOption | None, use_master_year: bool) -> dict:
    """Aplica año, artista, título y sello con origen 'manual (Discogs)' y sugiere el género."""
    if db.is_locked(conn, track_id):
        raise LinkError("El tema está marcado como completo: desmárcalo en la columna «Completo» para "
                        "aplicar un enlace de Discogs.")
    year = info.master_year if (use_master_year and info.master_year) else (info.year or info.master_year)
    applied = {}
    if year:
        db.set_field(conn, track_id, "year", year, "discogs_manual", commit=False)
        applied["year"] = year
    artist = (track.artist if track else None) or info.artist
    if artist:
        db.set_field(conn, track_id, "artist", artist, "discogs_manual", commit=False)
        applied["artist"] = artist
    if track:
        db.set_field(conn, track_id, "title", track.title, "discogs_manual", commit=False)
        applied["title"] = track.title
    if info.label:
        db.set_field(conn, track_id, "label", info.label, "discogs_manual", commit=False)
        applied["label"] = info.label
    if info.styles:
        applied["genre"] = genres.apply_suggestion(conn, cfg, track_id, info.styles, "discogs")
    conn.execute("UPDATE tracks SET year_warning=NULL, ident_error=NULL WHERE id=?", (track_id,))
    conn.execute("""INSERT INTO year_candidates(track_id, year, source, artist, title, release, score, ext_id, url)
                    VALUES(?,?,?,?,?,?,?,?,?)""",
                 (track_id, year or 0, "discogs", artist, track.title if track else None,
                  "Enlace manual", 1.0, f"{info.kind}:{info.id}", info.url))
    conn.commit()
    return applied
