"""Todo lo específico del sistema operativo vive aquí.

Explorador de Windows, carpeta %APPDATA%, prioridad baja de procesos, ocultar
ventanas de consola de los subprocesos y rutas de los binarios incluidos.
El resto del código no debe preguntar por el sistema operativo.
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import webbrowser

from . import APP_DIR_NAME

IS_WINDOWS = sys.platform.startswith("win")

# Constantes de la API de Windows
_BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
_CREATE_NO_WINDOW = 0x08000000


def data_dir() -> str:
    """Carpeta de datos del usuario (base de datos, configuración, registro).

    Windows: %APPDATA%\\AnalizadorMakina. Otros: ~/.local/share/AnalizadorMakina.
    La variable ANALIZADOR_DATA_DIR la sustituye (pruebas, modo portátil).
    """
    override = os.environ.get("ANALIZADOR_DATA_DIR")
    if override:
        path = override
    elif IS_WINDOWS:
        base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
        path = os.path.join(base, APP_DIR_NAME)
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
        path = os.path.join(base, APP_DIR_NAME)
    os.makedirs(path, exist_ok=True)
    return path


def app_root() -> str:
    """Carpeta del programa: la del .exe empaquetado o la raíz del repositorio."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def resource_path(*parts: str) -> str:
    """Ruta a un recurso del paquete (modelos, iconos), empaquetado o no."""
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
        return os.path.join(base, "analizador_makina", *parts)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), *parts)


def bin_path(name: str) -> str | None:
    """Busca un binario incluido (bin/ffmpeg.exe, bin/fpcalc.exe) o en el PATH."""
    exe = name + (".exe" if IS_WINDOWS else "")
    candidates = [
        os.path.join(app_root(), "bin", exe),
        os.path.join(getattr(sys, "_MEIPASS", app_root()), "bin", exe),
    ]
    env = os.environ.get(f"ANALIZADOR_{name.upper()}")
    if env:
        candidates.insert(0, env)
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return shutil.which(exe) or shutil.which(name)


def subprocess_kwargs() -> dict:
    """Argumentos para que los subprocesos no abran ventanas de consola en Windows."""
    if not IS_WINDOWS:
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    return {"creationflags": _CREATE_NO_WINDOW, "startupinfo": si}


def set_low_priority() -> None:
    """Baja la prioridad del proceso actual (y la heredan sus subprocesos)."""
    try:
        if IS_WINDOWS:
            import ctypes

            k32 = ctypes.windll.kernel32
            k32.SetPriorityClass(k32.GetCurrentProcess(), _BELOW_NORMAL_PRIORITY_CLASS)
        else:
            os.nice(10)
    except Exception:  # noqa: BLE001 - no es crítico
        pass


def explorer_select_command(path: str) -> list[str] | str:
    """Comando para abrir el gestor de archivos con el archivo seleccionado."""
    if IS_WINDOWS:
        # explorer necesita exactamente: /select,"ruta"
        return f'explorer /select,"{os.path.normpath(path)}"'
    if sys.platform == "darwin":
        return ["open", "-R", path]
    return ["xdg-open", os.path.dirname(path)]


def open_in_explorer(path: str, runner=subprocess.Popen) -> bool:
    """Abre el Explorador con el archivo seleccionado. False si el archivo no existe."""
    if not os.path.exists(path):
        return False
    cmd = explorer_select_command(path)
    runner(cmd)
    return True


def open_folder(path: str, runner=subprocess.Popen) -> bool:
    if not os.path.isdir(path):
        return False
    if IS_WINDOWS:
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        runner(["open", path])
    else:
        runner(["xdg-open", path])
    return True


def open_url(url: str) -> None:
    webbrowser.open(url)


def system_description() -> str:
    return f"{platform.system()} {platform.release()} ({platform.version()}) - {platform.machine()} - Python {platform.python_version()}"


def cpu_workers(requested: int = 0) -> int:
    """Número de procesos de análisis: deja libre al menos un núcleo."""
    n = os.cpu_count() or 2
    auto = max(1, n - 1)
    if requested and requested > 0:
        return max(1, min(requested, auto))
    return auto
