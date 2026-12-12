"""Decodificación con ffmpeg (incluido en el paquete). Solo lee los archivos."""
from __future__ import annotations

import json
import subprocess

import numpy as np

from . import platform_utils


class AudioError(Exception):
    pass


def ffmpeg_path() -> str:
    p = platform_utils.bin_path("ffmpeg")
    if not p:
        raise AudioError("No se encuentra ffmpeg")
    return p


def decode_segment(path: str, start: float, duration: float, sr: int = 16000,
                   timeout: float = 120) -> np.ndarray:
    """Decodifica [start, start+duration) a mono float32 en sr Hz."""
    cmd = [ffmpeg_path(), "-nostdin", "-hide_banner", "-v", "error",
           "-ss", f"{max(start, 0):.3f}", "-t", f"{duration:.3f}", "-i", path,
           "-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "pipe:1"]
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=timeout, **platform_utils.subprocess_kwargs())
    except subprocess.TimeoutExpired as e:
        raise AudioError("ffmpeg tardó demasiado") from e
    if proc.returncode != 0:
        msg = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise AudioError(msg[-1] if msg else f"ffmpeg devolvió {proc.returncode}")
    return np.frombuffer(proc.stdout, dtype=np.float32).copy()


def probe_duration(path: str) -> float | None:
    """Duración con ffprobe si las etiquetas no la dieron."""
    probe = platform_utils.bin_path("ffprobe")
    if not probe:
        return None
    try:
        proc = subprocess.run([probe, "-v", "error", "-show_entries", "format=duration",
                               "-of", "json", path], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=60, **platform_utils.subprocess_kwargs())
        return float(json.loads(proc.stdout)["format"]["duration"])
    except Exception:  # noqa: BLE001
        return None


def fragment_starts(duration: float, positions: list[float], seconds: float) -> list[tuple[float, float]]:
    """Fragmentos (inicio, duración) centrados en las posiciones dadas."""
    if duration <= 0:
        return [(0.0, seconds)]
    if duration <= seconds * 1.5:
        return [(0.0, duration)]
    out = []
    for p in positions:
        s = min(max(duration * p - seconds / 2, 0.0), duration - seconds)
        out.append((s, seconds))
    return out
