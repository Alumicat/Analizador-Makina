"""Huella acústica Chromaprint con fpcalc (incluido) y comparación entre huellas."""
from __future__ import annotations

import base64
import json
import subprocess

import numpy as np

from . import platform_utils


class FpcalcError(Exception):
    pass


def fpcalc(path: str, length: int = 120, timeout: float = 120) -> tuple[str, float]:
    """Devuelve (huella comprimida, duración) tal como la espera AcoustID."""
    exe = platform_utils.bin_path("fpcalc")
    if not exe:
        raise FpcalcError("No se encuentra fpcalc")
    try:
        proc = subprocess.run([exe, "-json", "-length", str(length), path],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                              **platform_utils.subprocess_kwargs())
    except subprocess.TimeoutExpired as e:
        raise FpcalcError("fpcalc tardó demasiado") from e
    if proc.returncode != 0:
        raise FpcalcError(proc.stderr.decode("utf-8", "replace").strip() or "fpcalc falló")
    data = json.loads(proc.stdout.decode("utf-8", "replace"))
    return data["fingerprint"], float(data["duration"])


def _unpack(data: bytes, bits: int, count: int, offset_bits: int = 0) -> tuple[list[int], int]:
    """Lee 'count' enteros de 'bits' bits (LSB primero) desde offset_bits."""
    out = []
    pos = offset_bits
    total = len(data) * 8
    mask = (1 << bits) - 1
    for _ in range(count):
        if pos + bits > total:
            break
        byte, shift = divmod(pos, 8)
        chunk = int.from_bytes(data[byte:byte + 3], "little")
        out.append((chunk >> shift) & mask)
        pos += bits
    return out, pos


def decompress(fp: str) -> np.ndarray:
    """Huella comprimida (base64 URL) -> enteros de 32 bits (formato -raw de fpcalc)."""
    raw = base64.urlsafe_b64decode(fp + "=" * (-len(fp) % 4))
    if len(raw) < 4:
        return np.zeros(0, dtype=np.uint32)
    n = (raw[1] << 16) | (raw[2] << 8) | raw[3]
    body = raw[4:]
    # bits "normales" de 3 bits hasta haber leído n ceros (uno por subhuella)
    normal: list[int] = []
    pos = 0
    zeros = 0
    total_bits = len(body) * 8
    while zeros < n and pos + 3 <= total_bits:
        vals, pos = _unpack(body, 3, 1, pos)
        v = vals[0]
        normal.append(v)
        if v == 0:
            zeros += 1
    # los exceptional empiezan en el siguiente byte completo
    exc_start = ((pos + 7) // 8) * 8
    n_exc = sum(1 for v in normal if v == 7)
    exc, _ = _unpack(body, 5, n_exc, exc_start)
    ei = 0
    for i, v in enumerate(normal):
        if v == 7 and ei < len(exc):
            normal[i] = 7 + exc[ei]
            ei += 1
    result = np.zeros(n, dtype=np.uint32)
    idx = 0
    bit = 0
    value = 0
    for v in normal:
        if idx >= n:
            break
        if v == 0:
            result[idx] = value if idx == 0 else (value ^ int(result[idx - 1]))
            idx += 1
            bit = 0
            value = 0
        else:
            bit += v
            value |= 1 << (bit - 1)
    return result


def similarity(a: np.ndarray, b: np.ndarray, max_offset: int = 80) -> float:
    """Parecido 0-1 entre dos huellas (mejor alineamiento, bits iguales)."""
    if len(a) == 0 or len(b) == 0:
        return 0.0
    best = 0.0
    for off in range(-max_offset, max_offset + 1):
        if off >= 0:
            x, y = a[off:], b
        else:
            x, y = a, b[-off:]
        n = min(len(x), len(y))
        if n < 50:
            continue
        diff = np.bitwise_xor(x[:n], y[:n])
        bits = np.unpackbits(diff.view(np.uint8)).sum()
        best = max(best, 1.0 - bits / (32.0 * n))
    return float(best)


def match_scores(a: np.ndarray, b: np.ndarray, max_offset: int = 80) -> tuple[float, float]:
    """(parecido de bits, fracción de valores idénticos) en el mejor alineamiento.

    El parecido de bits solo puede dar alto en temas distintos pero muy
    parecidos (sintetizadores simples); la fracción de valores de 32 bits
    exactamente iguales solo es alta cuando es la misma grabación.
    """
    if len(a) == 0 or len(b) == 0:
        return 0.0, 0.0
    best_bits, best_eq = 0.0, 0.0
    for off in range(-max_offset, max_offset + 1):
        x, y = (a[off:], b) if off >= 0 else (a, b[-off:])
        n = min(len(x), len(y))
        if n < 50:
            continue
        diff = np.bitwise_xor(x[:n], y[:n])
        best_bits = max(best_bits, 1.0 - np.unpackbits(diff.view(np.uint8)).sum() / (32.0 * n))
        best_eq = max(best_eq, float(np.mean(diff == 0)))
    return float(best_bits), best_eq
