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
_LEADING_PATTERNS = [
    re.compile(r"^\(?\d{1,3}\)?\s*[-_.)]\s*"),           # "01 - ", "01. ", "(03) ", "1)"
    re.compile(r"^\d{2,3}\s+(?=\S)"),                     # "01 Artista - Título"
    re.compile(r"^[A-Da-d][1-9]\d?\s*[-_.)]?\s+(?=\S)"),  # caras de vinilo: "A1 ", "B2. "
    re.compile(r"^cd\s*\d+\s*[-_.]?\s*\d{1,3}\s*[-_.)]?\s*", re.IGNORECASE),
]
_SEPARATORS = re.compile(r"\s+[-–—]\s+|\s*[–—]\s*")


def parse_filename(path_or_name: str) -> dict:
    """Devuelve {'artist', 'title', 'year_hint'} (los dos primeros pueden ser None)."""
    name = os.path.splitext(os.path.basename(path_or_name))[0]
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

    # numeración inicial (solo un patrón, para no comerse títulos como "2 Unlimited")
    for pat in _LEADING_PATTERNS:
        stripped = pat.sub("", name, count=1)
        if stripped != name and stripped.strip():
            name = stripped.strip(" -_.")
            break

    parts = [p.strip() for p in _SEPARATORS.split(name) if p.strip()]
    if len(parts) < 2 and name.count("-") == 1:
        parts = [p.strip() for p in name.split("-") if p.strip()]
    if len(parts) >= 2:
        artist = parts[0]
        rest = [p for p in parts[1:] if not re.fullmatch(r"(original|extended)( mix)?|(19|20)\d{2}", p, re.I)]
        title = " - ".join(rest) if rest else parts[1]
    else:
        artist, title = None, (parts[0] if parts else None)
    return {"artist": artist or None, "title": title or None, "year_hint": year_hint}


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
