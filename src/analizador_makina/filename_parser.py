"""Extrae "Artista - Título" del nombre del archivo y normaliza para comparar."""
from __future__ import annotations

import os
import re
import unicodedata

# Paréntesis/corchetes que no forman parte del título
_NOISE_PAREN = re.compile(
    r"\s*[\(\[]\s*(original( mix| version)?|extended( mix| version)?|radio (edit|mix)|"
    r"free( download| dl)?|descarga gratis|preview|promo|clip|hq|hd|official( video| audio)?|"
    r"\d{2,3}\s*kbps|\d{2,3}k|320|vinyl rip|vinilo|remaster(ed)?( \d{4})?|www\.[^\)\]]+|"
    r"[^\)\]]*\.(com|net|org|es)\b[^\)\]]*)\s*[\)\]]",
    re.IGNORECASE,
)
_SQUARE = re.compile(r"\s*\[[^\]]*\]")
_CURLY = re.compile(r"\s*\{[^\}]*\}")
_YEAR_PAREN = re.compile(r"\s*[\(\[]\s*((?:19|20)\d{2})\s*[\)\]]")
# Números de pista al principio del nombre. Regla: solo números de 1-3 cifras seguidos
# de separador (. - _ )) o con cero a la izquierda; "2 Unlimited", "4 Strings" o
# "808 State" se quedan como están. Se aplica como mucho un patrón.
_TRACK_PATTERNS = [
    re.compile(r"^track\s*\d{1,3}\s*[-_.)]?\s*", re.IGNORECASE),     # "Track 03 - "
    re.compile(r"^cd\s*\d{1,2}\s*[-_.]\s*\d{1,3}\s*[-_.)]?\s*", re.IGNORECASE),  # "CD1-12 "
    re.compile(r"^\d{1,2}-\d{1,3}(?:\s*[-_.)]\s*|\s+)"),               # "1-05 " (disco-pista)
    re.compile(r"^\(\d{1,3}\)\s*[-_.]?\s*"),                            # "(01) "
    re.compile(r"^\d{1,3}\s*[-_.)]\s*"),                                # "01 - ", "01. ", "01_", "1)"
    re.compile(r"^0\d{1,2}\s+"),                                        # "01 Artista - Título"
    re.compile(r"^[A-Da-d][1-9]\d?\s*[-_.)]?\s+(?=\S)"),                # caras de vinilo: "A1 ", "B2. "
]
_SEPARATORS = re.compile(r"\s+[-–—]\s+|\s*[–—]\s*")


def _has_separator(name: str) -> bool:
    return bool(_SEPARATORS.search(name)) or name.count("-") == 1


def strip_track_number(name: str) -> tuple[str, bool]:
    """Quita un número de pista inicial. Devuelve (texto, si se quitó algo).

    No se quita si al hacerlo desaparece el separador "Artista - Título" que
    había (p. ej. "A1 - Caught In The Middle": ahí "A1" es el artista)."""
    for pat in _TRACK_PATTERNS:
        m = pat.match(name)
        if not m or m.end() == 0:
            continue
        rest = name[m.end():].strip(" -_.")
        if not rest:
            return name, False
        if _has_separator(name) and not _has_separator(rest):
            return name, False
        return rest, True
    return name, False


def parse_filename(path_or_name: str, strip_number: bool = True) -> dict:
    """Devuelve {'artist', 'title', 'year_hint', 'number_removed'}.

    strip_number=False: sin quitar el número de pista (para reintentar la búsqueda
    con el texto original cuando la búsqueda limpia no da resultado)."""
    name = os.path.splitext(os.path.basename(path_or_name))[0]
    name = re.sub(r"\s+", " ", name).strip()
    removed = False
    if strip_number:
        name, removed = strip_track_number(name)
    name = name.replace("_", " ")
    name = re.sub(r"\s+", " ", name).strip()

    year_hint = None
    m = _YEAR_PAREN.search(name)
    if m:
        year_hint = int(m.group(1))
        name = _YEAR_PAREN.sub("", name)

    name = _NOISE_PAREN.sub("", name)
    name = _SQUARE.sub("", name)
    name = _CURLY.sub("", name)
    name = re.sub(r"\s+", " ", name).strip(" -_.")

    parts = [p.strip() for p in _SEPARATORS.split(name) if p.strip()]
    if len(parts) < 2 and name.count("-") == 1:
        parts = [p.strip() for p in name.split("-") if p.strip()]
    if len(parts) >= 2:
        artist = parts[0]
        rest = [p for p in parts[1:] if not re.fullmatch(r"(original|extended)( mix)?|(19|20)\d{2}", p, re.I)]
        title = " - ".join(rest) if rest else parts[1]
    else:
        artist, title = None, (parts[0] if parts else None)
    return {"artist": artist or None, "title": title or None, "year_hint": year_hint, "number_removed": removed}


_BARE_NUMBER = re.compile(r"^\d{1,3}\s+(?=\S)")


def alt_query(path_or_name: str) -> tuple[str | None, str | None] | None:
    """Segunda búsqueda si la primera no da nada:
    - si se quitó un número de pista, con el texto original;
    - si empieza por un número sin cero ni separador ("12 DJ X - Tema"), sin él.
    Devuelve (artista, título) o None si no hay alternativa distinta."""
    main = parse_filename(path_or_name)
    if main["number_removed"]:
        alt = parse_filename(path_or_name, strip_number=False)
    else:
        name = os.path.basename(path_or_name)
        if not _BARE_NUMBER.match(name):
            return None
        alt = parse_filename(_BARE_NUMBER.sub("", name, count=1))
    pair = (alt["artist"], alt["title"])
    return pair if pair != (main["artist"], main["title"]) and alt["title"] else None


def search_text(artist: str | None, title: str | None) -> str:
    return f"{artist} - {title}" if artist and title else (title or artist or "")


def split_search_text(text: str) -> tuple[str | None, str | None]:
    """'Artista - Título' -> (artista, título). Sin separador: solo título."""
    text = (text or "").strip()
    parts = [p.strip() for p in _SEPARATORS.split(text) if p.strip()]
    if len(parts) < 2 and text.count("-") == 1:
        parts = [p.strip() for p in text.split("-") if p.strip()]
    if len(parts) >= 2:
        return parts[0], " - ".join(parts[1:])
    return None, (parts[0] if parts else None)


def _strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


_FEAT = re.compile(r"\s*[\(\[]?\b(feat\.?|ft\.?|featuring)\b.*$", re.IGNORECASE)


def normalize_title(s: str | None) -> str:
    if not s:
        return ""
    s = _strip_accents(s).lower()
    s = _NOISE_PAREN.sub("", s)
    s = _FEAT.sub("", s)
    s = s.replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def artist_tokens(s: str | None) -> set[str]:
    """Artistas principales normalizados: 'A & B feat. C' -> {'a', 'b', 'c'}."""
    if not s:
        return set()
    s = _strip_accents(s).lower()
    s = re.sub(r"\s*\(\d+\)", "", s)  # sufijo de Discogs para homónimos: "DJ X (2)"
    pieces = re.split(r"\s*(?:,|&|\+|/|\bvs\.?\b|\bversus\b|\bfeat\.?\b|\bft\.?\b|\bfeaturing\b|\band\b|\by\b|\bx\b)\s*", s)
    out = set()
    for p in pieces:
        p = re.sub(r"^the\s+", "", p.strip())
        p = re.sub(r"[^a-z0-9]+", "", p)
        if p:
            out.add(p)
    return out


def same_artist(a: str | None, b: str | None) -> bool:
    ta, tb = artist_tokens(a), artist_tokens(b)
    return bool(ta and tb and (ta & tb))


def same_title(a: str | None, b: str | None) -> bool:
    na, nb = normalize_title(a), normalize_title(b)
    return bool(na and na == nb)
