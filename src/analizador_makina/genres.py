"""Género: lista del usuario, mapa de estilos y sugerencias.

- La lista de géneros y el mapa estilo -> género viven en la configuración y se
  editan en Ajustes.
- Los estilos/géneros que devuelven Discogs y MusicBrainz (y el de la etiqueta)
  se mapean a la lista. Si ninguno está en el mapa se sugiere el primero tal cual
  y todos los no mapeados se registran en "Estilos sin asignar".
- Lo sugerido se guarda con origen 'suggested' hasta que el usuario lo confirma;
  lo manual manda siempre (db.set_field).
"""
from __future__ import annotations

import time

from . import config as config_mod, db

DEFAULT_GENRES = ["Makina", "Hardtrance", "Hardcore", "Otros"]
DEFAULT_MAP = {
    "makina": "Makina",
    "mákina": "Makina",
    "hard trance": "Hardtrance",
    "hardtrance": "Hardtrance",
    "hardcore": "Hardcore",
    "gabber": "Hardcore",
    "happy hardcore": "Hardcore",
    "hardcore techno": "Hardcore",
    "speedcore": "Hardcore",
    "terrorcore": "Hardcore",
}


def norm(style: str) -> str:
    return " ".join((style or "").lower().replace("-", " ").split())


def mapping(cfg: config_mod.Config) -> dict[str, str]:
    m = dict(DEFAULT_MAP)
    m.update({norm(k): v for k, v in (cfg.genre_map or {}).items()})
    # un destino que ya no está en la lista del usuario no vale
    allowed = set(cfg.genres or DEFAULT_GENRES)
    return {k: v for k, v in m.items() if v in allowed}


def suggest(conn, cfg: config_mod.Config, styles: list[str], source: str) -> str | None:
    """Género sugerido para una lista de estilos (en orden de preferencia)."""
    styles = [s.strip() for s in styles if s and s.strip()]
    if not styles:
        return None
    m = mapping(cfg)
    allowed = {norm(g): g for g in (cfg.genres or DEFAULT_GENRES)}
    chosen = None
    for s in styles:
        n = norm(s)
        g = m.get(n) or allowed.get(n)
        if g:
            chosen = chosen or g
        else:
            register_unmapped(conn, s, source)
    return chosen or styles[0]


def register_unmapped(conn, style: str, source: str) -> None:
    conn.execute("""INSERT INTO unmapped_styles(style, source, count, first_seen) VALUES(?,?,1,?)
                    ON CONFLICT(style) DO UPDATE SET count=count+1""", (style.strip(), source, time.time()))


def unmapped(conn, cfg: config_mod.Config) -> list[dict]:
    m = mapping(cfg)
    allowed = {norm(g) for g in (cfg.genres or DEFAULT_GENRES)}
    return [dict(r) for r in conn.execute("SELECT * FROM unmapped_styles ORDER BY count DESC, style")
            if norm(r["style"]) not in m and norm(r["style"]) not in allowed]


def assign(conn, cfg: config_mod.Config, style: str, genre: str) -> int:
    """El usuario asigna un estilo a un género: se guarda en el mapa y se corrigen las
    sugerencias que eran ese estilo tal cual. Lo manual no se toca. Devuelve cuántos temas."""
    cfg.genre_map = dict(cfg.genre_map or {})
    cfg.genre_map[norm(style)] = genre
    config_mod.save(cfg)
    cur = conn.execute("UPDATE tracks SET genre=? WHERE genre_src='suggested' AND locked=0 AND lower(genre)=lower(?)",
                       (genre, style.strip()))
    conn.execute("DELETE FROM unmapped_styles WHERE lower(style)=lower(?)", (style.strip(),))
    conn.commit()
    return cur.rowcount


def apply_suggestion(conn, cfg, track_id: int, styles: list[str], source: str) -> str | None:
    g = suggest(conn, cfg, styles, source)
    if g:
        db.set_field(conn, track_id, "genre", g, "suggested", commit=False)
    return g


def confirm(conn, track_id: int) -> None:
    """Pasa lo sugerido a confirmado (manual)."""
    t = db.get_track(conn, track_id)
    if t and t["genre"]:
        db.set_field(conn, track_id, "genre", t["genre"], "manual")
