"""Cuenta de Discogs del usuario: token personal, guardado seguro y validación.

- Solo token personal de cada usuario. No hay clave de aplicación embebida ni OAuth.
- El token vive en el Administrador de credenciales de Windows (credentials.py),
  nunca en config.json. Una versión anterior lo guardaba en config.json: se
  migra y se borra de ahí al arrancar.
- El token nunca se escribe en el registro de errores.
"""
from __future__ import annotations

import logging
import re

from . import config as config_mod, credentials

log = logging.getLogger("analizador.discogs")

SECRET_NAME = "discogs_token"
# Los tokens personales de Discogs son una cadena de letras y números (40 en los
# que conocemos). Margen amplio para no rechazar uno válido; la validación real
# es la consulta de identidad.
_TOKEN_RE = re.compile(r"[A-Za-z0-9]{30,64}")

STATUS_CONNECTED = "connected"
STATUS_INVALID = "invalid"        # Discogs rechazó el token (401/403)
STATUS_UNCHECKED = "unchecked"    # guardado pero sin poder comprobar (sin conexión)
STATUS_NONE = ""


def looks_like_token(text: str | None) -> bool:
    return bool(text) and _TOKEN_RE.fullmatch(text.strip()) is not None


def get_token() -> str:
    try:
        return credentials.get_secret(SECRET_NAME) or ""
    except credentials.CredentialError as e:
        log.warning("%s", e)
        return ""


def save_token(cfg: config_mod.Config, token: str, username: str | None, status: str) -> None:
    credentials.set_secret(SECRET_NAME, token.strip())
    cfg.discogs_user = username or ""
    cfg.discogs_status = status
    config_mod.save(cfg)


def forget(cfg: config_mod.Config) -> None:
    credentials.delete_secret(SECRET_NAME)
    cfg.discogs_user = ""
    cfg.discogs_status = STATUS_NONE
    config_mod.save(cfg)


def set_status(cfg: config_mod.Config, status: str, username: str | None = None) -> None:
    cfg.discogs_status = status
    if username is not None:
        cfg.discogs_user = username
    config_mod.save(cfg)


def migrate_plaintext(cfg: config_mod.Config) -> bool:
    """Mueve un token antiguo de config.json al almacén seguro. True si había."""
    legacy = getattr(cfg, "_legacy_discogs_token", "")
    if not legacy:
        return False
    try:
        if not get_token():
            credentials.set_secret(SECRET_NAME, legacy.strip())
            cfg.discogs_status = cfg.discogs_status or STATUS_UNCHECKED
    except credentials.CredentialError as e:
        log.warning("No se pudo migrar el token de Discogs: %s", e)
        return False
    cfg._legacy_discogs_token = ""
    config_mod.save(cfg)          # se reescribe config.json ya sin el token
    return True


def usable_token(cfg: config_mod.Config) -> str:
    """Token para consultar: vacío si no hay o si Discogs lo rechazó."""
    if cfg.discogs_status == STATUS_INVALID:
        return ""
    return get_token()


def status_text(cfg: config_mod.Config) -> str:
    if not get_token():
        return "Discogs: sin conectar (opcional)"
    if cfg.discogs_status == STATUS_CONNECTED:
        return f"Discogs: conectado como {cfg.discogs_user}" if cfg.discogs_user else "Discogs: conectado"
    if cfg.discogs_status == STATUS_INVALID:
        return "Discogs: el token ya no funciona, hay que reconectar"
    return "Discogs: token guardado, sin comprobar todavía"
