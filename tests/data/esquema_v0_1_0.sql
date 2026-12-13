-- Esquema exacto de la base de datos de Analizador Makina 0.1.0 (schema=1).
-- Se usa en las pruebas de migración. No modificar.

CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS folders (
    path TEXT PRIMARY KEY,
    added_at REAL
);

CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY,
    identity TEXT NOT NULL,
    path TEXT NOT NULL,
    folder TEXT NOT NULL,
    filename TEXT NOT NULL,
    ext TEXT,
    file_size INTEGER,
    file_mtime REAL,          -- solo para saber si hay que releer; NUNCA como año
    audio_size INTEGER,
    duration REAL,
    bitrate INTEGER,
    samplerate INTEGER,
    codec TEXT,
    status TEXT NOT NULL DEFAULT 'ok',   -- ok | not_found | error
    error TEXT,
    artist TEXT, artist_src TEXT,
    title TEXT, title_src TEXT,
    year INTEGER, year_src TEXT,
    year_status TEXT DEFAULT 'pending',
    year_warning TEXT,
    vtype TEXT, vtype_src TEXT,          -- 'melodia' | 'vocal'
    vocal_prob REAL,
    bpm REAL, bpm_src TEXT,
    musical_key TEXT, musical_key_src TEXT,   -- Camelot, p. ej. '8A'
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

CREATE TABLE IF NOT EXISTS verified (
    track_id INTEGER NOT NULL,
    field TEXT NOT NULL,
    PRIMARY KEY (track_id, field)
);

CREATE TABLE IF NOT EXISTS analysis (
    track_id INTEGER PRIMARY KEY,
    bpm_raw REAL,
    bpm_confidence REAL,
    musical_key TEXT,
    key_confidence REAL,
    vocal_features TEXT,     -- JSON
    vocal_prob REAL,
    embedding BLOB,          -- media de embeddings YAMNet (float16), para entrenar
    fingerprint TEXT,        -- Chromaprint comprimido (para AcoustID)
    fp_duration REAL,
    seconds REAL,            -- tiempo de análisis
    analyzed_at REAL
);

CREATE TABLE IF NOT EXISTS ident (
    track_id INTEGER PRIMARY KEY,
    year INTEGER,            -- mejor año automático (para la calibración)
    method TEXT,             -- tag | acoustid | musicbrainz | discogs | none
    confidence TEXT,         -- high | medium | none
    detail TEXT,
    done_at REAL
);

CREATE TABLE IF NOT EXISTS year_candidates (
    id INTEGER PRIMARY KEY,
    track_id INTEGER NOT NULL,
    year INTEGER NOT NULL,
    source TEXT NOT NULL,    -- acoustid | musicbrainz | discogs | filename
    artist TEXT, title TEXT, release TEXT,
    score REAL,
    ext_id TEXT,
    url TEXT
);
CREATE INDEX IF NOT EXISTS idx_cand_track ON year_candidates(track_id);

CREATE TABLE IF NOT EXISTS online_cache (
    key TEXT PRIMARY KEY,
    response TEXT,
    fetched_at REAL
);

CREATE TABLE IF NOT EXISTS queue (
    track_id INTEGER NOT NULL,
    task TEXT NOT NULL,      -- analyze | identify
    state TEXT NOT NULL DEFAULT 'pending',   -- pending | done | error
    attempts INTEGER NOT NULL DEFAULT 0,
    next_try REAL NOT NULL DEFAULT 0,
    last_error TEXT,
    priority INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (track_id, task)
);
