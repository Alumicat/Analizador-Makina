"""Temas con año "Revisar": elegir la mejor candidata y aceptarla (uno o varios).

Mejor candidata = la de más confianza; si varias están casi empatadas (±0,05),
la edición más antigua. Confianza de cada fuente (0-1):
- AcoustID: su puntuación (la huella acústica coincide con esa grabación).
- MusicBrainz: puntuación de la búsqueda × 0,9 (ya filtrada por artista y título).
- Discogs: 0,6 si la pista se comprobó en el tracklist de la edición, 0,45 si no.
- Nombre del archivo: 0,3 (es lo que alguien escribió, sin comprobar).
+0,1 si otra fuente distinta da el mismo año (coinciden dos fuentes).

Aceptar una candidata la convierte en año MANUAL: ningún análisis ni consulta
posterior la sobrescribe, como cualquier corrección del usuario.
"""
from __future__ import annotations

from . import db

TIE = 0.05
SOURCE_LABEL = {"acoustid": "AcoustID", "musicbrainz": "MusicBrainz", "discogs": "Discogs",
                "filename": "nombre del archivo"}


def confidence(c, others=()) -> float:
    src = c["source"]
    score = c["score"]
    if src == "acoustid":
        base = float(score or 0.0)
    elif src == "musicbrainz":
        base = 0.9 * float(score if score is not None else 0.8)
    elif src == "discogs":
        base = 0.6 if (score is not None and score >= 1.0) else 0.45
    else:
        base = 0.3
    if any(o["year"] == c["year"] and o["source"] != src for o in others):
        base += 0.1
    return min(base, 1.0)


def rank(cands) -> list[tuple[float, object]]:
    """Candidatas ordenadas de mejor a peor: [(confianza, fila)]."""
    cands = list(cands)
    scored = [(confidence(c, cands), c) for c in cands]
    if not scored:
        return []
    top = max(s for s, _ in scored)
    near = sorted([x for x in scored if x[0] >= top - TIE], key=lambda x: (x[1]["year"], -x[0]))
    rest = sorted([x for x in scored if x[0] < top - TIE], key=lambda x: (-x[0], x[1]["year"]))
    return near + rest


def best_candidate(conn, track_id: int):
    """(confianza, fila de year_candidates) o None."""
    r = rank(db.get_candidates(conn, track_id))
    return r[0] if r else None


def describe(conf_cand) -> str:
    if not conf_cand:
        return ""
    conf, c = conf_cand
    parts = [str(c["year"]), SOURCE_LABEL.get(c["source"], c["source"])]
    if c["release"]:
        parts.append(c["release"])
    return " · ".join(parts) + f" ({conf * 100:.0f} %)"


def review_ids(conn) -> list[int]:
    return [r["id"] for r in conn.execute(
        "SELECT id FROM tracks WHERE year_status='review' AND status!='not_found' AND locked=0 AND COALESCE(year_src,'') NOT IN ('manual','discogs_manual') "
        "ORDER BY artist COLLATE NOCASE, title COLLATE NOCASE")]


def accept_best(conn, track_ids: list[int]) -> tuple[int, int]:
    """Acepta la mejor candidata de cada tema. Devuelve (aceptados, omitidos).
    Se omiten los temas con año manual o sin candidatas."""
    done = skipped = 0
    for tid in track_ids:
        t = db.get_track(conn, tid)
        if t is None or t["locked"] or t["year_src"] in ("manual", "discogs_manual"):
            skipped += 1
            continue
        best = best_candidate(conn, tid)
        if best is None:
            skipped += 1
            continue
        db.set_field(conn, tid, "year", best[1]["year"], "manual", commit=False)
        conn.execute("UPDATE tracks SET year_warning=NULL WHERE id=?", (tid,))
        done += 1
    conn.commit()
    return done, skipped
