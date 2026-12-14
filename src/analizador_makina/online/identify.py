"""Identificación del año de lanzamiento. Nunca se usa la fecha del archivo.

Orden: 1) etiqueta  2) huella AcoustID  3) texto en MusicBrainz y Discogs  4) sin identificar.

Confianza alta (se acepta sola): puntuación AcoustID >= 0,9, o artista y título
normalizados iguales y duración a ±5 s. Confianza media: estado "revisar" con
candidatas. El año encontrado nunca se escribe en el archivo.

Lo propuesto en el punto 3 del primer análisis: si el año viene de la etiqueta
pero online aparece una edición más antigua con confianza alta, se conserva el
de la etiqueta y se deja un aviso.
"""
from __future__ import annotations

import logging
import time
from typing import Callable

from .. import db
from ..config import Config
from ..filename_parser import alt_query, same_artist, same_title, search_text, split_search_text
from . import acoustid, discogs, musicbrainz
from .. import genres, review
from .http import Cancelled, Client, OfflineError, ServiceError

log = logging.getLogger("analizador.identify")

ACOUSTID_HIGH = 0.9
ACOUSTID_MIN = 0.5
DURATION_TOL = 5.0


class Identifier:
    def __init__(self, conn, cfg: Config, offline: bool = False, client: Client | None = None,
                 use_discogs: bool | None = None, discogs_token: str | None = None, on_wait=None):
        self.conn = conn
        self.cfg = cfg
        self.offline = offline or not cfg.online_enabled
        self.client = client or Client(conn, on_wait=on_wait)
        # Sin token explícito se usa el conectado en la app y se relee cada 30 s, para que
        # conectar o desconectar Discogs con la identificación en marcha tenga efecto.
        self._auto_token = discogs_token is None and use_discogs is not False
        self._token_read_at = 0.0
        self.discogs_token = discogs_token or ""
        self.use_discogs = bool(self.discogs_token) and use_discogs is not False
        self._refresh_token()
        self.stats = {"tag": 0, "online": 0, "review": 0, "unidentified": 0, "errors": 0}

    # -- cola ------------------------------------------------------------------
    def pending_ids(self, limit: int, folder: str | None = None) -> list[int]:
        """Primero los temas sin año en la etiqueta: son los que más ganan."""
        sql = """SELECT q.track_id FROM queue q JOIN tracks t ON t.id=q.track_id
                 WHERE q.task='identify' AND q.state='pending' AND q.next_try <= ?
                 AND t.status = 'ok' AND t.analyzed = 1"""
        params: list = [time.time()]
        if folder:
            import os

            sql += " AND (t.folder = ? OR t.folder LIKE ?)"
            params += [folder, folder.rstrip("\\/") + os.sep + "%"]
        sql += """ ORDER BY q.priority DESC,
                   CASE WHEN t.year_src='tag' THEN 1 ELSE 0 END,
                   q.track_id LIMIT ?"""
        params.append(limit)
        return [r[0] for r in self.conn.execute(sql, params)]

    def process_pending(self, limit: int = 1_000_000, folder: str | None = None,
                        should_stop: Callable[[], bool] | None = None,
                        on_progress: Callable[[int, int], None] | None = None,
                        on_track: Callable[[int], None] | None = None) -> str:
        """Procesa la cola. Devuelve 'terminado', 'detenido' o 'sin conexión'.

        Sin conexión no se hace nada: los temas con año en la etiqueta ya lo
        tienen desde el escaneo y el resto se queda pendiente para después.
        """
        if self.offline:
            return "sin conexión"
        # las esperas a un servicio se pueden cancelar mientras dura esta pasada
        prev_stop, self.client.should_stop = self.client.should_stop, should_stop
        try:
            return self._process(limit, folder, should_stop, on_progress, on_track)
        finally:
            self.client.should_stop = prev_stop

    def _process(self, limit, folder, should_stop, on_progress, on_track) -> str:
        done = 0
        total = len(self.pending_ids(limit, folder))
        while done < limit:
            ids = self.pending_ids(min(50, limit - done), folder)
            if not ids:
                return "terminado"
            for tid in ids:
                if should_stop and should_stop():
                    return "detenido"
                if db.is_locked(self.conn, tid):
                    # fila completa: no se identifica de nuevo (sale de la cola sin cambios)
                    db.task_done(self.conn, tid, "identify")
                    done += 1
                    continue
                try:
                    self.identify_track(tid)
                    self.conn.execute("UPDATE tracks SET ident_error=NULL WHERE id=? AND locked=0", (tid,))
                    db.task_done(self.conn, tid, "identify")
                except Cancelled:
                    return "detenido"      # el tema sigue en la cola tal cual
                except OfflineError as e:
                    log.warning("Sin conexión; la identificación se retomará más tarde: %s", e)
                    db.mark_retry(self.conn, tid, str(e))
                    db.task_failed(self.conn, tid, "identify", str(e), retry_in=60, max_attempts=10_000)
                    return "sin conexión"
                except ServiceError as e:
                    self.stats["errors"] += 1
                    log.warning("Tema %s: %s", tid, e)
                    if e.retry:
                        # 503, 429...: pendiente de reintento. Unos pocos reintentos automáticos
                        # espaciados; después espera a "Reintentar identificación" o a que se
                        # vuelva a analizar la carpeta.
                        db.mark_retry(self.conn, tid, str(e))
                        row = self.conn.execute("SELECT attempts FROM queue WHERE track_id=? AND task='identify'",
                                                (tid,)).fetchone()
                        attempts = row["attempts"] if row else 0
                        wait_s = max(300 * 2 ** attempts, e.retry_after or 0)
                        db.task_failed(self.conn, tid, "identify", str(e), retry_in=wait_s, max_attempts=3)
                    else:
                        db.task_failed(self.conn, tid, "identify", str(e), retry_in=None)
                except Exception as e:  # noqa: BLE001
                    self.stats["errors"] += 1
                    log.exception("Error identificando tema %s", tid)
                    db.task_failed(self.conn, tid, "identify", f"{type(e).__name__}: {e}", retry_in=None)
                done += 1
                if on_track:
                    on_track(tid)
                if on_progress:
                    on_progress(done, total)
        return "terminado"

    # -- un tema ---------------------------------------------------------------
    def _refresh_token(self):
        if not self._auto_token or time.monotonic() - self._token_read_at < 30:
            return
        from .. import discogs_account
        self._token_read_at = time.monotonic()
        self.discogs_token = discogs_account.usable_token(self.cfg)
        self.use_discogs = bool(self.discogs_token)

    def identify_track(self, track_id: int) -> str:
        self._refresh_token()
        t = db.get_track(self.conn, track_id)
        if t is None:
            return "none"
        if t["year_src"] in ("manual", "discogs_manual"):
            return "manual"
        tag_year = t["year"] if t["year_src"] == "tag" else None
        duration = t["duration"]

        if self.offline:
            raise OfflineError("modo sin conexión")

        candidates: list[dict] = []
        high: list[dict] = []

        # 2) Huella acústica
        an = db.get_analysis(self.conn, track_id)
        key = self.cfg.effective_acoustid_key
        if an is not None and an["fingerprint"] and key:
            results = acoustid.lookup(self.client, key, an["fingerprint"], an["fp_duration"] or duration or 0)
            ac = acoustid.candidates_from_results(results, ACOUSTID_MIN)
            candidates += ac
            high += [c for c in ac if c["score"] >= ACOUSTID_HIGH]

        # 3) Texto: "Artista - Título" (sin números de pista); si no da nada, la alternativa
        if not high:
            for artist, title in self.text_queries(t):
                self.conn.execute("UPDATE tracks SET last_search=? WHERE id=?",
                                  (search_text(artist, title), track_id))
                # confirmar antes de ir a la red: una transacción abierta bloquea la BD
                # para el análisis y la interfaz mientras duran los reintentos
                self.conn.commit()
                n_before = len(candidates)
                mb_high, dc = self._text_search(artist, title, duration, candidates)
                high += mb_high
                if len(candidates) > n_before:
                    break

        for c in candidates:
            c.pop("_high", None)
        candidates = _dedupe(candidates)
        db.replace_candidates(self.conn, track_id, candidates, commit=False)
        # género sugerido con los estilos de las fuentes (lo manual no se toca)
        styles: list[str] = []
        for c in sorted(candidates, key=lambda c: (0 if c in high else 1, 0 if c["source"] == "discogs" else 1)):
            for st in c.get("styles") or []:
                if st not in styles:
                    styles.append(st)
        if styles:
            genres.apply_suggestion(self.conn, self.cfg, track_id, styles, "online")

        best_high = min((c["year"] for c in high), default=None)
        if tag_year:
            warning = None
            if best_high and best_high < tag_year:
                warning = f"Online aparece una edición de {best_high}, anterior al año de la etiqueta"
            self.conn.execute("UPDATE tracks SET year_warning=? WHERE id=?", (warning, track_id))
            db.save_ident(self.conn, track_id, tag_year, "tag", "high", warning or "", commit=False)
            db.set_year_status(self.conn, track_id, "ok", commit=False)
            self.conn.commit()
            self.stats["tag"] += 1
            return "tag"
        if best_high:
            method = next(c["source"] for c in high if c["year"] == best_high)
            db.set_field(self.conn, track_id, "year", best_high, "online", commit=False)
            db.set_year_status(self.conn, track_id, "ok", commit=False)
            db.save_ident(self.conn, track_id, best_high, method, "high", commit=False)
            self.conn.commit()
            self.stats["online"] += 1
            return "online"
        if candidates:
            db.set_year_status(self.conn, track_id, "review", commit=False)
            best = review.rank(candidates)[0][1]
            db.save_ident(self.conn, track_id, best["year"], "candidates", "medium", commit=False)
            self.conn.commit()
            self.stats["review"] += 1
            return "review"
        db.set_year_status(self.conn, track_id, "unidentified", commit=False)
        db.save_ident(self.conn, track_id, None, "none", "none", commit=False)
        self.conn.commit()
        self.stats["unidentified"] += 1
        return "unidentified"

    @staticmethod
    def text_queries(t) -> list[tuple[str | None, str]]:
        """Búsquedas de texto en orden. El texto de búsqueda editado por el usuario manda."""
        if t["search_text"]:
            a, ti = split_search_text(t["search_text"])
            return [(a, ti)] if ti else []
        out = []
        if t["title"]:
            out.append((t["artist"], t["title"]))
        if t["artist_src"] in ("filename", None) or t["title_src"] in ("filename", None):
            alt = alt_query(t["filename"])
            if alt and alt not in out:
                out.append(alt)
        return out

    def _text_search(self, artist, title, duration, candidates: list) -> tuple[list, list]:
        """Discogs primero (si está conectado); MusicBrainz solo si Discogs no da una
        coincidencia segura. Así un MusicBrainz caído o saturado no impide identificar."""
        high = []
        dc = []
        if self.use_discogs:
            dc = self._discogs(artist, title, duration)
            candidates += dc
            high += [c for c in dc if c.get("_high")]
            if high:
                return high, dc
        recs = musicbrainz.search_recordings(self.client, artist, title)
        mb = [c for c in musicbrainz.candidates_from_recordings(recs)
              if same_title(c["title"], title) and (not artist or same_artist(c["artist"], artist))]
        high += [c for c in mb if self._duration_ok(c.get("duration"), duration)]
        candidates += mb
        return high, dc

    @staticmethod
    def _duration_ok(a, b) -> bool:
        return a is not None and b is not None and abs(float(a) - float(b)) <= DURATION_TOL

    def _discogs(self, artist, title, duration) -> list[dict]:
        token = self.discogs_token
        try:
            results = discogs.search(self.client, token, artist, title)
            if not results:
                # sin resultados con campos estrictos: texto libre (se comprueba igual en el tracklist)
                results = discogs.search(self.client, token, artist, title, free=True)
        except ServiceError as e:
            if e.status in (401, 403):
                # token revocado: se deja de usar Discogs y la app pedirá reconectar
                from .. import discogs_account
                log.warning("Discogs rechaza el token (HTTP %s): se deja de usar hasta reconectar", e.status)
                discogs_account.set_status(self.cfg, discogs_account.STATUS_INVALID)
                self.use_discogs = False
                self.discogs_token = ""
                return []
            raise
        cands = discogs.candidates_from_search(results)
        # Verificar la pista (título y duración) en las 3 ediciones más antiguas
        for c in sorted(cands, key=lambda c: c["year"])[:3]:
            try:
                rel = discogs.release(self.client, token, c["release_id"])
            except ServiceError:
                continue
            tr = discogs.find_track(rel, lambda tt: same_title(tt, title))
            if tr is None:
                continue
            c["title"] = tr.get("title")
            rel_artist = ", ".join(a.get("name", "") for a in rel.get("artists") or [])
            tr_artist = ", ".join(a.get("name", "") for a in tr.get("artists") or []) or rel_artist
            if artist and not same_artist(tr_artist, artist):
                continue
            c["score"] = 1.0          # pista comprobada en el tracklist (ver review.confidence)
            c["styles"] = list(rel.get("styles") or []) + list(rel.get("genres") or []) or c.get("styles")
            if self._duration_ok(discogs.parse_duration(tr.get("duration")), duration):
                c["_high"] = True
        for c in cands:
            c.pop("release_id", None)
        return cands


def _dedupe(cands: list[dict]) -> list[dict]:
    seen, out = set(), []
    for c in sorted(cands, key=lambda c: (c["year"], c["source"])):
        k = (c["year"], c["source"], c.get("release"), c.get("ext_id"))
        if k in seen:
            continue
        seen.add(k)
        out.append(c)
    return out[:40]


def choose_candidate(conn, track_id: int, candidate_id: int) -> None:
    """El usuario elige una candidata con un clic: pasa a ser año manual."""
    row = conn.execute("SELECT year FROM year_candidates WHERE id=? AND track_id=?",
                       (candidate_id, track_id)).fetchone()
    if row:
        db.set_field(conn, track_id, "year", row["year"], "manual")
