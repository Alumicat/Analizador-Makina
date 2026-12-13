"""Registro de errores y botón "Copiar informe de errores"."""
from __future__ import annotations

import logging
import os
import sys
import traceback
from logging.handlers import RotatingFileHandler

from . import __version__, platform_utils

LOG_NAME = "analizador.log"
_configured = False


def log_path() -> str:
    return os.path.join(platform_utils.data_dir(), LOG_NAME)


def setup() -> logging.Logger:
    global _configured
    logger = logging.getLogger("analizador")
    if _configured:
        return logger
    logger.setLevel(logging.INFO)
    handler = RotatingFileHandler(log_path(), maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
    logger.addHandler(handler)

    def hook(exc_type, exc, tb):
        logger.error("Error no controlado:\n%s", "".join(traceback.format_exception(exc_type, exc, tb)))
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = hook
    _configured = True
    return logger


def build_report(max_lines: int = 80, extra: dict | None = None) -> str:
    """Versión, sistema y últimos avisos/errores, listo para pegar."""
    lines = [
        f"Ordena tu música (Analizador Makina) {__version__}",
        f"Sistema: {platform_utils.system_description()}",
        f"Ejecutable empaquetado: {'sí' if getattr(sys, 'frozen', False) else 'no'}",
        f"ffmpeg: {platform_utils.bin_path('ffmpeg') or 'NO ENCONTRADO'}",
        f"fpcalc: {platform_utils.bin_path('fpcalc') or 'NO ENCONTRADO'}",
    ]
    for k, v in (extra or {}).items():
        lines.append(f"{k}: {v}")
    lines.append("--- Últimos avisos y errores ---")
    tail: list[str] = []
    try:
        with open(log_path(), encoding="utf-8", errors="replace") as fh:
            blocks, cur = [], []
            for line in fh:
                if line[:4].isdigit() and cur:
                    blocks.append(cur)
                    cur = []
                cur.append(line.rstrip("\n"))
            if cur:
                blocks.append(cur)
        for b in blocks:
            if " WARNING " in b[0] or " ERROR " in b[0]:
                tail.extend(b)
    except OSError:
        tail = ["(sin registro todavía)"]
    lines.extend(tail[-max_lines:] or ["(ningún error registrado)"])
    return "\n".join(lines)
