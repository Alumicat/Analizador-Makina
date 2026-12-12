"""Tonalidad por perfiles de Krumhansl-Kessler sobre el croma, en notación Camelot.

Limitación: con kicks distorsionados (hardcore) el croma se ensucia y la
tonalidad es poco fiable. Por eso es editable y se guarda su confianza.
"""
from __future__ import annotations

import numpy as np
from scipy.signal import stft as _stft

KK_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
KK_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])

PITCH_EN = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
PITCH_ES = ["Do", "Do#", "Re", "Mib", "Mi", "Fa", "Fa#", "Sol", "Lab", "La", "Sib", "Si"]

# Camelot: número por tónica (índice de PITCH_EN)
CAMELOT_MAJOR = {0: 8, 7: 9, 2: 10, 9: 11, 4: 12, 11: 1, 6: 2, 1: 3, 8: 4, 3: 5, 10: 6, 5: 7}
CAMELOT_MINOR = {9: 8, 4: 9, 11: 10, 6: 11, 1: 12, 8: 1, 3: 2, 10: 3, 5: 4, 0: 5, 7: 6, 2: 7}
_CAMELOT_TO_KEY = {f"{n}B": (p, "major") for p, n in CAMELOT_MAJOR.items()}
_CAMELOT_TO_KEY.update({f"{n}A": (p, "minor") for p, n in CAMELOT_MINOR.items()})
ALL_CAMELOT = [f"{n}{m}" for n in range(1, 13) for m in ("A", "B")]


def to_camelot(tonic: int, mode: str) -> str:
    return f"{(CAMELOT_MAJOR if mode == 'major' else CAMELOT_MINOR)[tonic]}{'B' if mode == 'major' else 'A'}"


def camelot_name(code: str | None) -> str:
    """'8A' -> 'La menor (Am)'."""
    if not code:
        return ""
    k = _CAMELOT_TO_KEY.get(code.strip().upper())
    if not k:
        return ""
    tonic, mode = k
    return f"{PITCH_ES[tonic]} {'mayor' if mode == 'major' else 'menor'} ({PITCH_EN[tonic]}{'' if mode == 'major' else 'm'})"


def parse_key(text: str | None) -> str | None:
    """Acepta '8A', 'Am', 'A minor', 'La menor', 'F#m', 'Dbmaj'... y devuelve Camelot."""
    if not text:
        return None
    t = text.strip()
    up = t.upper()
    if up in _CAMELOT_TO_KEY:
        return up
    import re

    low = t.lower().replace("♯", "#").replace("♭", "b")
    es = {"do": 0, "re": 2, "mi": 4, "fa": 5, "sol": 7, "la": 9, "si": 11}
    m = re.fullmatch(r"(do|re|mi|fa|sol|la|si)\s*(#|b)?\s*(mayor|menor|m)?", low)
    if m:
        tonic = (es[m.group(1)] + (1 if m.group(2) == "#" else -1 if m.group(2) == "b" else 0)) % 12
        mode = "minor" if m.group(3) in ("menor", "m") else "major"
        return to_camelot(tonic, mode)
    m = re.fullmatch(r"([a-g])\s*(#|b)?\s*(m|min|minor|maj|major|mayor|menor)?", low)
    if m:
        base = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}[m.group(1)]
        tonic = (base + (1 if m.group(2) == "#" else -1 if m.group(2) == "b" else 0)) % 12
        mode = "minor" if m.group(3) in ("m", "min", "minor", "menor") else "major"
        return to_camelot(tonic, mode)
    return None


def chroma(y: np.ndarray, sr: int = 16000) -> np.ndarray:
    """Croma medio (12 valores) entre 80 Hz y 2,5 kHz."""
    if len(y) < 8192:
        return np.zeros(12)
    f, _, Z = _stft(y, fs=sr, nperseg=8192, noverlap=8192 - 4096, boundary=None, padded=False)
    mag = np.abs(Z)
    sel = (f >= 80) & (f <= 2500)
    f, mag = f[sel], mag[sel]
    midi = 69 + 12 * np.log2(f / 440.0)
    nearest = np.round(midi)
    dev = midi - nearest
    weight = np.exp(-0.5 * (dev / 0.2) ** 2)  # solo cerca del centro del semitono
    pcs = (nearest.astype(int) % 12)
    spec = np.log1p(100.0 * mag) * weight[:, None]
    frames = np.zeros((12, spec.shape[1]))
    for pc in range(12):
        frames[pc] = spec[pcs == pc].sum(axis=0)
    norms = frames.max(axis=0)
    frames = frames[:, norms > 1e-9] / norms[norms > 1e-9]
    return frames.mean(axis=1) if frames.size else np.zeros(12)


def estimate_key(segments: list[np.ndarray], sr: int = 16000) -> tuple[str | None, float]:
    """Devuelve (Camelot, confianza 0-1)."""
    cs = [chroma(y, sr) for y in segments]
    cs = [c for c in cs if c.any()]
    if not cs:
        return None, 0.0
    c = np.mean(cs, axis=0)
    if c.std() < 1e-9:
        return None, 0.0
    scores = []
    for tonic in range(12):
        for mode, prof in (("major", KK_MAJOR), ("minor", KK_MINOR)):
            r = np.corrcoef(c, np.roll(prof, tonic))[0, 1]
            scores.append((r, tonic, mode))
    scores.sort(reverse=True)
    best, second = scores[0], scores[1]
    conf = float(np.clip((best[0] - second[0]) * 5 + max(best[0], 0) * 0.5, 0, 1))
    return to_camelot(best[1], best[2]), conf
