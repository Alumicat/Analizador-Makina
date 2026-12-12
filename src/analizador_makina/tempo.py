"""Estimación de BPM y plegado al rango configurado (por defecto 120-250).

1. Envolvente de ataques (flujo espectral en bandas) a 200 fotogramas/s.
2. Autocorrelación para el periodo dominante (aproximado).
3. Afinado con decimales: magnitud de la transformada de Fourier de la
   envolvente alrededor de esa frecuencia (coherencia de fase de los golpes).
4. Plegado de octava: se multiplica o divide por 2 hasta caer en el rango.

Limitación conocida: si el rango abarca más de una octava (120-250 la abarca),
el plegado solo corrige los valores que caen fuera. Un error de octava que
siga dentro del rango, o un error de 3/2, no se corrige.
"""
from __future__ import annotations

import numpy as np
from scipy.signal import stft as _stft

FPS_HOP = 80  # a 16 kHz: 200 fotogramas por segundo


def onset_envelope(y: np.ndarray, sr: int = 16000) -> tuple[np.ndarray, float]:
    hop = FPS_HOP * sr // 16000
    fps = sr / hop
    if len(y) < 2048:
        return np.zeros(1), fps
    _, _, Z = _stft(y, fs=sr, nperseg=1024, noverlap=1024 - hop, boundary=None, padded=False)
    mag = np.abs(Z)
    # 8 bandas logarítmicas, compresión logarítmica
    freqs = np.linspace(0, sr / 2, mag.shape[0])
    edges = np.geomspace(40, sr / 2, 9)
    bands = np.stack([mag[(freqs >= lo) & (freqs < hi)].sum(axis=0) for lo, hi in zip(edges[:-1], edges[1:])])
    bands = np.log1p(100.0 * bands)
    flux = np.maximum(np.diff(bands, axis=1), 0).sum(axis=0)
    # quitar la tendencia local
    k = int(fps)  # 1 s
    if len(flux) > k:
        kernel = np.ones(k) / k
        flux = flux - np.convolve(flux, kernel, mode="same")
    flux = np.maximum(flux, 0)
    return flux.astype(np.float64), fps


def _acf(env: np.ndarray) -> np.ndarray:
    env = env - env.mean()
    n = len(env)
    f = np.fft.rfft(env, n=2 * n)
    ac = np.fft.irfft(f * np.conj(f))[:n]
    return ac / (ac[0] + 1e-12)


def _fourier_mag(env: np.ndarray, fps: float, bpm: np.ndarray) -> np.ndarray:
    t = np.arange(len(env)) / fps
    e = env - env.mean()
    freqs = bpm / 60.0
    basis = np.exp(-2j * np.pi * np.outer(freqs, t))
    return np.abs(basis @ e) / (np.sum(np.abs(e)) + 1e-12)


def estimate_tempo(segments: list[np.ndarray], sr: int = 16000,
                   lo: float = 60.0, hi: float = 320.0) -> tuple[float | None, float]:
    """BPM sin plegar y una confianza 0-1. None si no hay ritmo detectable."""
    envs = []
    for y in segments:
        env, fps = onset_envelope(y, sr)
        if len(env) > fps * 4 and env.std() > 0:
            envs.append(env)
    if not envs:
        return None, 0.0
    fps = sr / (FPS_HOP * sr // 16000)
    # autocorrelación media (ponderada por fuerza rítmica)
    max_lag = int(fps * 60.0 / lo) + 2
    min_lag = int(fps * 60.0 / hi)
    acc = np.zeros(max_lag + 1)
    total = 0.0
    for env in envs:
        ac = _acf(env)
        if len(ac) <= max_lag:
            ac = np.pad(ac, (0, max_lag + 1 - len(ac)))
        ac = ac[: max_lag + 1]
        w = max(ac[min_lag:].max(), 1e-3)
        acc += w * ac
        total += w
    acc /= total
    lags = np.arange(min_lag, max_lag + 1)
    # refuerzo con los múltiplos del periodo (compás): ayuda contra errores de 3/2
    score = acc[lags].copy()
    for mult, wt in ((2, 0.5), (4, 0.25)):
        idx = lags * mult
        ok = idx <= max_lag
        score[ok] += wt * acc[idx[ok]]
    best = int(lags[int(np.argmax(score))])
    # interpolación parabólica
    if 1 <= best < max_lag:
        a, b, c = acc[best - 1], acc[best], acc[best + 1]
        denom = a - 2 * b + c
        off = 0.5 * (a - c) / denom if abs(denom) > 1e-12 else 0.0
    else:
        off = 0.0
    bpm0 = 60.0 * fps / (best + off)
    # afinado fino con Fourier (±3 %, paso 0,02 BPM), sumando magnitudes por fragmento
    grid = np.arange(bpm0 * 0.97, bpm0 * 1.03, 0.02)
    mag = np.zeros(len(grid))
    for env in envs:
        mag += _fourier_mag(env, fps, grid)
    bpm = float(grid[int(np.argmax(mag))])
    confidence = float(np.clip(acc[best] / 0.5, 0.0, 1.0))
    return bpm, confidence


def fold_bpm(bpm: float | None, lo: float = 120.0, hi: float = 250.0) -> float | None:
    """Pliega por octavas al rango [lo, hi].

    Si el rango es más estrecho que una octava y ninguna octava cae dentro, se
    elige la más cercana.
    """
    if bpm is None or bpm <= 0:
        return None
    b = float(bpm)
    while b < lo:
        b *= 2.0
    while b > hi:
        b /= 2.0
    if b < lo:  # rango menor que una octava
        b = b if (lo - b) <= (b * 2 - hi) else b * 2
    return round(b, 2)
