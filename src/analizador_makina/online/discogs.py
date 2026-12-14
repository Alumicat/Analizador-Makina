"""Discogs: búsqueda por artista y título (requiere token personal, ~60 por minuto)."""
from __future__ import annotations

import re

from .http import DISCOGS_LIMIT, Client, ServiceError, cache_key

API = "https://api.discogs.com"
TOKEN_PAGE = "https://www.discogs.com/settings/developers"


def _headers(token: str | None) -> dict:
    # sin token se consulta sin autenticar (Discogs lo permite para fichas, con menos cupo)
    return {"Authorization": f"Discogs token={token.strip()}"} if token and token.strip() else {}


def check_identity(client: Client, token: str) -> tuple[str, str, str]:
    """Consulta de identidad (/oauth/identity).

    Devuelve (estado, usuario, mensaje): estado 'ok', 'invalid' (Discogs rechaza
    el token) o 'error' (no se pudo comprobar: sin conexión, servicio caído...).
    """
    if not token or not token.strip():
        return "invalid", "", "El token está vacío."
    try:
        res = client.request_json("GET", f"{API}/oauth/identity", limiter=DISCOGS_LIMIT,
                                  headers=_headers(token))
    except ServiceError as e:
        if e.status in (401, 403):
            return "invalid", "", "Discogs no acepta este token. Genera uno nuevo o cópialo otra vez entero."
        return "error", "", f"No se pudo comprobar con Discogs ({e.status or 'error'}). Se reintentará."
    except Exception:  # noqa: BLE001 (sin conexión, DNS, proxy...)
        return "error", "", "No se pudo conectar con Discogs (¿sin conexión?). Se reintentará."
    user = (res or {}).get("username") or ""
    return "ok", user, f"Conectado como {user}" if user else "Conectado"


def test_token(client: Client, token: str) -> tuple[bool, str]:
    state, _user, msg = check_identity(client, token)
    return state == "ok", msg


def search(client: Client, token: str, artist: str | None, title: str, limit: int = 10,
           free: bool = False) -> list[dict]:
    """free=False: campos estrictos (artista y pista). free=True: texto libre «artista título»,
    como en la web de Discogs; encuentra grafías distintas («DJ X (2)», «(Original Mix)»)."""
    if free:
        params = {"type": "release", "q": f"{artist or ''} {title}".strip(), "per_page": str(limit)}
    else:
        params = {"type": "release", "track": title, "per_page": str(limit)}
        if artist:
            params["artist"] = artist
    key = cache_key(artist, title, limit) + (":libre" if free else "")
    res = client.request_json("GET", f"{API}/database/search", limiter=DISCOGS_LIMIT, params=params,
                              headers=_headers(token), cache="discogs:search:" + key)
    return res.get("results") or []


def release(client: Client, token: str, release_id: int) -> dict:
    return client.request_json("GET", f"{API}/releases/{release_id}", limiter=DISCOGS_LIMIT,
                               headers=_headers(token), cache=f"discogs:release:{release_id}")


def master(client: Client, token: str | None, master_id: int) -> dict:
    return client.request_json("GET", f"{API}/masters/{master_id}", limiter=DISCOGS_LIMIT,
                               headers=_headers(token), cache=f"discogs:master:{master_id}")


def parse_duration(s: str | None) -> float | None:
    if not s:
        return None
    m = re.fullmatch(r"(?:(\d+):)?(\d+):(\d{2})", s.strip())
    if not m:
        return None
    h, mi, se = m.groups()
    return (int(h or 0) * 3600) + int(mi) * 60 + int(se)


def candidates_from_search(results: list[dict]) -> list[dict]:
    out = []
    for r in results:
        y = r.get("year")
        try:
            y = int(y)
        except (TypeError, ValueError):
            continue
        title = r.get("title") or ""
        artist, _, rel_title = title.partition(" - ")
        fmt = ", ".join(r.get("format") or [])
        label = ", ".join((r.get("label") or [])[:1])
        out.append({
            "year": y, "source": "discogs", "artist": artist or None, "title": None,
            "release": f"{rel_title or title}" + (f" [{label}]" if label else "") + (f" ({fmt})" if fmt else ""),
            "score": None, "ext_id": str(r.get("id")),
            "url": "https://www.discogs.com" + r["uri"] if str(r.get("uri", "")).startswith("/") else r.get("uri"),
            "release_id": r.get("id"),
            "styles": list(r.get("style") or []) + list(r.get("genre") or []),
        })
    return out


def find_track(rel: dict, title_matcher) -> dict | None:
    """Busca en la lista de pistas la que coincide con el título."""
    for t in rel.get("tracklist") or []:
        if t.get("type_", "track") == "track" and title_matcher(t.get("title")):
            return t
    return None
