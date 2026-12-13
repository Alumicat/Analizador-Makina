"""Lectura de etiquetas e información técnica con tinytag (MIT). SOLO LECTURA.

tinytag solo sabe leer: abre el archivo con open(path, 'rb') y no tiene ninguna
función de escritura. Aquí nunca se escribe nada en los archivos de música.
"""
from __future__ import annotations

import datetime
import os
import re

_YEAR_RE = re.compile(r"(19[5-9]\d|20\d{2})")

# Claves de "fecha original" que tinytag deja en .other según el formato
_ORIGINAL_KEYS = ("tdor", "tory", "originaldate", "originalyear", "original_date", "original_year",
                  "xdor", "origyear")


def parse_year(value) -> int | None:
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        for v in value:
            y = parse_year(v)
            if y:
                return y
        return None
    m = _YEAR_RE.search(str(value))
    if not m:
        return None
    y = int(m.group(1))
    if y > datetime.date.today().year + 1:
        return None
    return y


def _clean(s) -> str | None:
    if s is None:
        return None
    s = str(s).replace("\x00", "").strip()
    return s or None


def _original_year(other: dict) -> int | None:
    for k, v in (other or {}).items():
        lk = k.lower()
        if lk in _ORIGINAL_KEYS or lk.endswith(":originaldate") or lk.endswith(":originalyear"):
            y = parse_year(v)
            if y:
                return y
    return None


def read_file_info(path: str) -> dict:
    """Artista, título, año de etiqueta, duración, bitrate y frecuencia.

    Lanza excepción si el archivo no se puede leer; el que llama lo marca con error.
    """
    from tinytag import TinyTag

    t = TinyTag.get(path, image=False)
    info = {
        "artist": _clean(t.artist) or _clean(getattr(t, "albumartist", None)),
        "title": _clean(t.title),
        "year": _original_year(getattr(t, "other", {}) or {}) or parse_year(t.year),
        "duration": float(t.duration) if t.duration else None,
        "bitrate": int(round(t.bitrate)) if t.bitrate else None,
        "samplerate": int(t.samplerate) if t.samplerate else None,
        "codec": None,
        "genre": _clean(getattr(t, "genre", None)),
    }
    if not info["duration"]:
        raise ValueError("No se pudo leer la duración (¿archivo dañado?)")
    if info["bitrate"] is None:
        info["bitrate"] = int(round(os.path.getsize(path) * 8 / info["duration"] / 1000))
    return info
