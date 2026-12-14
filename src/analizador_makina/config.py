"""Configuración local del usuario (config.json en su carpeta de datos).

Aquí van el token de Discogs, la clave de AcoustID propia si la hay, el umbral
de vocal, el rango de BPM y el resto de ajustes. Nunca se sube a ningún sitio.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import time
from dataclasses import asdict, dataclass, field

from . import platform_utils

DEFAULT_BPM_MIN = 120.0
DEFAULT_BPM_MAX = 250.0
DEFAULT_VOCAL_THRESHOLD = 0.5
DEFAULT_LISTENED_SECONDS = 15
DEFAULT_DOUBT_LOW = 0.35
DEFAULT_DOUBT_HIGH = 0.65
# Fragmentos analizados: posiciones (fracción del tema) y duración en segundos
# 6 ventanas de 15 s repartidas a lo largo del tema (0.2.0; antes 4 de 24 s)
DEFAULT_FRAGMENT_POSITIONS = [0.10, 0.25, 0.40, 0.55, 0.70, 0.85]
DEFAULT_FRAGMENT_SECONDS = 15.0
CONFIG_VERSION = 2

log = logging.getLogger("analizador.config")
_sleep = time.sleep


def builtin_acoustid_key() -> str:
    """Clave de aplicación de AcoustID incluida en la compilación (secreto de GitHub)."""
    try:
        from . import _build_info  # generado por la compilación, no está en git

        return (getattr(_build_info, "ACOUSTID_API_KEY", "") or "").strip()
    except ImportError:
        return os.environ.get("ACOUSTID_API_KEY", "").strip()


@dataclass
class Config:
    # El token de Discogs NO está aquí: va al Administrador de credenciales (discogs_account.py)
    discogs_user: str = ""          # nombre de usuario devuelto por Discogs (no es secreto)
    discogs_status: str = ""        # connected | invalid | unchecked | ""
    discogs_wizard_shown: bool = False
    genres: list = field(default_factory=lambda: ["Makina", "Hardtrance", "Hardcore", "Otros"])
    genre_map: dict = field(default_factory=dict)     # estilo (normalizado) -> género de la lista
    doubt_low: float = DEFAULT_DOUBT_LOW          # probabilidad de vocal entre doubt_low y doubt_high = "Dudoso"
    doubt_high: float = DEFAULT_DOUBT_HIGH
    last_update_check: float = 0.0   # última comprobación de actualizaciones (epoch)
    skipped_version: str = ""        # versión para la que se pulsó "Más tarde"
    web_search_engine: str = "google"   # buscador del botón «Web» del panel de detalle
    check_updates: bool = True       # comprobar al arrancar (máx. una vez cada 24 h)
    export_dir: str = ""             # última carpeta de destino de "Exportar selección"
    export_tags: bool = True         # casilla "Añadir la información ... como etiquetas"
    acoustid_key: str = ""          # propia del usuario; vacía = la incluida
    listened_seconds: int = DEFAULT_LISTENED_SECONDS
    vocal_threshold: float = DEFAULT_VOCAL_THRESHOLD
    bpm_min: float = DEFAULT_BPM_MIN
    bpm_max: float = DEFAULT_BPM_MAX
    workers: int = 0                # 0 = automático (núcleos - 1)
    fragment_positions: list = field(default_factory=lambda: list(DEFAULT_FRAGMENT_POSITIONS))
    fragment_seconds: float = DEFAULT_FRAGMENT_SECONDS
    online_enabled: bool = True
    first_run_done: bool = False
    volume: int = 80
    hidden_columns: list = field(default_factory=list)
    column_widths: dict = field(default_factory=dict)
    config_version: int = CONFIG_VERSION
    window_geometry: str = ""
    window_state: str = ""

    @property
    def effective_acoustid_key(self) -> str:
        return self.acoustid_key.strip() or builtin_acoustid_key()

    def reset_calibration(self) -> None:
        self.doubt_low, self.doubt_high = DEFAULT_DOUBT_LOW, DEFAULT_DOUBT_HIGH
        self.vocal_threshold = DEFAULT_VOCAL_THRESHOLD
        self.bpm_min = DEFAULT_BPM_MIN
        self.bpm_max = DEFAULT_BPM_MAX


def config_path() -> str:
    return os.path.join(platform_utils.data_dir(), "config.json")


def _read(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError("config.json no contiene un objeto")
    return data


def load() -> Config:
    """Si config.json está dañado no se pierde nada: se aparta como config.json.dañado-<fecha>
    y se usa la copia de la guarda anterior (config.json.bak) si se puede leer."""
    path = config_path()
    cfg = Config()
    if not os.path.exists(path):
        return cfg
    try:
        data = _read(path)
    except (OSError, ValueError) as e:
        keep = f"{path}.dañado-{time.strftime('%Y%m%d-%H%M%S')}"
        try:
            shutil.copy2(path, keep)
        except OSError:
            keep = "(no se pudo copiar)"
        try:
            data = _read(path + ".bak")
            log.error("No se pudo leer config.json (%s). Se usa la copia anterior; el dañado queda en %s",
                      e, keep)
        except (OSError, ValueError):
            log.error("No se pudo leer config.json (%s) ni su copia: ajustes por defecto. "
                      "El dañado queda en %s", e, keep)
            return cfg
    legacy = data.pop("discogs_token", "")
    for k, v in data.items():
        if hasattr(cfg, k) and not k.startswith("_"):
            setattr(cfg, k, v)
    if int(data.get("config_version", 1)) < 2:
        # 0.1.0 guardaba las ventanas antiguas: se pasan a las nuevas
        cfg.fragment_positions = list(DEFAULT_FRAGMENT_POSITIONS)
        cfg.fragment_seconds = DEFAULT_FRAGMENT_SECONDS
        cfg.config_version = CONFIG_VERSION
    if legacy:      # versión anterior: token en texto plano, se migra al arrancar
        cfg._legacy_discogs_token = legacy
    return cfg


def save(cfg: Config) -> None:
    """Escritura atómica. Antes de sustituir, la versión buena anterior pasa a config.json.bak.
    En Windows otro programa (antivirus, indexador) puede bloquear el archivo un momento:
    se reintenta en vez de perder la guarda."""
    path = config_path()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(asdict(cfg), fh, indent=2, ensure_ascii=False)   # asdict no incluye _legacy_*
    try:
        _read(path)
        shutil.copy2(path, path + ".bak")       # solo si la actual se puede leer
    except (OSError, ValueError):
        pass
    for attempt in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 19:
                raise
            _sleep(0.25)
