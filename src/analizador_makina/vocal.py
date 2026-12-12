"""Detección de voz: YAMNet (ONNX) + clasificador logístico entrenable.

YAMNet da, cada 0,48 s, la probabilidad de 521 clases de AudioSet. De ahí se
sacan unas pocas características que separan "vocal" (frases cantadas, rapeadas
o habladas) de "melodía" (como mucho un grito o una palabra suelta): sobre todo
la duración de los tramos seguidos con voz. Un clasificador logístico pequeño
convierte esas características en una probabilidad de "vocal".

El clasificador se puede reentrenar con temas de referencia (calibración). Con
pocos ejemplos el entrenamiento se regulariza hacia el modelo anterior, para
no sobreajustar.
"""
from __future__ import annotations

import csv
import json
import math
import os
from dataclasses import dataclass, field

import numpy as np

SR = 16000
PATCH_HOP_S = 0.48

# --- Frontend log-mel idéntico al de YAMNet (tf.signal) ---------------------

_WIN = 400      # 25 ms
_HOP = 160      # 10 ms
_NFFT = 512
_MEL_BANDS = 64
_PATCH_FRAMES = 96
_PATCH_HOP = 48


def _hz_to_mel(f):
    return 1127.0 * np.log1p(np.asarray(f, dtype=np.float64) / 700.0)


def _mel_matrix() -> np.ndarray:
    n_bins = _NFFT // 2 + 1
    lin = np.linspace(0.0, SR / 2.0, n_bins)[1:]
    spec_mel = _hz_to_mel(lin)[:, None]
    edges = np.linspace(_hz_to_mel(125.0), _hz_to_mel(7500.0), _MEL_BANDS + 2)
    lower, center, upper = edges[:-2], edges[1:-1], edges[2:]
    lo = (spec_mel - lower) / (center - lower)
    up = (upper - spec_mel) / (upper - center)
    m = np.maximum(0.0, np.minimum(lo, up))
    return np.vstack([np.zeros((1, _MEL_BANDS)), m]).astype(np.float32)


_MEL = _mel_matrix()
_HANN = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(_WIN) / _WIN)).astype(np.float32)


def pad_waveform(y: np.ndarray) -> np.ndarray:
    min_n = int((0.96 + 0.025 - 0.010) * SR)
    n = len(y)
    pad = max(0, min_n - n)
    n = max(n, min_n)
    hop = int(PATCH_HOP_S * SR)
    hops = math.ceil((n - min_n) / hop)
    pad += hop * hops - (n - min_n)
    return np.pad(y.astype(np.float32), (0, pad))


def log_mel_patches(y: np.ndarray) -> np.ndarray:
    """Onda mono a 16 kHz -> parches [N, 96, 64] como en YAMNet."""
    y = pad_waveform(y)
    n_frames = 1 + (len(y) - _WIN) // _HOP
    idx = np.arange(_WIN)[None, :] + _HOP * np.arange(n_frames)[:, None]
    frames = y[idx] * _HANN
    mag = np.abs(np.fft.rfft(frames, n=_NFFT, axis=1)).astype(np.float32)
    logmel = np.log(mag @ _MEL + 0.001)
    n_patches = 1 + (len(logmel) - _PATCH_FRAMES) // _PATCH_HOP
    if n_patches <= 0:
        return np.zeros((0, _PATCH_FRAMES, _MEL_BANDS), np.float32)
    pidx = np.arange(_PATCH_FRAMES)[None, :] + _PATCH_HOP * np.arange(n_patches)[:, None]
    return logmel[pidx].astype(np.float32)


# --- Clases de AudioSet relacionadas con la voz -----------------------------

SPEECH_CLASSES = ["Speech", "Child speech, kid speaking", "Conversation",
                  "Narration, monologue"]
SINGING_CLASSES = ["Singing", "Choir", "Chant", "Child singing",
                   "Synthetic singing", "Vocal music", "A capella"]
RAP_CLASSES = ["Rapping"]


def load_class_names(path: str) -> list[str]:
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.reader(fh)
        next(reader)
        return [row[2] for row in reader]


class Yamnet:
    """Ejecuta YAMNet en ONNX Runtime (un hilo: el paralelismo va por procesos)."""

    def __init__(self, model_path: str, class_map_path: str, threads: int = 1):
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        opts.inter_op_num_threads = 1
        self.session = ort.InferenceSession(model_path, sess_options=opts,
                                            providers=["CPUExecutionProvider"])
        names = load_class_names(class_map_path)
        self.idx_speech = [names.index(n) for n in SPEECH_CLASSES if n in names]
        self.idx_sing = [names.index(n) for n in SINGING_CLASSES if n in names]
        self.idx_rap = [names.index(n) for n in RAP_CLASSES if n in names]

    def run(self, y16k: np.ndarray, batch: int = 64):
        patches = log_mel_patches(y16k)
        if len(patches) == 0:
            return np.zeros((0, 521), np.float32), np.zeros((0, 1024), np.float32)
        scores, embs = [], []
        for i in range(0, len(patches), batch):
            s, e = self.session.run(None, {"patches": patches[i:i + batch]})
            scores.append(s)
            embs.append(e)
        return np.concatenate(scores), np.concatenate(embs)

    def voice_tracks(self, scores: np.ndarray) -> dict[str, np.ndarray]:
        sp = scores[:, self.idx_speech].max(axis=1) if self.idx_speech else np.zeros(len(scores))
        si = scores[:, self.idx_sing].max(axis=1) if self.idx_sing else np.zeros(len(scores))
        ra = scores[:, self.idx_rap].max(axis=1) if self.idx_rap else np.zeros(len(scores))
        return {"speech": sp, "sing": si, "rap": ra}


# --- Características por tema ------------------------------------------------

FEATURE_NAMES = ["frac30", "frac50", "mean", "p90", "longest_run",
                 "runs_per_min", "sing", "speech", "rap"]


def _runs(mask: np.ndarray) -> list[int]:
    runs, cur = [], 0
    for m in mask:
        if m:
            cur += 1
        elif cur:
            runs.append(cur)
            cur = 0
    if cur:
        runs.append(cur)
    return runs


def voice_features(fragments: list[dict[str, np.ndarray]]) -> dict[str, float]:
    """fragments: una entrada por fragmento con las series speech/sing/rap.

    "longest_run" es el tramo seguido con voz más largo (en segundos / 20, tope 1):
    una frase dura varios segundos, un grito o una palabra no.
    """
    v_all, runs_all = [], []
    sing, speech, rap = [], [], []
    total_patches = 0
    for fr in fragments:
        v = np.maximum(np.maximum(fr["speech"], fr["sing"]), fr["rap"])
        if len(v) == 0:
            continue
        v_all.append(v)
        sing.append(fr["sing"])
        speech.append(fr["speech"])
        rap.append(fr["rap"])
        runs_all.extend(_runs(v > 0.3))
        total_patches += len(v)
    if not v_all:
        return {k: 0.0 for k in FEATURE_NAMES}
    v = np.concatenate(v_all)
    minutes = max(total_patches * PATCH_HOP_S / 60.0, 1e-6)
    longest = max(runs_all) * PATCH_HOP_S if runs_all else 0.0
    phrase_runs = sum(1 for r in runs_all if r >= 3)  # >= ~1,4 s
    return {
        "frac30": float(np.mean(v > 0.3)),
        "frac50": float(np.mean(v > 0.5)),
        "mean": float(np.mean(v)),
        "p90": float(np.percentile(v, 90)),
        "longest_run": float(min(longest / 20.0, 1.0)),
        "runs_per_min": float(min(phrase_runs / minutes / 10.0, 1.0)),
        "sing": float(np.mean(np.concatenate(sing))),
        "speech": float(np.mean(np.concatenate(speech))),
        "rap": float(np.mean(np.concatenate(rap))),
    }


# --- Clasificador logístico ----------------------------------------------------

def _sigmoid(z):
    return 1.0 / (1.0 + np.exp(-np.clip(z, -40, 40)))


@dataclass
class VocalClassifier:
    """Regresión logística sobre FEATURE_NAMES (estandarizadas)."""

    weights: list[float]
    bias: float
    mean: list[float]
    std: list[float]
    threshold: float = 0.5
    trained_on: int = 0
    description: str = ""
    feature_names: list[str] = field(default_factory=lambda: list(FEATURE_NAMES))

    # -- persistencia
    @classmethod
    def load(cls, path: str) -> "VocalClassifier":
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        return cls(**d)

    def save(self, path: str) -> None:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.__dict__, fh, indent=2, ensure_ascii=False)
        os.replace(tmp, path)

    # -- uso
    def _x(self, feats: dict[str, float]) -> np.ndarray:
        x = np.array([float(feats.get(n, 0.0)) for n in self.feature_names])
        return (x - np.array(self.mean)) / np.array(self.std)

    def predict_proba(self, feats: dict[str, float]) -> float:
        z = float(self._x(feats) @ np.array(self.weights) + self.bias)
        return float(_sigmoid(z))

    def predict(self, feats: dict[str, float], threshold: float | None = None) -> str:
        t = self.threshold if threshold is None else threshold
        return "vocal" if self.predict_proba(feats) >= t else "melodia"

    # -- entrenamiento
    def trained(self, feats: list[dict[str, float]], labels: list[int],
                l2: float | None = None, refit_scaler: bool = False) -> "VocalClassifier":
        """Devuelve un clasificador nuevo entrenado con estos ejemplos.

        labels: 1 = vocal, 0 = melodía. La penalización L2 empuja los pesos hacia
        los del modelo actual (no hacia cero): con 10-20 temas solo se corrige
        lo que los datos justifican.
        """
        if len(feats) != len(labels) or not feats:
            raise ValueError("Hacen falta ejemplos con etiqueta")
        X = np.array([[float(f.get(n, 0.0)) for n in self.feature_names] for f in feats])
        y = np.array(labels, dtype=float)
        mean, std = np.array(self.mean), np.array(self.std)
        if refit_scaler and len(X) >= 20:
            mean = X.mean(axis=0)
            std = np.where(X.std(axis=0) > 1e-6, X.std(axis=0), 1.0)
        Xs = (X - mean) / std
        w0 = np.array(self.weights, dtype=float)
        b0 = float(self.bias)
        if l2 is None:
            l2 = max(0.5, 10.0 / len(X))
        w, b = w0.copy(), b0
        for _ in range(100):  # Newton-Raphson
            p = _sigmoid(Xs @ w + b)
            g_w = Xs.T @ (p - y) / len(y) + l2 * (w - w0) / len(y)
            g_b = float(np.mean(p - y))
            s = p * (1 - p)
            H = np.zeros((len(w) + 1, len(w) + 1))
            Xa = np.hstack([Xs, np.ones((len(Xs), 1))])
            H = Xa.T @ (Xa * s[:, None]) / len(y)
            H[:-1, :-1] += np.eye(len(w)) * l2 / len(y)
            H[-1, -1] += 1e-6
            step = np.linalg.solve(H, np.concatenate([g_w, [g_b]]))
            w -= step[:-1]
            b -= step[-1]
            if np.abs(step).max() < 1e-7:
                break
        return VocalClassifier(weights=w.tolist(), bias=float(b), mean=mean.tolist(),
                               std=std.tolist(), threshold=self.threshold,
                               trained_on=len(X), description=self.description,
                               feature_names=list(self.feature_names))


def default_classifier() -> VocalClassifier:
    """Modelo inicial sin entrenar: reglas razonables escritas a mano.

    Da peso a los tramos largos con voz (frases) y casi ninguno a la voz suelta.
    Hay que sustituirlo por uno entrenado con temas reales (ver cli train).
    """
    return VocalClassifier(
        weights=[3.0, 1.0, 2.0, 2.0, 4.0, 3.0, 0.5, 0.5, 0.5],
        bias=-4.0,
        mean=[0.0] * len(FEATURE_NAMES),
        std=[1.0] * len(FEATURE_NAMES),
        threshold=0.5,
        trained_on=0,
        description="Inicial (reglas a mano, sin entrenar)",
    )


def best_threshold(probs: list[float], labels: list[int]) -> tuple[float, float]:
    """Umbral que maximiza la exactitud equilibrada. Devuelve (umbral, exactitud)."""
    probs_a = np.array(probs)
    y = np.array(labels)
    best_t, best_acc = 0.5, -1.0
    for t in np.round(np.arange(0.05, 0.96, 0.01), 2):
        pred = probs_a >= t
        accs = []
        for cls in (0, 1):
            m = y == cls
            if m.any():
                accs.append(float(np.mean(pred[m] == bool(cls))))
        acc = float(np.mean(accs)) if accs else 0.0
        # a igualdad, el umbral más cercano a 0,5
        if acc > best_acc + 1e-9 or (abs(acc - best_acc) < 1e-9 and abs(t - 0.5) < abs(best_t - 0.5)):
            best_t, best_acc = float(t), acc
    return best_t, best_acc
