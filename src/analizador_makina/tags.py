"""Lectura de etiquetas e información técnica. SOLO LECTURA.

El archivo se abre siempre con open(path, 'rb') y se le pasa a mutagen el
objeto ya abierto, así mutagen no puede escribir aunque quisiera. Nunca se
llama a save() ni a delete().
"""
from __future__ import annotations

import datetime
import re

_YEAR_RE = re.compile(r"(19[5-9]\d|20\d{2})")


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


def _first(tags, *keys):
    if tags is None:
        return None
    for k in keys:
        try:
            v = tags.get(k)
        except Exception:  # noqa: BLE001
            v = None
        if v:
            if isinstance(v, (list, tuple)):
                v = v[0] if v else None
            if v is not None:
                s = str(v).strip()
                if s:
                    return s
    return None


def read_file_info(path: str) -> dict:
    """Devuelve artista, título, año de etiqueta e información técnica.

    Lanza excepción si el archivo no se puede leer; el que llama lo marca con error.
    """
    import mutagen

    info: dict = {"artist": None, "title": None, "year": None, "duration": None,
                  "bitrate": None, "samplerate": None, "codec": None}
    with open(path, "rb") as fh:  # solo lectura
        audio = mutagen.File(fh, easy=True)
        if audio is None:
            raise ValueError("Formato de audio no reconocido")
        tags = audio.tags
        info["artist"] = _first(tags, "artist", "albumartist")
        info["title"] = _first(tags, "title")
        # año original si existe; si no, fecha de la edición
        info["year"] = parse_year(_first(tags, "originaldate", "originalyear")) or \
            parse_year(_first(tags, "date", "year"))
        st = getattr(audio, "info", None)
        if st is not None:
            length = getattr(st, "length", None)
            info["duration"] = float(length) if length else None
            br = getattr(st, "bitrate", None)
            info["bitrate"] = int(round(br / 1000)) if br else None
            info["samplerate"] = getattr(st, "sample_rate", None)
            info["codec"] = getattr(st, "codec", None) or type(audio).__name__.replace("Easy", "")
    if info["bitrate"] is None and info["duration"]:
        import os

        info["bitrate"] = int(round(os.path.getsize(path) * 8 / info["duration"] / 1000))
    return info
