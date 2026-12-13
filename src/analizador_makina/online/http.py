"""HTTP con límite de peticiones, reintentos con espera creciente y caché."""
from __future__ import annotations

import email.utils
import hashlib
import json
import logging
import random
import threading
import time
from urllib.parse import urlsplit

import requests

from .. import USER_AGENT, db

log = logging.getLogger("analizador.online")


class OfflineError(Exception):
    """No hay conexión: la cola se detiene y se reintenta más tarde."""


class ServiceError(Exception):
    """Fallo de un servicio. 'retry': merece reintentarse más tarde (5xx, 429, límite).
    'host' y 'status' van siempre en el mensaje para saber qué servicio falló."""

    def __init__(self, msg, status=None, retry=True, host: str | None = None, retry_after: float | None = None):
        super().__init__(msg)
        self.status = status
        self.retry = retry
        self.host = host
        self.retry_after = retry_after


SERVICE_NAMES = {"api.acoustid.org": "AcoustID", "musicbrainz.org": "MusicBrainz", "api.discogs.com": "Discogs"}


def service_name(host: str | None) -> str:
    if not host:
        return "servicio"
    return f"{SERVICE_NAMES.get(host, host)} ({host})"


def parse_retry_after(value: str | None) -> float | None:
    """Retry-After en segundos o como fecha HTTP."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        dt = email.utils.parsedate_to_datetime(value)
        return max(0.0, dt.timestamp() - time.time())
    except (TypeError, ValueError):
        return None


class Cancelled(Exception):
    """El usuario canceló mientras se esperaba a un servicio: el tema no se toca."""


class RateLimiter:
    """Como mucho 1 petición cada 'interval' segundos (compartido entre hilos y
    entre clientes del mismo proceso). Cuenta TODAS las peticiones, reintentos
    incluidos. 'pause(s)' retrasa la siguiente (p. ej. por un Retry-After).
    'rest(s)' es el descanso tras rendirse: solo lo respeta la cola en segundo
    plano (honor_rest), no las consultas que lanza el usuario a mano.
    La espera se hace a trozos y sin el candado: se puede cancelar."""

    SLICE = 0.25

    def __init__(self, per_second: float, margin: float = 0.0):
        self.interval = 1.0 / per_second + margin
        self._lock = threading.Lock()
        self._next = 0.0
        self._rest_until = 0.0
        self.count = 0

    def wait(self, should_stop=None, honor_rest: bool = True, on_delay=None) -> bool:
        """Espera su turno. False si should_stop() se cumple antes. on_delay(s) se
        llama una vez si toca esperar más de 1 s."""
        warned = False
        while True:
            with self._lock:
                now = time.monotonic()
                target = max(self._next, self._rest_until) if honor_rest else self._next
                if now >= target:
                    self._next = now + self.interval
                    self.count += 1
                    return True
            if on_delay and not warned and target - now > 1:
                on_delay(target - now)
                warned = True
            if should_stop is None:
                time.sleep(target - now)        # nada que cancelar: una sola espera
                continue
            if should_stop():
                return False
            time.sleep(min(self.SLICE, target - now))

    def pause(self, seconds: float):
        with self._lock:
            self._next = max(self._next, time.monotonic() + seconds)

    def rest(self, seconds: float):
        with self._lock:
            self._rest_until = max(self._rest_until, time.monotonic() + seconds)


# Límites de cada servicio. Margen pequeño porque el servidor mide la llegada de
# las peticiones y la red añade variación: así nunca se supera el límite.
ACOUSTID_LIMIT = RateLimiter(3.0, margin=0.03)      # 3/s
MUSICBRAINZ_LIMIT = RateLimiter(1.0, margin=0.1)    # 1/s
DISCOGS_LIMIT = RateLimiter(55 / 60.0)              # ~60/min autenticado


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
                 max_retries: int = 4, use_limits: bool = True, backoff: float = 2.0,
                 giveup_pause: float = 60.0, interactive: bool = False, should_stop=None, on_wait=None):
        self.conn = conn
        self.session = session or make_session()
        self.sleep = sleep
        self.max_retries = max_retries
        self.use_limits = use_limits
        # Tras 429/5xx: espera creciente (backoff, x2 en cada intento); Retry-After es
        # solo el mínimo. Si se agotan los intentos el servicio descansa giveup_pause s.
        self.backoff = backoff
        self.giveup_pause = giveup_pause
        # interactive: consultas que lanza el usuario a mano; ni ponen ni respetan el descanso
        self.interactive = interactive
        self.should_stop = should_stop          # cancelar mientras se espera
        self.on_wait = on_wait                  # on_wait(servicio, segundos): avisar de la espera
        self._db_lock = threading.Lock()

    def request_json(self, method: str, url: str, *, limiter, params=None, data=None,
                     headers=None, cache: str | None = None, timeout: float = 20):
        if cache:
            with self._db_lock:
                hit = db.cache_get(self.conn, cache)
            if hit is not None:
                return hit
        host = urlsplit(url).hostname
        name = service_name(host)
        delay = 2.0              # solo para los cortes de red
        backoff = self.backoff   # para 429/5xx
        last_status = None
        for attempt in range(self.max_retries + 1):
            if self.use_limits:
                on_delay = (lambda s: self.on_wait(name, s)) if self.on_wait else None
                if not limiter.wait(should_stop=self.should_stop, honor_rest=not self.interactive,
                                    on_delay=on_delay):
                    raise Cancelled(f"{name}: cancelado mientras se esperaba")
            try:
                resp = self.session.request(method, url, params=params, data=data, headers=headers,
                                            timeout=timeout)
            except (requests.ConnectionError, requests.Timeout) as e:
                log.warning("%s: sin respuesta de red (intento %d): %s", name, attempt + 1, type(e).__name__)
                if attempt >= 1:
                    raise OfflineError(f"{name}: sin conexión ({type(e).__name__})") from e
                self.sleep(delay)
                delay *= 2
                continue
            status = resp.status_code
            if status in (429, 500, 502, 503, 504):
                last_status = status
                retry_after = parse_retry_after(resp.headers.get("Retry-After"))
                log.warning("%s: HTTP %d (intento %d de %d)%s", name, status, attempt + 1, self.max_retries + 1,
                            f", Retry-After {retry_after:.0f} s" if retry_after is not None else "")
                if retry_after is not None and retry_after > 60:
                    # el servicio pide esperar mucho: se deja para más tarde sin insistir
                    raise ServiceError(f"{name}: HTTP {status}, pide esperar {retry_after:.0f} s", status,
                                       host=host, retry_after=retry_after)
                if attempt >= self.max_retries:
                    break        # último intento: no se espera para nada
                if retry_after is not None:
                    wait_s = max(retry_after, backoff)
                else:
                    wait_s = backoff * (1 + random.random() * 0.25)
                if self.use_limits:
                    limiter.pause(wait_s)
                else:
                    self.sleep(wait_s)
                backoff *= 2
                continue
            if status >= 400:
                raise ServiceError(f"{name}: HTTP {status}: {resp.text[:200]}", status, retry=False, host=host)
            try:
                payload = resp.json()
            except ValueError as e:
                raise ServiceError(f"{name}: respuesta no válida", status, host=host) from e
            if cache:
                with self._db_lock:
                    db.cache_put(self.conn, cache, payload)
            return payload
        if self.use_limits and not self.interactive and self.giveup_pause > 0:
            # el servicio sigue rechazando: se deja descansar antes de la siguiente petición
            limiter.rest(self.giveup_pause)
            log.warning("%s: sin respuesta válida; pausa de %.0f s antes de seguir", name, self.giveup_pause)
        raise ServiceError(f"{name}: HTTP {last_status} tras {self.max_retries + 1} intentos", last_status, host=host)
