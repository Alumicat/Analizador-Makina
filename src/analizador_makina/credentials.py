"""Secretos del usuario (token de Discogs) fuera de los archivos de texto.

En Windows se guardan en el Administrador de credenciales (credenciales
genéricas de Windows, cifradas por el sistema para esa cuenta de usuario),
con la API CredWriteW / CredReadW / CredDeleteW de advapi32 vía ctypes: no
hace falta instalar nada ni permisos de administrador. Se ven en
"Panel de control → Administrador de credenciales → Credenciales de Windows"
con el nombre "AnalizadorMakina/<nombre>".

Fuera de Windows (solo desarrollo y pruebas) se usa un archivo en la carpeta
de datos con permisos 600. La aplicación para usuarios es solo Windows.
"""
from __future__ import annotations

import json
import os

from . import platform_utils

PREFIX = "AnalizadorMakina/"


def _target(name: str) -> str:
    # ANALIZADOR_CRED_PREFIX solo lo usan las pruebas, para no tocar las credenciales reales
    return os.environ.get("ANALIZADOR_CRED_PREFIX", PREFIX) + name


class CredentialError(Exception):
    pass


# ------------------------------------------------------------------- Windows
if platform_utils.IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    CRED_TYPE_GENERIC = 1
    CRED_PERSIST_LOCAL_MACHINE = 2
    ERROR_NOT_FOUND = 1168

    class _FILETIME(ctypes.Structure):
        _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

    class _CREDENTIALW(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD),
            ("Type", wintypes.DWORD),
            ("TargetName", wintypes.LPWSTR),
            ("Comment", wintypes.LPWSTR),
            ("LastWritten", _FILETIME),
            ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
            ("Persist", wintypes.DWORD),
            ("AttributeCount", wintypes.DWORD),
            ("Attributes", ctypes.c_void_p),
            ("TargetAlias", wintypes.LPWSTR),
            ("UserName", wintypes.LPWSTR),
        ]

    _PCRED = ctypes.POINTER(_CREDENTIALW)
    _advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    _CredWriteW = _advapi.CredWriteW
    _CredWriteW.argtypes = [_PCRED, wintypes.DWORD]
    _CredWriteW.restype = wintypes.BOOL
    _CredReadW = _advapi.CredReadW
    _CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(_PCRED)]
    _CredReadW.restype = wintypes.BOOL
    _CredDeleteW = _advapi.CredDeleteW
    _CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    _CredDeleteW.restype = wintypes.BOOL
    _CredFree = _advapi.CredFree
    _CredFree.argtypes = [ctypes.c_void_p]
    _CredFree.restype = None

    def _win_set(name: str, value: str) -> None:
        blob = value.encode("utf-16-le")
        buf = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
        cred = _CREDENTIALW()
        cred.Type = CRED_TYPE_GENERIC
        cred.TargetName = _target(name)
        cred.Comment = "Analizador Makina"
        cred.CredentialBlobSize = len(blob)
        cred.CredentialBlob = ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))
        cred.Persist = CRED_PERSIST_LOCAL_MACHINE
        cred.UserName = name
        if not _CredWriteW(ctypes.byref(cred), 0):
            raise CredentialError(f"No se pudo guardar en el Administrador de credenciales "
                                  f"(error {ctypes.get_last_error()})")

    def _win_get(name: str) -> str | None:
        p = _PCRED()
        if not _CredReadW(_target(name), CRED_TYPE_GENERIC, 0, ctypes.byref(p)):
            err = ctypes.get_last_error()
            if err == ERROR_NOT_FOUND:
                return None
            raise CredentialError(f"No se pudo leer del Administrador de credenciales (error {err})")
        try:
            c = p.contents
            raw = ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize)
            return raw.decode("utf-16-le")
        finally:
            _CredFree(p)

    def _win_delete(name: str) -> None:
        if not _CredDeleteW(_target(name), CRED_TYPE_GENERIC, 0):
            err = ctypes.get_last_error()
            if err != ERROR_NOT_FOUND:
                raise CredentialError(f"No se pudo borrar del Administrador de credenciales (error {err})")


# ----------------------------------------------------- otros sistemas (desarrollo)
def _dev_path() -> str:
    return os.path.join(platform_utils.data_dir(), "credenciales_desarrollo.json")


def _dev_load() -> dict:
    try:
        with open(_dev_path(), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _dev_save(d: dict) -> None:
    path = _dev_path()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(d, fh)


# ------------------------------------------------------------------- API
def backend_name() -> str:
    return "Administrador de credenciales de Windows" if platform_utils.IS_WINDOWS else "archivo de desarrollo"


def set_secret(name: str, value: str) -> None:
    if platform_utils.IS_WINDOWS:
        _win_set(name, value)
    else:
        d = _dev_load()
        d[name] = value
        _dev_save(d)


def get_secret(name: str) -> str | None:
    if platform_utils.IS_WINDOWS:
        return _win_get(name)
    return _dev_load().get(name)


def delete_secret(name: str) -> None:
    if platform_utils.IS_WINDOWS:
        _win_delete(name)
    else:
        d = _dev_load()
        if d.pop(name, None) is not None:
            _dev_save(d)
