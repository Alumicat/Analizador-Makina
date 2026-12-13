"""Exportar selección: COPIA los archivos a otra carpeta y, si se pide, escribe en las
copias la información de Analizador Makina como etiquetas.

Reglas:
- Los originales se abren solo para leer (copia byte a byte). Nunca se mueven,
  renombran ni modifican. Las etiquetas se escriben SOLO en la copia.
- Nunca se sobrescribe nada en el destino: si el nombre existe se añade " (2)",
  " (3)"... y la copia se crea con apertura exclusiva.
- mutagen se importa SOLO aquí (el análisis usa tinytag, que no puede escribir).

Campos (solo los que tienen valor; el resto de etiquetas de la copia se conserva):
  mp3 (ID3v2.3): TDRC año, TCON género, TBPM, TKEY tono, TXXX:TIPO, COMM comentario
  flac/ogg (Vorbis): DATE, GENRE, BPM, INITIALKEY, TIPO, COMMENT
  m4a (MP4): ©day, ©gen, tmpo, ----:com.apple.iTunes:initialkey, ----:com.apple.iTunes:TIPO, ©cmt
  wav: se copia sin etiquetas (aviso).
El tono se escribe igual que en la tabla (notación Camelot, p. ej. 8A).
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field

from . import db

log = logging.getLogger("analizador.export")

TYPE_TAG = {"melodia": "Melodía", "vocal": "Vocal", "dudoso": "Dudoso"}
TAGGABLE = {".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".mp4", ".aac"}
CHUNK = 1024 * 1024


@dataclass
class ExportResult:
    copied: int = 0
    tagged: int = 0
    untagged_wav: int = 0
    errors: list[str] = field(default_factory=list)
    cancelled: bool = False
    files: list[str] = field(default_factory=list)


def tag_values(t) -> dict:
    """Lo que se escribe, en el mismo formato que muestra la tabla."""
    out = {}
    if t["year"]:
        out["year"] = str(int(t["year"]))
    if t["genre"]:
        out["genre"] = str(t["genre"])
    if t["bpm"]:
        out["bpm"] = str(int(round(float(t["bpm"]))))
    if t["musical_key"]:
        out["key"] = str(t["musical_key"])
    if t["vtype"] in TYPE_TAG:
        out["type"] = TYPE_TAG[t["vtype"]]
    if (t["comment"] or "").strip():
        out["comment"] = t["comment"].strip()
    return out


def free_name(dest_dir: str, filename: str) -> str:
    base, ext = os.path.splitext(filename)
    cand = os.path.join(dest_dir, filename)
    n = 2
    while os.path.exists(cand):
        cand = os.path.join(dest_dir, f"{base} ({n}){ext}")
        n += 1
    return cand


def copy_file(src: str, dest_dir: str, cancel=None) -> str:
    """Copia byte a byte sin sobrescribir nunca. El original se abre en modo 'rb'."""
    while True:
        dst = free_name(dest_dir, os.path.basename(src))
        try:
            out = open(dst, "xb")          # exclusivo: falla si alguien lo creó entre medias
        except FileExistsError:
            continue
        break
    try:
        with open(src, "rb") as inp, out:
            while True:
                if cancel is not None and cancel():
                    raise InterruptedError
                buf = inp.read(CHUNK)
                if not buf:
                    break
                out.write(buf)
    except BaseException:
        try:
            os.remove(dst)                 # copia a medias: fuera (es nuestra, no el original)
        except OSError:
            pass
        raise
    return dst


def write_tags(path: str, values: dict) -> None:
    """Escribe las etiquetas en la COPIA. Lanza excepción si el formato no se puede etiquetar."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".mp3":
        _write_id3(path, values)
    elif ext in (".flac", ".ogg", ".oga", ".opus"):
        _write_vorbis(path, values)
    elif ext in (".m4a", ".mp4", ".aac"):
        _write_mp4(path, values)
    else:
        raise ValueError(f"Formato sin etiquetas: {ext}")


def _write_id3(path, v):
    from mutagen.id3 import COMM, ID3, TBPM, TCON, TDRC, TKEY, TXXX, ID3NoHeaderError

    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        tags = ID3()
    if "year" in v:
        tags.setall("TDRC", [TDRC(encoding=3, text=v["year"])])
    if "genre" in v:
        tags.setall("TCON", [TCON(encoding=3, text=v["genre"])])
    if "bpm" in v:
        tags.setall("TBPM", [TBPM(encoding=3, text=v["bpm"])])
    if "key" in v:
        tags.setall("TKEY", [TKEY(encoding=3, text=v["key"])])
    if "type" in v:
        tags.delall("TXXX:TIPO")
        tags.add(TXXX(encoding=3, desc="TIPO", text=v["type"]))
    if "comment" in v:
        # se sustituye solo el comentario principal (descripción vacía)
        for key in [k for k in tags.keys() if k.startswith("COMM") and tags[k].desc == ""]:
            del tags[key]
        tags.add(COMM(encoding=3, lang="spa", desc="", text=v["comment"]))
    tags.save(path, v2_version=3)


def _write_vorbis(path, v):
    import mutagen

    f = mutagen.File(path)
    if f is None:
        raise ValueError("Formato no reconocido")
    if f.tags is None:
        f.add_tags()
    names = {"year": "DATE", "genre": "GENRE", "bpm": "BPM", "key": "INITIALKEY", "type": "TIPO",
             "comment": "COMMENT"}
    for k, tag in names.items():
        if k in v:
            f.tags[tag] = [v[k]]
    f.save()


def _write_mp4(path, v):
    from mutagen.mp4 import MP4, MP4FreeForm

    f = MP4(path)
    if f.tags is None:
        f.add_tags()
    if "year" in v:
        f.tags["\xa9day"] = [v["year"]]
    if "genre" in v:
        f.tags.pop("gnre", None)
        f.tags["\xa9gen"] = [v["genre"]]
    if "bpm" in v:
        f.tags["tmpo"] = [int(v["bpm"])]
    if "key" in v:
        f.tags["----:com.apple.iTunes:initialkey"] = [MP4FreeForm(v["key"].encode("utf-8"))]
    if "type" in v:
        f.tags["----:com.apple.iTunes:TIPO"] = [MP4FreeForm(v["type"].encode("utf-8"))]
    if "comment" in v:
        f.tags["\xa9cmt"] = [v["comment"]]
    f.save()


def export_tracks(conn, track_ids: list[int], dest_dir: str, with_tags: bool,
                  progress=None, cancel=None) -> ExportResult:
    """progress(i, total, nombre); cancel() -> True para parar (lo copiado se queda)."""
    res = ExportResult()
    os.makedirs(dest_dir, exist_ok=True)
    total = len(track_ids)
    for i, tid in enumerate(track_ids):
        if cancel is not None and cancel():
            res.cancelled = True
            break
        t = db.get_track(conn, tid)
        if t is None:
            continue
        name = os.path.basename(t["path"])
        if progress:
            progress(i, total, name)
        if os.path.normcase(os.path.abspath(os.path.dirname(t["path"]))) == \
                os.path.normcase(os.path.abspath(dest_dir)):
            res.errors.append(f"{name}: el destino es su propia carpeta; elige otra")
            continue
        if not os.path.isfile(t["path"]):
            res.errors.append(f"{name}: el archivo ya no está en su ruta")
            continue
        try:
            dst = copy_file(t["path"], dest_dir, cancel)
        except InterruptedError:
            res.cancelled = True
            break
        except OSError as e:
            res.errors.append(f"{name}: no se pudo copiar ({e.strerror or e})")
            continue
        res.copied += 1
        res.files.append(dst)
        if not with_tags:
            continue
        ext = os.path.splitext(dst)[1].lower()
        if ext not in TAGGABLE:
            if ext == ".wav":
                res.untagged_wav += 1
            continue
        values = tag_values(t)
        if not values:
            continue
        try:
            write_tags(dst, values)
            res.tagged += 1
        except Exception as e:  # noqa: BLE001
            log.warning("No se pudieron escribir etiquetas en la copia %s: %s", dst, e)
            res.errors.append(f"{os.path.basename(dst)}: copiado, pero sin etiquetas ({e})")
    if progress:
        progress(total if not res.cancelled else i, total, "")
    return res
