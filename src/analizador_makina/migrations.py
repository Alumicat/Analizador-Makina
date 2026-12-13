"""Migraciones versionadas de la base de datos.

- La versión vive en meta('schema'). La base de datos de 0.1.0 es la versión 1.
- Una base de datos nueva se crea con el esquema 1 y pasa por las mismas
  migraciones que una antigua: así cada migración se ejecuta siempre.
- Antes de migrar una base de datos que ya tenía datos se hace una copia de
  seguridad completa (API de copia de SQLite) en <carpeta de datos>/copias_seguridad.
  Se conservan las 5 últimas.
- Cada migración va en una transacción: si algo falla, se deshace (ROLLBACK) y,
  si aun así la base de datos no quedara en la versión de partida, se restaura
  la copia. Nunca se borra una columna ni una fila del usuario.
- Desde la versión 3 existen las filas "completas" (tracks.locked=1): ninguna
  migración posterior puede cambiar sus datos (toda sentencia UPDATE sobre
  tracks debe llevar "locked=0"; una prueba lo vigila).
"""
from __future__ import annotations

import glob
import logging
import os
import sqlite3
import time

log = logging.getLogger("analizador.migrations")

KEEP_BACKUPS = 5


class MigrationError(Exception):
    pass


# Esquema exacto de 0.1.0 (versión 1). NO MODIFICAR: los cambios van en MIGRATIONS.
SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS folders (path TEXT PRIMARY KEY, added_at REAL);
CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY,
    identity TEXT NOT NULL,
    path TEXT NOT NULL,
    folder TEXT NOT NULL,
    filename TEXT NOT NULL,
    ext TEXT,
    file_size INTEGER,
    file_mtime REAL,
    audio_size INTEGER,
    duration REAL,
    bitrate INTEGER,
    samplerate INTEGER,
    codec TEXT,
    status TEXT NOT NULL DEFAULT 'ok',
    error TEXT,
    artist TEXT, artist_src TEXT,
    title TEXT, title_src TEXT,
    year INTEGER, year_src TEXT,
    year_status TEXT DEFAULT 'pending',
    year_warning TEXT,
    vtype TEXT, vtype_src TEXT,
    vocal_prob REAL,
    bpm REAL, bpm_src TEXT,
    musical_key TEXT, musical_key_src TEXT,
    listened INTEGER NOT NULL DEFAULT 0,
    comment TEXT NOT NULL DEFAULT '',
    is_reference INTEGER NOT NULL DEFAULT 0,
    analyzed INTEGER NOT NULL DEFAULT 0,
    identified INTEGER NOT NULL DEFAULT 0,
    added_at REAL,
    updated_at REAL
);
CREATE INDEX IF NOT EXISTS idx_tracks_identity ON tracks(identity);
CREATE UNIQUE INDEX IF NOT EXISTS idx_tracks_path ON tracks(path);
CREATE INDEX IF NOT EXISTS idx_tracks_folder ON tracks(folder);
CREATE TABLE IF NOT EXISTS verified (track_id INTEGER NOT NULL, field TEXT NOT NULL, PRIMARY KEY (track_id, field));
CREATE TABLE IF NOT EXISTS analysis (
    track_id INTEGER PRIMARY KEY,
    bpm_raw REAL, bpm_confidence REAL, musical_key TEXT, key_confidence REAL,
    vocal_features TEXT, vocal_prob REAL, embedding BLOB, fingerprint TEXT, fp_duration REAL,
    seconds REAL, analyzed_at REAL
);
CREATE TABLE IF NOT EXISTS ident (
    track_id INTEGER PRIMARY KEY, year INTEGER, method TEXT, confidence TEXT, detail TEXT, done_at REAL
);
CREATE TABLE IF NOT EXISTS year_candidates (
    id INTEGER PRIMARY KEY, track_id INTEGER NOT NULL, year INTEGER NOT NULL, source TEXT NOT NULL,
    artist TEXT, title TEXT, release TEXT, score REAL, ext_id TEXT, url TEXT
);
CREATE INDEX IF NOT EXISTS idx_cand_track ON year_candidates(track_id);
CREATE TABLE IF NOT EXISTS online_cache (key TEXT PRIMARY KEY, response TEXT, fetched_at REAL);
CREATE TABLE IF NOT EXISTS queue (
    track_id INTEGER NOT NULL, task TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0, next_try REAL NOT NULL DEFAULT 0, last_error TEXT,
    priority INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (track_id, task)
);
"""

# versión -> (descripción, lista de sentencias). Solo se AÑADE: nunca se borra nada.
MIGRATIONS: dict[int, tuple[str, list[str]]] = {
    2: ("0.2.0: género, sello, texto de búsqueda, segmentos del análisis, estilos sin asignar", [
        "ALTER TABLE tracks ADD COLUMN genre TEXT",
        "ALTER TABLE tracks ADD COLUMN genre_src TEXT",
        "ALTER TABLE tracks ADD COLUMN label TEXT",
        "ALTER TABLE tracks ADD COLUMN label_src TEXT",
        "ALTER TABLE tracks ADD COLUMN search_text TEXT",          # editado por el usuario
        "ALTER TABLE tracks ADD COLUMN last_search TEXT",          # texto usado en la última búsqueda
        "ALTER TABLE tracks ADD COLUMN ident_error TEXT",          # último fallo (servicio y código)
        "ALTER TABLE analysis ADD COLUMN seg_embeddings BLOB",     # n x 1024 float16
        "ALTER TABLE analysis ADD COLUMN seg_features TEXT",       # JSON: lista de dicts por segmento
        "ALTER TABLE analysis ADD COLUMN seg_positions TEXT",      # JSON: [[inicio, duración], ...]
        "ALTER TABLE analysis ADD COLUMN analysis_version INTEGER NOT NULL DEFAULT 1",
        "ALTER TABLE year_candidates ADD COLUMN styles TEXT",      # JSON: estilos/géneros de la fuente
        "CREATE INDEX IF NOT EXISTS idx_tracks_year_status ON tracks(year_status)",
        """CREATE TABLE IF NOT EXISTS unmapped_styles (
               style TEXT PRIMARY KEY, source TEXT, count INTEGER NOT NULL DEFAULT 0, first_seen REAL)""",
        # Los temas de la versión anterior que se quedaron sin respuesta por errores
        # de servicio no deben contar como 'sin identificar'.
        """UPDATE tracks SET year_status='retry' WHERE year_status IN ('pending', 'unidentified')
               AND id IN (SELECT track_id FROM queue WHERE task='identify' AND last_error IS NOT NULL
                          AND (last_error LIKE '%HTTP 5%' OR last_error LIKE '%Sin conexión%'
                               OR last_error LIKE '%reintentos%'))""",
    ]),
    3: ("0.2.2: filas completas (bloqueadas) y secciones de calibración por género y tipo", [
        "ALTER TABLE tracks ADD COLUMN locked INTEGER NOT NULL DEFAULT 0",   # columna "Completo"
        "ALTER TABLE tracks ADD COLUMN ref_genre TEXT",    # sección de calibración: género (NULL = sin asignar)
        "ALTER TABLE tracks ADD COLUMN ref_type TEXT",     # sección de calibración: 'melodia' | 'vocal'
        "CREATE INDEX IF NOT EXISTS idx_tracks_locked ON tracks(locked)",
        # Las referencias que ya tenían el tipo confirmado pasan a la sección temporal
        # "Sin género asignado" de su tipo. Las demás siguen siendo referencias (sin tipo):
        # no se pierde ninguna. No cambia ningún dato del tema, solo su sección.
        """UPDATE tracks SET ref_type=vtype
               WHERE is_reference=1 AND locked=0 AND vtype IN ('melodia', 'vocal')
                 AND (vtype_src IN ('manual', 'discogs_manual')
                      OR id IN (SELECT track_id FROM verified WHERE field='vtype'))""",
    ]),
}

LATEST = max(MIGRATIONS)


def current_version(conn) -> int:
    has_meta = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone()
    if not has_meta:
        return 0
    row = conn.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
    return int(row[0]) if row else 0


def backup_dir(db_path: str) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(db_path)), "copias_seguridad")


def make_backup(conn, db_path: str, version: int) -> str:
    d = backup_dir(db_path)
    os.makedirs(d, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = os.path.join(d, f"biblioteca_v{version}_{stamp}.sqlite")
    n = 1
    while os.path.exists(dest):
        n += 1
        dest = os.path.join(d, f"biblioteca_v{version}_{stamp}_{n}.sqlite")
    target = sqlite3.connect(dest)
    try:
        conn.backup(target)
    finally:
        target.close()
    _prune(d)
    log.info("Copia de seguridad antes de migrar: %s", dest)
    return dest


def _prune(d: str) -> None:
    files = sorted(glob.glob(os.path.join(d, "biblioteca_v*.sqlite")), key=os.path.getmtime)
    for f in files[:-KEEP_BACKUPS]:
        try:
            os.remove(f)
        except OSError:
            pass


def _has_user_data(conn) -> bool:
    try:
        return conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0] > 0 or \
            conn.execute("SELECT COUNT(*) FROM folders").fetchone()[0] > 0
    except sqlite3.Error:
        return False


def migrate(conn: sqlite3.Connection, db_path: str, fail_at: int | None = None,
            target: int | None = None) -> list[int]:
    """Lleva la base de datos a la última versión (o a `target`, solo para las pruebas).
    Devuelve las versiones aplicadas. fail_at: solo para las pruebas (simula un fallo)."""
    latest = LATEST if target is None else min(target, LATEST)
    version = current_version(conn)
    if version == 0:
        conn.executescript(SCHEMA_V1)
        conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('schema', '1')")
        conn.commit()
        version = 1
    if version > LATEST:
        raise MigrationError(f"La base de datos es de una versión más nueva de la app (esquema {version}). "
                             "Instala la última versión; no se ha tocado nada.")
    if version >= latest:
        return []
    backup = make_backup(conn, db_path, version) if _has_user_data(conn) else None
    applied = []
    old_iso = conn.isolation_level
    conn.isolation_level = None          # transacciones explícitas
    try:
        for v in range(version + 1, latest + 1):
            desc, stmts = MIGRATIONS[v]
            conn.execute("BEGIN IMMEDIATE")
            if current_version(conn) >= v:      # otra conexión ya la aplicó
                conn.execute("ROLLBACK")
                continue
            try:
                for i, sql in enumerate(stmts):
                    if fail_at == v and i == len(stmts) // 2:
                        raise sqlite3.OperationalError("fallo simulado")
                    conn.execute(sql)
                conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('schema', ?)", (str(v),))
                conn.execute("COMMIT")
            except Exception as e:
                conn.execute("ROLLBACK")
                log.error("La migración a la versión %s falló: %s", v, e)
                if current_version(conn) != v - 1 and backup:
                    _restore(conn, backup)
                raise MigrationError(
                    f"No se pudo actualizar la base de datos (paso {v}: {desc}): {e}. "
                    f"Tus datos siguen como estaban" + (f"; copia de seguridad en {backup}" if backup else "")
                ) from e
            applied.append(v)
            log.info("Base de datos migrada a la versión %s (%s)", v, desc)
    finally:
        conn.isolation_level = old_iso
    return applied


def _restore(conn, backup: str) -> None:
    src = sqlite3.connect(backup)
    try:
        src.backup(conn)
    finally:
        src.close()
    log.warning("Base de datos restaurada desde la copia %s", backup)


def list_backups(db_path: str) -> list[str]:
    return sorted(glob.glob(os.path.join(backup_dir(db_path), "biblioteca_v*.sqlite")), key=os.path.getmtime)


def sample_check(tmpdir: str) -> str:
    """Autocomprobación (--selftest, también tras actualizar): crea una base de datos
    de 0.1.0 con datos de ejemplo (incluidas referencias con y sin tipo confirmado),
    la migra a la última versión y comprueba que no se pierde nada."""
    p = os.path.join(tmpdir, "migracion_prueba.sqlite")
    c = sqlite3.connect(p)
    c.executescript(SCHEMA_V1)
    c.execute("INSERT INTO meta VALUES('schema', '1')")
    c.execute("INSERT INTO folders VALUES('C:\\\\Musica', 1.0)")
    sample = [  # id, ref, vtype, vtype_src, verificado
        (1, 1, "vocal", "manual", True), (2, 1, "melodia", "analysis", True),
        (3, 1, "vocal", "analysis", False), (4, 0, "melodia", "manual", False)]
    for tid, ref, vt, vsrc, ver in sample:
        c.execute("""INSERT INTO tracks(id, identity, path, folder, filename, artist, artist_src, title, title_src,
                     year, year_src, vtype, vtype_src, bpm, bpm_src, listened, comment, is_reference, analyzed)
                     VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (tid, f"id{tid}", f"C:\\Musica\\t{tid}.mp3", "C:\\Musica", f"t{tid}.mp3", f"DJ {tid}", "manual",
                   f"Tema ñ {tid}", "tag", 1995 + tid, "manual", vt, vsrc, 170.0 + tid, "manual", tid % 2,
                   f"comentario {tid}", ref, 1))
        if ver:
            c.execute("INSERT INTO verified VALUES(?, 'vtype')", (tid,))
        c.execute("INSERT INTO analysis(track_id, bpm_raw, embedding) VALUES(?, ?, ?)", (tid, 88.0, b"\0\0" * 1024))
    c.commit()
    c.row_factory = sqlite3.Row
    before = [dict(r) for r in c.execute("SELECT * FROM tracks ORDER BY id")]
    applied = migrate(c, p)
    after = {r["id"]: dict(r) for r in c.execute("SELECT * FROM tracks ORDER BY id")}
    problems = []
    if current_version(c) != LATEST:
        problems.append(f"versión {current_version(c)} en vez de {LATEST}")
    if len(after) != len(before):
        problems.append("se han perdido temas")
    for old in before:
        new = after.get(old["id"], {})
        for k, v in old.items():
            if k != "year_status" and new.get(k) != v:
                problems.append(f"tema {old['id']}: {k} cambió")
    want = {1: "vocal", 2: "melodia", 3: None, 4: None}
    for tid, rt in want.items():
        if after.get(tid, {}).get("ref_type") != rt:
            problems.append(f"tema {tid}: sección {after.get(tid, {}).get('ref_type')} en vez de {rt}")
    if sum(r["is_reference"] for r in after.values()) != 3:
        problems.append("se ha perdido alguna referencia")
    if not list_backups(p):
        problems.append("no se hizo copia de seguridad")
    c.close()
    if problems:
        raise MigrationError("; ".join(problems))
    return f"esquema 1 → {LATEST} OK ({len(after)} temas, 3 referencias; pasos {applied})"
