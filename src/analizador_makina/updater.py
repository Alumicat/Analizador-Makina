"""Actualizaciones desde las Releases de GitHub.

Flujo:
1. La app consulta la última Release (como mucho cada 24 h, en segundo plano; sin
   red falla en silencio). Si hay una versión mayor, la muestra con sus notas.
2. "Actualizar ahora": descarga el .zip, comprueba su SHA-256 (archivo .sha256 de
   la Release) y lo extrae a una carpeta hermana "<app>.nueva".
3. Lanza el ayudante: el .exe de la versión NUEVA, desde "<app>.nueva", con
   --aplicar-actualizacion. No depende de la carpeta que va a sustituir.
   La app se cierra.
4. El ayudante espera a que la app termine; mueve el contenido de la carpeta de
   la app a "<app>.anterior" (copia de la versión previa) y copia ahí la nueva,
   reintentando si Windows tiene archivos bloqueados. Ejecuta --selftest de la
   versión nueva: si falla, restaura la anterior. Reabre la app y deja el
   resultado en la carpeta de datos para que la app lo muestre.

Los datos del usuario (base de datos, ajustes, modelo calibrado, copias de
seguridad) están en la carpeta de datos (%APPDATA%) y el token de Discogs en el
Administrador de credenciales: actualizar no los toca.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from dataclasses import dataclass

from . import GITHUB_REPO, USER_AGENT, __version__, platform_utils

log = logging.getLogger("analizador.updater")

API_LATEST = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
CHECK_EVERY = 24 * 3600
EXE_NAME = "AnalizadorMakina.exe" if platform_utils.IS_WINDOWS else "AnalizadorMakina"
NEW_SUFFIX = ".nueva"
OLD_SUFFIX = ".anterior"
RESULT_FILE = "actualizacion_resultado.json"


class UpdateError(Exception):
    pass


# ----------------------------------------------------------------------------- versiones
def parse_version(text: str) -> tuple[int, int, int]:
    m = re.match(r"^\s*v?(\d+)\.(\d+)\.(\d+)", text or "")
    if not m:
        raise ValueError(f"Versión no válida: {text!r}")
    return int(m[1]), int(m[2]), int(m[3])


def is_newer(remote: str, local: str = __version__) -> bool:
    try:
        return parse_version(remote) > parse_version(local)
    except ValueError:
        return False


# ----------------------------------------------------------------------------- consulta
@dataclass
class ReleaseInfo:
    version: str
    notes: str
    zip_url: str
    zip_name: str
    sha_url: str | None
    size: int = 0
    page_url: str = ""


def should_check(cfg, now: float | None = None) -> bool:
    now = time.time() if now is None else now
    return bool(getattr(cfg, "check_updates", True)) and now - float(cfg.last_update_check or 0) >= CHECK_EVERY


def parse_release(data: dict) -> ReleaseInfo:
    version = (data.get("tag_name") or "").lstrip("v")
    parse_version(version)
    assets = data.get("assets") or []
    zips = [a for a in assets if a.get("name", "").lower().endswith("-windows.zip")]
    if not zips:
        raise UpdateError("La versión publicada no tiene paquete para Windows")
    z = zips[0]
    sha = next((a for a in assets if a.get("name") == z["name"] + ".sha256"), None)
    return ReleaseInfo(version=version, notes=data.get("body") or "", zip_url=z["browser_download_url"],
                       zip_name=z["name"], sha_url=sha["browser_download_url"] if sha else None,
                       size=int(z.get("size") or 0), page_url=data.get("html_url") or "")


def latest_release(session=None, timeout: float = 10) -> ReleaseInfo:
    """Lanza excepción si no hay red o la respuesta no sirve (el que llama decide si avisar)."""
    import requests

    s = session or requests.Session()
    r = s.get(API_LATEST, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
              timeout=timeout)
    if r.status_code == 404:
        raise UpdateError("No hay versiones publicadas (o el repositorio no es público)")
    r.raise_for_status()
    return parse_release(r.json())


def check(cfg, session=None, force: bool = False) -> ReleaseInfo | None:
    """Comprobación de arranque o manual. Devuelve la Release si es más nueva.
    Sin red (u otro fallo) devuelve None salvo con force=True, que relanza el error."""
    from . import config as config_mod

    if not force and not should_check(cfg):
        return None
    try:
        rel = latest_release(session)
    except Exception as e:  # noqa: BLE001
        log.info("Comprobación de actualizaciones sin éxito: %s", e)
        if force:
            raise
        return None
    cfg.last_update_check = time.time()
    config_mod.save(cfg)
    if not is_newer(rel.version):
        return None
    return rel     # "Más tarde" no la descarta: se vuelve a ofrecer en la siguiente comprobación (24 h)


# ----------------------------------------------------------------------------- descarga
def download(url: str, dest: str, progress=None, cancel=None, session=None) -> str:
    import requests

    s = session or requests.Session()
    tmp = dest + ".parcial"
    with s.get(url, headers={"User-Agent": USER_AGENT}, stream=True, timeout=30) as r:
        r.raise_for_status()
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        with open(tmp, "wb") as fh:
            for chunk in r.iter_content(1024 * 256):
                if cancel is not None and cancel():
                    raise UpdateError("Descarga cancelada")
                fh.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
    os.replace(tmp, dest)
    return dest


def sha256_of(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_sha_file(text: str) -> str:
    m = re.search(r"\b([0-9a-fA-F]{64})\b", text or "")
    if not m:
        raise UpdateError("El archivo .sha256 no contiene una huella válida")
    return m[1].lower()


def verify(path: str, expected: str) -> None:
    got = sha256_of(path)
    if got != expected.lower():
        raise UpdateError(f"La descarga está dañada o no es la publicada (SHA-256 {got[:12]}… ≠ {expected[:12]}…). "
                          "No se ha instalado nada.")


# ----------------------------------------------------------------------------- preparación
def sibling(app_dir: str, suffix: str) -> str:
    return os.path.normpath(app_dir).rstrip("\\/") + suffix


def extract(zip_path: str, app_dir: str) -> str:
    """Extrae a '<app>.nueva' y devuelve la carpeta que contiene el ejecutable."""
    target = sibling(app_dir, NEW_SUFFIX)
    if os.path.exists(target):
        shutil.rmtree(target)
    os.makedirs(target)
    root = os.path.realpath(target)
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            name = info.filename.replace("\\", "/")
            out = os.path.realpath(os.path.join(target, *[p for p in name.split("/") if p]))
            if not (out == root or out.startswith(root + os.sep)):
                raise UpdateError(f"Ruta no permitida en el paquete: {info.filename}")
            if name.endswith("/"):
                os.makedirs(out, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with z.open(info) as src, open(out, "wb") as dst:
                shutil.copyfileobj(src, dst)
    for base, _dirs, files in os.walk(target):
        if EXE_NAME in files:
            return base
    shutil.rmtree(target, ignore_errors=True)
    raise UpdateError("El paquete no contiene el programa")


def launch_helper(new_dir: str, app_dir: str, popen=subprocess.Popen) -> None:
    exe = os.path.join(new_dir, EXE_NAME)
    args = [exe, "--aplicar-actualizacion", "--destino", app_dir, "--pid", str(os.getpid())]
    kw = {}
    if platform_utils.IS_WINDOWS:
        kw["creationflags"] = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        kw["close_fds"] = True
    else:
        kw["start_new_session"] = True
    log.info("Lanzando el ayudante de actualización: %s", args)
    popen(args, cwd=new_dir, **kw)


# ----------------------------------------------------------------------------- ayudante
def wait_for_pid(pid: int, timeout: float = 60.0) -> bool:
    end = time.time() + timeout
    if platform_utils.IS_WINDOWS:
        import ctypes

        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x00100000, False, int(pid))   # SYNCHRONIZE
        if not h:
            return True
        try:
            return k32.WaitForSingleObject(h, int(timeout * 1000)) == 0
        finally:
            k32.CloseHandle(h)
    while time.time() < end:
        try:
            os.kill(int(pid), 0)
        except OSError:
            return True
        time.sleep(0.2)
    return False


def _retry(fn, what: str, attempts: int = 40, delay: float = 0.5, sleep=time.sleep):
    last = None
    for _ in range(attempts):
        try:
            return fn()
        except OSError as e:          # archivo bloqueado (antivirus, Explorador, la app cerrándose)
            last = e
            sleep(delay)
    raise UpdateError(f"No se pudo {what}: {last}")


def _move_children(src: str, dst: str, sleep=time.sleep) -> None:
    os.makedirs(dst, exist_ok=True)
    for name in os.listdir(src):
        s, d = os.path.join(src, name), os.path.join(dst, name)
        _retry(lambda s=s, d=d: shutil.move(s, d), f"mover {name}", sleep=sleep)


def _copy_children(src: str, dst: str, sleep=time.sleep) -> None:
    for name in os.listdir(src):
        s, d = os.path.join(src, name), os.path.join(dst, name)
        if os.path.isdir(s):
            _retry(lambda s=s, d=d: shutil.copytree(s, d, dirs_exist_ok=True), f"copiar {name}", sleep=sleep)
        else:
            _retry(lambda s=s, d=d: shutil.copy2(s, d), f"copiar {name}", sleep=sleep)


def _clear(path: str, sleep=time.sleep) -> None:
    for name in os.listdir(path):
        p = os.path.join(path, name)
        _retry(lambda p=p: shutil.rmtree(p) if os.path.isdir(p) else os.remove(p), f"quitar {name}", sleep=sleep)


def run_selftest(app_dir: str, timeout: float = 300) -> tuple[bool, str]:
    import tempfile

    exe = os.path.join(app_dir, EXE_NAME)
    tmp = tempfile.mkdtemp(prefix="am_update_selftest_")
    out = os.path.join(tmp, "resultado.json")
    env = dict(os.environ, ANALIZADOR_DATA_DIR=tmp, ANALIZADOR_SELFTEST_QUIET="1")
    try:
        r = subprocess.run([exe, "--selftest", "--selftest-out", out], env=env, timeout=timeout,
                           capture_output=True, **platform_utils.subprocess_kwargs())
        detail = open(out, encoding="utf-8").read() if os.path.exists(out) else (r.stdout or b"")[-2000:].decode(
            "utf-8", "replace")
        return r.returncode == 0, detail
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def apply_update(app_dir: str, new_dir: str, pid: int | None = None, selftest=run_selftest,
                 launch=None, sleep=time.sleep, result_dir: str | None = None) -> dict:
    """Sustituye el contenido de app_dir por el de new_dir. Conserva la versión previa en
    '<app>.anterior'. Si la nueva no pasa la autocomprobación, restaura la anterior.
    Devuelve (y guarda en la carpeta de datos) el resultado."""
    app_dir = os.path.normpath(app_dir)
    old_dir = sibling(app_dir, OLD_SUFFIX)
    result = {"ok": False, "rolled_back": False, "from": None, "to": None, "message": "", "time": time.time()}
    ver_new = _read_version(new_dir)
    result["to"] = ver_new
    result["from"] = _read_version(app_dir)
    try:
        if pid:
            if not wait_for_pid(pid, 60):
                raise UpdateError("la aplicación no se cerró a tiempo")
        if os.path.isdir(old_dir):
            _retry(lambda: shutil.rmtree(old_dir), "quitar la copia anterior antigua", sleep=sleep)
        # 1) la versión actual pasa entera a <app>.anterior
        _move_children(app_dir, old_dir, sleep=sleep)
        try:
            # 2) la nueva se copia a la carpeta de la app (el ayudante corre desde .nueva)
            _copy_children(new_dir, app_dir, sleep=sleep)
        except Exception:
            _clear(app_dir, sleep=sleep)
            _move_children(old_dir, app_dir, sleep=sleep)
            raise
        ok, detail = selftest(app_dir)
        if not ok:
            _clear(app_dir, sleep=sleep)
            _move_children(old_dir, app_dir, sleep=sleep)
            result.update(rolled_back=True, message="La versión nueva no pasó la autocomprobación; "
                                                    "se ha restaurado la anterior.", detail=detail[-3000:])
        else:
            result.update(ok=True, message=f"Actualizado a la versión {ver_new}.")
    except Exception as e:  # noqa: BLE001
        log.exception("Fallo al aplicar la actualización")
        result["message"] = f"No se pudo actualizar: {e}. La versión anterior sigue instalada."
    _save_result(result, result_dir)
    if launch is not None:
        launch(os.path.join(app_dir, EXE_NAME))
    return result


def _read_version(folder: str) -> str | None:
    p = os.path.join(folder, "VERSION.txt")
    try:
        with open(p, encoding="utf-8") as fh:
            return fh.read().strip() or None
    except OSError:
        return None


def _save_result(result: dict, result_dir: str | None) -> None:
    try:
        d = result_dir or platform_utils.data_dir()
        with open(os.path.join(d, RESULT_FILE), "w", encoding="utf-8") as fh:
            json.dump(result, fh, ensure_ascii=False, indent=1)
    except OSError as e:
        log.warning("No se pudo guardar el resultado de la actualización: %s", e)


def pop_result(result_dir: str | None = None) -> dict | None:
    """Lo lee la app al arrancar (y lo borra) para avisar de cómo fue."""
    p = os.path.join(result_dir or platform_utils.data_dir(), RESULT_FILE)
    try:
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    try:
        os.remove(p)
    except OSError:
        pass
    return data


def cleanup_staging(app_dir: str | None = None) -> None:
    """Al arrancar: borra '<app>.nueva' que dejó una actualización (el ayudante ya terminó)."""
    app_dir = app_dir or platform_utils.app_root()
    nd = sibling(app_dir, NEW_SUFFIX)
    if os.path.isdir(nd):
        shutil.rmtree(nd, ignore_errors=True)


def helper_main(argv: list[str]) -> int:
    """Punto de entrada del ayudante (AnalizadorMakina.exe --aplicar-actualizacion)."""
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--aplicar-actualizacion", action="store_true")
    p.add_argument("--destino", required=True)
    p.add_argument("--pid", type=int, default=0)
    a, _ = p.parse_known_args(argv)
    new_dir = platform_utils.app_root()

    def launch(exe):
        kw = {"creationflags": 0x00000008} if platform_utils.IS_WINDOWS else {"start_new_session": True}
        subprocess.Popen([exe], cwd=os.path.dirname(exe), close_fds=True, **kw)

    res = apply_update(a.destino, new_dir, a.pid, launch=launch)
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(helper_main(sys.argv[1:]))
