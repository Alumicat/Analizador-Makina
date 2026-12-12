"""AcoustID: huella Chromaprint -> grabaciones de MusicBrainz con sus ediciones."""
from __future__ import annotations

from .http import ACOUSTID_LIMIT, Client, ServiceError, cache_key

URL = "https://api.acoustid.org/v2/lookup"


def lookup(client: Client, api_key: str, fingerprint: str, duration: float) -> list[dict]:
    if not api_key:
        raise ServiceError("Falta la clave de AcoustID", retry=False)
    data = {
        "client": api_key,
        "duration": str(int(round(duration))),
        "fingerprint": fingerprint,
        "meta": "recordings releases",
        "format": "json",
    }
    res = client.request_json("POST", URL, limiter=ACOUSTID_LIMIT, data=data,
                              cache="acoustid:" + cache_key(fingerprint, int(round(duration))))
    if res.get("status") != "ok":
        err = (res.get("error") or {}).get("message", "error desconocido")
        raise ServiceError(f"AcoustID: {err}", retry=False)
    return res.get("results") or []


def _date_year(d) -> int | None:
    if isinstance(d, dict) and d.get("year"):
        try:
            return int(d["year"])
        except (TypeError, ValueError):
            return None
    return None


def candidates_from_results(results: list[dict], min_score: float = 0.5) -> list[dict]:
    """Una candidata por (grabación, edición) con año. Incluye la puntuación AcoustID."""
    out = []
    for r in results:
        score = float(r.get("score") or 0)
        if score < min_score:
            continue
        for rec in r.get("recordings") or []:
            artist = ", ".join(a.get("name", "") for a in rec.get("artists") or [])
            title = rec.get("title")
            for rel in rec.get("releases") or []:
                years = [_date_year(rel.get("date"))]
                years += [_date_year(ev.get("date")) for ev in rel.get("releaseevents") or []]
                years = [y for y in years if y]
                if not years:
                    continue
                out.append({
                    "year": min(years), "source": "acoustid", "artist": artist, "title": title,
                    "release": rel.get("title"), "score": score, "ext_id": rec.get("id"),
                    "url": f"https://musicbrainz.org/recording/{rec.get('id')}",
                    "duration": rec.get("duration"),
                })
    return out


def check_key(client: Client, api_key: str) -> bool:
    """True si AcoustID acepta la clave. Se usa una huella mínima: si la clave
    es mala, AcoustID responde 'invalid API key'; si es buena, se queja de la
    huella o devuelve una lista vacía."""
    try:
        res = client.request_json("POST", URL, limiter=ACOUSTID_LIMIT,
                                  data={"client": api_key, "duration": "200",
                                        "fingerprint": "AQAAAA", "format": "json"})
    except ServiceError as e:
        return "api key" not in str(e).lower()
    msg = str((res.get("error") or {}).get("message", "")).lower()
    return "api key" not in msg
