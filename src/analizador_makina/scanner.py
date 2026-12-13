"""Escaneo recursivo de carpetas: alta de temas, movidos y no encontrados.

- Un tema ya conocido con el mismo tamaño y fecha de archivo no se relee.
  (La fecha del archivo solo sirve para eso; nunca como año.)
- Si un archivo nuevo tiene la identidad de un tema que estaba en otra ruta,
  es el mismo tema movido: se actualiza la ruta y se conservan sus datos.
- Los temas de la carpeta cuyo archivo ya no está se marcan "no encontrado"
  sin borrar nada.
"""
from __future__ import annotations

import logging
import os
from typing import Callable

from . import AUDIO_EXTENSIONS, db, identity, tags
from .filename_parser import parse_filename

log = logging.getLogger("analizador.scanner")


def iter_audio_files(folder: str):
    for root, dirs, files in os.walk(folder):
        dirs.sort()
        for f in sorted(files):
            if f.lower().endswith(AUDIO_EXTENSIONS) and not f.startswith("._"):
                yield os.path.join(root, f)


def _file_info(path: str) -> dict:
    st = os.stat(path)
    ident, audio_size = identity.compute_identity(path)
    return {
        "identity": ident,
        "path": path,
        "folder": os.path.dirname(path),
        "filename": os.path.basename(path),
        "ext": os.path.splitext(path)[1].lower().lstrip("."),
        "file_size": st.st_size,
        "file_mtime": st.st_mtime,
        "audio_size": audio_size,
    }


_CFG = None    # configuración cargada una vez por escaneo (mapa de géneros)


def apply_tags(conn, track_id: int, path: str, tinfo: dict | None) -> None:
    """Rellena artista/título/año desde etiqueta o nombre de archivo (sin pisar lo manual)."""
    parsed = parse_filename(path)
    t = tinfo or {}
    if t.get("artist"):
        db.set_field(conn, track_id, "artist", t["artist"], "tag", commit=False)
    elif parsed["artist"]:
        db.set_field(conn, track_id, "artist", parsed["artist"], "filename", commit=False)
    if t.get("title"):
        db.set_field(conn, track_id, "title", t["title"], "tag", commit=False)
    elif parsed["title"]:
        db.set_field(conn, track_id, "title", parsed["title"], "filename", commit=False)
    if t.get("year"):
        if db.set_field(conn, track_id, "year", t["year"], "tag", commit=False):
            db.set_year_status(conn, track_id, "ok", commit=False)
    if t.get("genre"):
        from . import config as config_mod, genres

        global _CFG
        if _CFG is None:
            _CFG = config_mod.load()
        # puede venir "Makina; Hardcore" o "(25)Makina"
        import re as _re
        styles = [x for x in _re.split(r"[;/,]|\(\d+\)", t["genre"]) if x.strip()]
        genres.apply_suggestion(conn, _CFG, track_id, styles, "etiqueta")
    if parsed.get("year_hint"):
        db.add_filename_candidate(conn, track_id, parsed["year_hint"])


def register_file(conn, path: str) -> tuple[int | None, str]:
    """Da de alta o actualiza un archivo. Devuelve (track_id, 'new'|'moved'|'same'|'updated'|'error')."""
    path = os.path.normpath(os.path.abspath(path))
    existing = db.find_by_path(conn, path)
    try:
        st = os.stat(path)
    except OSError as e:
        return None, f"error: {e}"
    if existing is not None and existing["file_size"] == st.st_size \
            and existing["file_mtime"] == st.st_mtime and existing["status"] != "error":
        if existing["status"] != "ok":
            db.mark_status(conn, existing["id"], "ok", commit=False)
        return existing["id"], "same"
    try:
        info = _file_info(path)
    except OSError as e:
        return None, f"error: {e}"
    try:
        tinfo = tags.read_file_info(path)
        info.update(duration=tinfo["duration"], bitrate=tinfo["bitrate"],
                    samplerate=tinfo["samplerate"], codec=tinfo["codec"])
        tag_error = None
    except Exception as e:  # noqa: BLE001
        tinfo = None
        tag_error = f"No se pudo leer: {type(e).__name__}: {e}"

    if existing is not None:
        changed_audio = existing["identity"] != info["identity"]
        db.update_file_info(conn, existing["id"], info)
        apply_tags(conn, existing["id"], path, tinfo)
        if tag_error:
            db.mark_status(conn, existing["id"], "error", tag_error, commit=False)
        if changed_audio:
            db.enqueue(conn, [existing["id"]], "analyze", force=True)
            db.enqueue(conn, [existing["id"]], "identify", force=True)
        return existing["id"], "updated"

    # ¿Es un tema conocido que estaba en otra ruta?
    for cand in db.find_by_identity(conn, info["identity"]):
        if cand["path"] != path and not os.path.exists(cand["path"]):
            db.update_file_info(conn, cand["id"], info)
            apply_tags(conn, cand["id"], path, tinfo)
            log.info("Tema recuperado por huella: %s -> %s", cand["path"], path)
            return cand["id"], "moved"

    info["status"] = "error" if tag_error else "ok"
    info["error"] = tag_error
    tid = db.insert_track(conn, info)
    apply_tags(conn, tid, path, tinfo)
    if not tag_error:
        db.enqueue(conn, [tid], "analyze")
        db.enqueue(conn, [tid], "identify")
    return tid, "new"


def scan_folder(conn, folder: str, progress: Callable[[int, str], None] | None = None,
                should_stop: Callable[[], bool] | None = None) -> dict:
    global _CFG
    _CFG = None
    folder = os.path.normpath(os.path.abspath(folder))
    stats = {"new": 0, "moved": 0, "same": 0, "updated": 0, "error": 0, "not_found": 0}
    seen: set[str] = set()
    for i, path in enumerate(iter_audio_files(folder), start=1):
        if should_stop and should_stop():
            break
        tid, what = register_file(conn, path)
        seen.add(os.path.normpath(path))
        key = what if what in stats else "error"
        stats[key] += 1
        if key == "error":
            log.warning("Error al escanear %s: %s", path, what)
        if i % 50 == 0:
            conn.commit()
        if progress:
            progress(i, path)
    conn.commit()
    if not (should_stop and should_stop()):
        prefix = folder.rstrip("\\/") + os.sep
        rows = conn.execute("SELECT id, path FROM tracks WHERE (folder = ? OR folder LIKE ?) AND status != 'not_found'",
                            (folder, prefix + "%")).fetchall()
        for r in rows:
            if r["path"] not in seen and not os.path.exists(r["path"]):
                db.mark_status(conn, r["id"], "not_found", commit=False)
                stats["not_found"] += 1
        conn.commit()
        # los que se quedaron "pendiente de reintento" (503, sin red) se vuelven a buscar
        retry = db.retry_ids(conn, folder)
        if retry:
            db.enqueue(conn, retry, "identify", force=True, priority=1)
        stats["retry"] = len(retry)
    return stats


def recover_by_fingerprint(conn, track_id: int, threshold: float = 0.9) -> int | None:
    """Tras analizar un tema nuevo: si coincide por huella acústica con uno 'no encontrado'
    (p. ej. lo movieron y además le cambiaron las etiquetas), se fusionan conservando los
    datos del antiguo. Devuelve el id que queda."""
    from . import chromaprint

    row = conn.execute("SELECT t.duration, a.fingerprint FROM tracks t JOIN analysis a ON a.track_id=t.id WHERE t.id=?",
                       (track_id,)).fetchone()
    if not row or not row["fingerprint"]:
        return None
    dur = row["duration"] or 0
    cands = conn.execute(
        """SELECT t.id, a.fingerprint FROM tracks t JOIN analysis a ON a.track_id=t.id
           WHERE t.status='not_found' AND t.id != ? AND a.fingerprint IS NOT NULL
           AND ABS(COALESCE(t.duration,0) - ?) <= 3""", (track_id, dur)).fetchall()
    if not cands:
        return None
    mine = chromaprint.decompress(row["fingerprint"])
    for c in cands:
        if chromaprint.similarity(mine, chromaprint.decompress(c["fingerprint"])) >= threshold:
            db.merge_into(conn, c["id"], track_id)
            log.info("Tema recuperado por huella acústica: %s", c["id"])
            return c["id"]
    return None
