"""HTTP con límite de peticiones, reintentos con espera creciente y caché."""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time

import requests

from .. import USER_AGENT, db

log = logging.getLogger("analizador.online")


class OfflineError(Exception):
    """No hay conexión: la cola se detiene y se reintenta más tarde."""


class ServiceError(Exception):
    def __init__(self, msg, status=None, retry=True):
        super().__init__(msg)
        self.status = status
        self.retry = retry


class RateLimiter:
    """Como mucho 1 petición cada 'interval' segundos (compartido entre hilos)."""

    def __init__(self, per_second: float):
        self.interval = 1.0 / per_second
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self):
        with self._lock:
            now = time.monotonic()
            if now < self._next:
                time.sleep(self._next - now)
                now = time.monotonic()
            self._next = now + self.interval


class NoLimit:
    def wait(self):
        pass


# Límites de cada servicio (con margen)
ACOUSTID_LIMIT = RateLimiter(3.0)
MUSICBRAINZ_LIMIT = RateLimiter(1.0)
DISCOGS_LIMIT = RateLimiter(55 / 60.0)


def make_session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    s.headers["Accept"] = "application/json"
    return s


def cache_key(*parts) -> str:
    raw = json.dumps(parts, ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


class Client:
    def __init__(self, conn, session: requests.Session | None = None, sleep=time.sleep,
                 max_retries: int = 4, use_limits: bool = True):
        self.conn = conn
        self.session = session or make_session()
        self.sleep = sleep
        self.max_retries = max_retries
        self.use_limits = use_limits
        self._db_lock = threading.Lock()

    def request_json(self, method: str, url: str, *, limiter, params=None, data=None,
                     headers=None, cache: str | None = None, timeout: float = 20):
        if cache:
            with self._db_lock:
                hit = db.cache_get(self.conn, cache)
            if hit is not None:
                return hit
        delay = 2.0
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            if self.use_limits:
                limiter.wait()
            try:
                resp = self.session.request(method, url, params=params, data=data, headers=headers,
                                            timeout=timeout)
            except (requests.ConnectionError, requests.Timeout) as e:
                last_exc = e
                if attempt >= 1:
                    raise OfflineError(str(e)) from e
                self.sleep(delay)
                delay *= 2
                continue
            if resp.status_code in (429, 500, 502, 503, 504):
                last_exc = ServiceError(f"HTTP {resp.status_code}", resp.status_code)
                retry_after = resp.headers.get("Retry-After")
                wait_s = float(retry_after) if retry_after and retry_after.isdigit() else delay
                self.sleep(min(wait_s, 60))
                delay *= 2
                continue
            if resp.status_code >= 400:
                raise ServiceError(f"HTTP {resp.status_code}: {resp.text[:200]}", resp.status_code,
                                   retry=False)
            try:
                payload = resp.json()
            except ValueError as e:
                raise ServiceError("Respuesta no válida") from e
            if cache:
                with self._db_lock:
                    db.cache_put(self.conn, cache, payload)
            return payload
        raise ServiceError(f"Sin respuesta tras reintentos: {last_exc}")
