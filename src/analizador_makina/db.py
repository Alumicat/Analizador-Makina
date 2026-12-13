"""Base de datos SQLite de la app. Aquí vive todo lo descubierto o corregido.

Reglas que se aplican aquí y no en la interfaz:
- Cada dato editable guarda su origen: tag, online, analysis, filename, manual.
- Lo manual manda: set_field() nunca sobrescribe un valor manual con otro que no lo sea.
- Los resultados automáticos (análisis, identificación) se guardan aparte en
  'analysis' e 'ident', para poder recalcular y para la calibración.
- Una fila "completa" (locked=1) no se modifica: set_field, set_comment,
  set_verified y los cambios de estado del año la respetan. Solo cambian en
  ella "Escuchada", la propia marca de completa y la información del archivo
  (ruta, "no encontrado").
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from typing import Any, Iterable

from . import migrations

SOURCES = ("tag", "filename", "online", "analysis", "suggested", "audio_suggested", "manual", "discogs_manual")
# Orígenes de una sugerencia de género sin confirmar
SUGGESTED_SOURCES = ("suggested", "audio_suggested")
# Orígenes que solo el usuario produce: nada automático los sobrescribe.
MANUAL_SOURCES = ("manual", "discogs_manual")
SOURCE_LABELS = {
    "tag": "Etiqueta",
    "filename": "Nombre de archivo",
    "online": "Online",
    "analysis": "Análisis",
    "suggested": "Sugerido",
    "audio_suggested": "Sugerido (audio)",
    "manual": "Manual",
    "discogs_manual": "Manual (Discogs)",
    None: "",
}
EDITABLE_FIELDS = ("artist", "title", "year", "vtype", "bpm", "musical_key", "genre", "label")

# year_status: pending (aún sin consultar online), ok, review, unidentified,
# retry (falló el servicio o la red: se reintentará; NO es "sin identificar")
YEAR_STATUS_LABELS = {
    "pending": "Pendiente",
    "ok": "",
    "review": "Revisar",
    "unidentified": "Sin identificar",
    "retry": "Pendiente de reintento",
}

# El esquema y sus cambios viven en migrations.py (versionados, con copia de seguridad).


def connect(path: str) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    migrations.migrate(conn, path)
    return conn


# --- Carpetas -----------------------------------------------------------------

def add_folder(conn, path: str) -> None:
    conn.execute("INSERT OR IGNORE INTO folders(path, added_at) VALUES(?, ?)",
                 (os.path.normpath(path), time.time()))
    conn.commit()


def remove_folder(conn, path: str) -> None:
    """Quita la carpeta de la lista. No borra datos de temas ni toca archivos."""
    conn.execute("DELETE FROM folders WHERE path = ?", (os.path.normpath(path),))
    conn.commit()


def list_folders(conn) -> list[str]:
    return [r["path"] for r in conn.execute("SELECT path FROM folders ORDER BY path")]


# --- Filas completas (bloqueadas) ---------------------------------------------------

def is_locked(conn, track_id: int) -> bool:
    row = conn.execute("SELECT locked FROM tracks WHERE id=?", (track_id,)).fetchone()
    return bool(row and row["locked"])


def locked_ids(conn, track_ids: Iterable[int]) -> set[int]:
    ids = list(track_ids)
    out: set[int] = set()
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        out |= {r[0] for r in conn.execute(
            f"SELECT id FROM tracks WHERE locked=1 AND id IN ({','.join('?' * len(part))})", part)}
    return out


def split_locked(conn, track_ids: Iterable[int]) -> tuple[list[int], int]:
    """(los que no están completos, cuántos completos se saltan)."""
    ids = list(track_ids)
    locked = locked_ids(conn, ids)
    return [t for t in ids if t not in locked], len(locked)


def set_locked(conn, track_ids: Iterable[int], value: bool) -> None:
    conn.executemany("UPDATE tracks SET locked=?, updated_at=? WHERE id=?",
                     [(1 if value else 0, time.time(), t) for t in track_ids])
    conn.commit()


KEY_FIELDS = {"year": "año", "vtype": "tipo", "genre": "género"}


def missing_key_fields(row) -> list[str]:
    """Datos clave que faltan antes de marcar como completo (Dudoso no es un tipo)."""
    out = []
    if row["year"] in (None, ""):
        out.append(KEY_FIELDS["year"])
    if row["vtype"] not in ("melodia", "vocal"):
        out.append(KEY_FIELDS["vtype"])
    if not row["genre"]:
        out.append(KEY_FIELDS["genre"])
    return out


def count_locked(conn) -> tuple[int, int]:
    r = conn.execute("SELECT COALESCE(SUM(locked), 0), COUNT(*) FROM tracks").fetchone()
    return int(r[0]), int(r[1])


# --- Campos con origen ------------------------------------------------------------

def is_verified(conn, track_id: int, field: str) -> bool:
    return conn.execute("SELECT 1 FROM verified WHERE track_id=? AND field=?",
                        (track_id, field)).fetchone() is not None


def set_field(conn, track_id: int, field: str, value: Any, source: str,
              commit: bool = True) -> bool:
    """Guarda un dato con su origen. Devuelve False si no se escribió.

    Un valor manual (o verificado) solo lo puede cambiar otro valor manual.
    Una fila completa no la cambia nadie (ni siquiera un valor manual).
    """
    if field not in EDITABLE_FIELDS:
        raise ValueError(f"Campo no editable: {field}")
    if source not in SOURCES:
        raise ValueError(f"Origen desconocido: {source}")
    row = conn.execute(f"SELECT {field}_src AS src, locked FROM tracks WHERE id=?", (track_id,)).fetchone()
    if row is None or row["locked"]:
        return False
    if source not in MANUAL_SOURCES and (row["src"] in MANUAL_SOURCES or is_verified(conn, track_id, field)):
        return False
    sets = [f"{field} = ?", f"{field}_src = ?", "updated_at = ?"]
    params: list[Any] = [value, source if value not in (None, "") else None, time.time()]
    if field == "year" and source in MANUAL_SOURCES:
        sets.append("year_status = ?")
        params.append("ok")
    conn.execute(f"UPDATE tracks SET {', '.join(sets)} WHERE id = ?", (*params, track_id))
    if commit:
        conn.commit()
    return True


def set_verified(conn, track_id: int, field: str, verified: bool = True) -> bool:
    if is_locked(conn, track_id):
        return False
    if verified:
        conn.execute("INSERT OR IGNORE INTO verified(track_id, field) VALUES(?, ?)", (track_id, field))
        conn.execute(f"UPDATE tracks SET {field}_src='manual' WHERE id=? AND {field} IS NOT NULL",
                     (track_id,))
    else:
        conn.execute("DELETE FROM verified WHERE track_id=? AND field=?", (track_id, field))
    conn.commit()
    return True


def verified_fields(conn, track_id: int) -> set[str]:
    return {r["field"] for r in conn.execute("SELECT field FROM verified WHERE track_id=?", (track_id,))}


def set_year_status(conn, track_id: int, status: str, commit: bool = True) -> None:
    """Cambia el estado del año salvo que el año sea manual."""
    conn.execute("UPDATE tracks SET year_status=? WHERE id=? AND locked=0 "
                 "AND COALESCE(year_src,'') NOT IN ('manual','discogs_manual')", (status, track_id))
    if commit:
        conn.commit()


def set_listened(conn, track_ids: Iterable[int], value: bool) -> None:
    conn.executemany("UPDATE tracks SET listened=?, updated_at=? WHERE id=?",
                     [(1 if value else 0, time.time(), t) for t in track_ids])
    conn.commit()


def set_comment(conn, track_id: int, text: str) -> bool:
    cur = conn.execute("UPDATE tracks SET comment=?, updated_at=? WHERE id=? AND locked=0",
                       (text or "", time.time(), track_id))
    conn.commit()
    return cur.rowcount > 0


def set_search_text(conn, track_id: int, text: str | None) -> bool:
    cur = conn.execute("UPDATE tracks SET search_text=? WHERE id=? AND locked=0", (text, track_id))
    conn.commit()
    return cur.rowcount > 0


# --- Temas ---------------------------------------------------------------------

def get_track(conn, track_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM tracks WHERE id=?", (track_id,)).fetchone()


def find_by_path(conn, path: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM tracks WHERE path=?", (path,)).fetchone()


def find_by_identity(conn, identity: str) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM tracks WHERE identity=? ORDER BY id", (identity,)).fetchall()


def insert_track(conn, info: dict) -> int:
    now = time.time()
    cols = ["identity", "path", "folder", "filename", "ext", "file_size", "file_mtime",
            "audio_size", "duration", "bitrate", "samplerate", "codec", "status", "error"]
    vals = [info.get(c) for c in cols]
    vals[cols.index("status")] = info.get("status") or "ok"
    cur = conn.execute(
        f"INSERT INTO tracks({', '.join(cols)}, added_at, updated_at) VALUES({', '.join('?' * len(cols))}, ?, ?)",
        (*vals, now, now))
    return int(cur.lastrowid)


def update_file_info(conn, track_id: int, info: dict) -> None:
    cols = ["identity", "path", "folder", "filename", "ext", "file_size", "file_mtime",
            "audio_size", "duration", "bitrate", "samplerate", "codec"]
    present = [c for c in cols if c in info]
    conn.execute(
        f"UPDATE tracks SET {', '.join(c + '=?' for c in present)}, status='ok', error=NULL, updated_at=? WHERE id=?",
        (*[info[c] for c in present], time.time(), track_id))


def mark_status(conn, track_id: int, status: str, error: str | None = None, commit=True) -> None:
    conn.execute("UPDATE tracks SET status=?, error=?, updated_at=? WHERE id=?",
                 (status, error, time.time(), track_id))
    if commit:
        conn.commit()


def merge_into(conn, keep_id: int, drop_id: int) -> None:
    """El tema 'drop' (nuevo) es el mismo que 'keep' (antiguo, no encontrado).

    Se conserva el registro antiguo (escuchada, comentario, datos manuales) con
    la ruta y la información de archivo del nuevo.
    """
    new = get_track(conn, drop_id)
    if new is None:
        return
    info = {c: new[c] for c in ("identity", "file_size", "file_mtime", "audio_size", "duration",
                                "bitrate", "samplerate", "codec", "folder", "filename", "ext")}
    path = new["path"]
    conn.execute("DELETE FROM queue WHERE track_id=?", (drop_id,))
    conn.execute("DELETE FROM year_candidates WHERE track_id=?", (drop_id,))
    conn.execute("DELETE FROM analysis WHERE track_id=? AND EXISTS (SELECT 1 FROM analysis WHERE track_id=?)",
                 (drop_id, keep_id))
    conn.execute("UPDATE analysis SET track_id=? WHERE track_id=?", (keep_id, drop_id))
    conn.execute("DELETE FROM ident WHERE track_id=?", (drop_id,))
    conn.execute("DELETE FROM verified WHERE track_id=?", (drop_id,))
    conn.execute("DELETE FROM tracks WHERE id=?", (drop_id,))
    info["path"] = path
    update_file_info(conn, keep_id, info)
    conn.commit()


# --- Análisis e identificación ------------------------------------------------------

def save_analysis(conn, track_id: int, res: dict, commit: bool = True) -> None:
    if is_locked(conn, track_id):        # una fila completa no se reanaliza
        return
    conn.execute(
        """INSERT INTO analysis(track_id, bpm_raw, bpm_confidence, musical_key, key_confidence,
               vocal_features, vocal_prob, embedding, fingerprint, fp_duration, seconds, analyzed_at,
               seg_embeddings, seg_features, seg_positions, analysis_version)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(track_id) DO UPDATE SET bpm_raw=excluded.bpm_raw,
               bpm_confidence=excluded.bpm_confidence, musical_key=excluded.musical_key,
               key_confidence=excluded.key_confidence, vocal_features=excluded.vocal_features,
               vocal_prob=excluded.vocal_prob, embedding=excluded.embedding,
               fingerprint=COALESCE(excluded.fingerprint, analysis.fingerprint),
               fp_duration=COALESCE(excluded.fp_duration, analysis.fp_duration),
               seconds=excluded.seconds, analyzed_at=excluded.analyzed_at,
               seg_embeddings=excluded.seg_embeddings, seg_features=excluded.seg_features,
               seg_positions=excluded.seg_positions, analysis_version=excluded.analysis_version""",
        (track_id, res.get("bpm_raw"), res.get("bpm_confidence"), res.get("key"),
         res.get("key_confidence"), json.dumps(res.get("vocal_features") or {}),
         res.get("vocal_prob"), _emb_blob(res.get("embedding")), res.get("fingerprint"), res.get("fp_duration"),
         res.get("seconds"), time.time(), _emb_blob(res.get("seg_embeddings")),
         json.dumps(res.get("seg_features")) if res.get("seg_features") else None,
         json.dumps(res.get("seg_positions")) if res.get("seg_positions") else None,
         ANALYSIS_VERSION if res.get("seg_embeddings") is not None else 1))
    conn.execute("UPDATE tracks SET analyzed=1, vocal_prob=? WHERE id=?", (res.get("vocal_prob"), track_id))
    if commit:
        conn.commit()


def _emb_blob(emb):
    if emb is None:
        return None
    import numpy as np

    return np.asarray(emb, dtype=np.float16).tobytes()


ANALYSIS_VERSION = 2     # 2 = con segmentos (0.2.0)


def segs_from_blob(blob):
    """n x 1024 (float32) o None."""
    e = emb_from_blob(blob)
    return None if e is None else e.reshape(-1, 1024)


def emb_from_blob(blob):
    if not blob:
        return None
    import numpy as np

    return np.frombuffer(blob, dtype=np.float16).astype(np.float32)


def get_analysis(conn, track_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM analysis WHERE track_id=?", (track_id,)).fetchone()


def save_ident(conn, track_id: int, year: int | None, method: str, confidence: str,
               detail: str = "", commit: bool = True) -> None:
    if is_locked(conn, track_id):
        return
    conn.execute(
        """INSERT INTO ident(track_id, year, method, confidence, detail, done_at) VALUES(?,?,?,?,?,?)
           ON CONFLICT(track_id) DO UPDATE SET year=excluded.year, method=excluded.method,
           confidence=excluded.confidence, detail=excluded.detail, done_at=excluded.done_at""",
        (track_id, year, method, confidence, detail, time.time()))
    conn.execute("UPDATE tracks SET identified=1 WHERE id=?", (track_id,))
    if commit:
        conn.commit()


def replace_candidates(conn, track_id: int, cands: list[dict], commit: bool = True) -> None:
    if is_locked(conn, track_id):
        return
    conn.execute("DELETE FROM year_candidates WHERE track_id=? AND source != 'filename'", (track_id,))
    conn.executemany(
        """INSERT INTO year_candidates(track_id, year, source, artist, title, release, score, ext_id, url, styles)
           VALUES(?,?,?,?,?,?,?,?,?,?)""",
        [(track_id, c["year"], c["source"], c.get("artist"), c.get("title"), c.get("release"),
          c.get("score"), c.get("ext_id"), c.get("url"),
          json.dumps(c["styles"], ensure_ascii=False) if c.get("styles") else None) for c in cands])
    if commit:
        conn.commit()


def add_filename_candidate(conn, track_id: int, year: int) -> None:
    conn.execute("DELETE FROM year_candidates WHERE track_id=? AND source='filename'", (track_id,))
    conn.execute("INSERT INTO year_candidates(track_id, year, source, release) VALUES(?,?,?,?)",
                 (track_id, year, "filename", "Año escrito en el nombre del archivo"))


def get_candidates(conn, track_id: int) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM year_candidates WHERE track_id=? ORDER BY year, source",
                        (track_id,)).fetchall()


# --- Caché online --------------------------------------------------------------------

def cache_get(conn, key: str, max_age: float | None = None) -> Any | None:
    row = conn.execute("SELECT response, fetched_at FROM online_cache WHERE key=?", (key,)).fetchone()
    if row is None:
        return None
    if max_age is not None and time.time() - row["fetched_at"] > max_age:
        return None
    return json.loads(row["response"])


def cache_put(conn, key: str, value: Any) -> None:
    conn.execute("INSERT OR REPLACE INTO online_cache(key, response, fetched_at) VALUES(?,?,?)",
                 (key, json.dumps(value), time.time()))
    conn.commit()


# --- Cola reanudable --------------------------------------------------------------------

def enqueue(conn, track_ids: Iterable[int], task: str, force: bool = False, priority: int = 0) -> int:
    n = 0
    for tid in track_ids:
        if force:
            conn.execute(
                """INSERT INTO queue(track_id, task, state, attempts, next_try, priority)
                   VALUES(?,?,'pending',0,0,?)
                   ON CONFLICT(track_id, task) DO UPDATE SET state='pending', attempts=0, next_try=0,
                   last_error=NULL, priority=excluded.priority""", (tid, task, priority))
        else:
            conn.execute("INSERT OR IGNORE INTO queue(track_id, task, priority) VALUES(?,?,?)",
                         (tid, task, priority))
        n += 1
    conn.commit()
    return n


def next_tasks(conn, task: str, limit: int, folder: str | None = None) -> list[int]:
    sql = """SELECT q.track_id FROM queue q JOIN tracks t ON t.id=q.track_id
             WHERE q.task=? AND q.state='pending' AND q.next_try <= ? AND t.status != 'not_found'"""
    params: list[Any] = [task, time.time()]
    if folder:
        sql += " AND (t.folder = ? OR t.folder LIKE ?)"
        params += [folder, folder.rstrip("\\/") + os.sep + "%"]
    sql += " ORDER BY q.priority DESC, q.track_id LIMIT ?"
    params.append(limit)
    return [r[0] for r in conn.execute(sql, params)]


def count_pending(conn, task: str, folder: str | None = None) -> int:
    sql = """SELECT COUNT(*) FROM queue q JOIN tracks t ON t.id=q.track_id
             WHERE q.task=? AND q.state='pending' AND t.status != 'not_found'"""
    params: list[Any] = [task]
    if folder:
        sql += " AND (t.folder = ? OR t.folder LIKE ?)"
        params += [folder, folder.rstrip("\\/") + os.sep + "%"]
    return conn.execute(sql, params).fetchone()[0]


def mark_retry(conn, track_id: int, error: str) -> None:
    """Fallo de red o de servicio: 'pendiente de reintento', nunca 'sin identificar'.
    Solo cambia el estado si el tema aún no tenía año confirmado."""
    conn.execute("""UPDATE tracks SET ident_error=?,
                    year_status=CASE WHEN year_status IN ('pending','unidentified','retry')
                                      AND COALESCE(year_src,'') NOT IN ('manual','discogs_manual')
                                     THEN 'retry' ELSE year_status END
                    WHERE id=? AND locked=0""", (error[:300], track_id))
    conn.commit()


def retry_ids(conn, folder: str | None = None) -> list[int]:
    sql = "SELECT id FROM tracks WHERE year_status='retry' AND status='ok' AND locked=0"
    params: list = []
    if folder:
        sql += " AND (folder=? OR folder LIKE ?)"
        params = [folder, folder.rstrip("\\/") + os.sep + "%"]
    return [r[0] for r in conn.execute(sql, params)]


def task_done(conn, track_id: int, task: str, commit: bool = True) -> None:
    conn.execute("UPDATE queue SET state='done', last_error=NULL WHERE track_id=? AND task=?", (track_id, task))
    if commit:
        conn.commit()


def task_failed(conn, track_id: int, task: str, error: str, retry_in: float | None,
                max_attempts: int = 5) -> None:
    """Fallo: reintento con espera creciente, o error definitivo."""
    row = conn.execute("SELECT attempts FROM queue WHERE track_id=? AND task=?", (track_id, task)).fetchone()
    attempts = (row["attempts"] if row else 0) + 1
    if retry_in is None or attempts >= max_attempts:
        conn.execute("UPDATE queue SET state='error', attempts=?, last_error=? WHERE track_id=? AND task=?",
                     (attempts, error, track_id, task))
    else:
        conn.execute("UPDATE queue SET attempts=?, last_error=?, next_try=? WHERE track_id=? AND task=?",
                     (attempts, error, time.time() + retry_in, track_id, task))
    conn.commit()
