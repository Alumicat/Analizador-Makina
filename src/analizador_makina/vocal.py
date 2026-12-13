"""Detección de voz: YAMNet (ONNX) + clasificador logístico entrenable.

YAMNet da, cada 0,48 s, un embedding de 1024 valores y la probabilidad de 521
clases de AudioSet. Por tema se guarda la media de los embeddings (una palabra
suelta pesa poco en la media; frases a lo largo del tema pesan mucho) y unas
características de las clases de voz. Un clasificador logístico entrenado con
temas etiquetados da la probabilidad de "vocal".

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

EMB_DIM = 1024
EMB_NAMES = [f"e{i}" for i in range(EMB_DIM)]
ALL_FEATURES = EMB_NAMES + FEATURE_NAMES


def _sigmoid(z):
    return 1.0 / (1.0 + np.exp(-np.clip(z, -40, 40)))


def track_inputs(vocal_features: dict | None, embedding, seg_features: list | None = None,
                 seg_embeddings=None) -> dict:
    """Entrada del clasificador para un tema: características + embedding medio y,
    si el análisis los tiene, los mismos datos por segmento ('segs')."""
    inp = {"feats": vocal_features or {}, "emb": None if embedding is None else np.asarray(embedding, np.float32)}
    if seg_embeddings is not None and len(seg_embeddings):
        sf = seg_features or [{}] * len(seg_embeddings)
        inp["segs"] = [{"feats": f or {}, "emb": np.asarray(e, np.float32)} for f, e in zip(sf, seg_embeddings)]
    return inp


AGGREGATIONS = {
    "media": "media de los segmentos (un vector por tema)",
    "mediana": "mediana de la probabilidad de cada segmento",
}


def fit(start: "VocalClassifier", inputs: list[dict], labels: list[int], mode: str = "media") -> "VocalClassifier":
    """Entrena con temas. 'mediana': cada segmento es un ejemplo con la etiqueta de su
    tema (todos los segmentos de un tema van juntos: la validación agrupa por tema)."""
    if mode == "mediana":
        X, y = [], []
        for inp, lab in zip(inputs, labels):
            for seg in inp.get("segs") or [inp]:
                X.append(seg)
                y.append(lab)
        m = start.trained(X, y)
        m.trained_on = start.trained_on + len(inputs)
    else:
        m = start.trained(inputs, labels)
    m.aggregation = mode
    return m


def predict_track(model: "VocalClassifier", inp: dict) -> float | None:
    if model.aggregation == "mediana" and inp.get("segs"):
        ps = [p for p in (model.predict_proba(s) for s in inp["segs"]) if p is not None]
        return float(np.median(ps)) if ps else None
    return model.predict_proba(inp)


def decide(prob: float | None, threshold: float, low: float, high: float) -> str | None:
    """'vocal', 'melodia' o 'dudoso' (probabilidad en la zona intermedia)."""
    if prob is None:
        return None
    if low < prob < high:
        return "dudoso"
    return "vocal" if prob >= threshold else "melodia"


def has_segments(inputs: list[dict]) -> bool:
    return bool(inputs) and all(inp.get("segs") for inp in inputs)


@dataclass
class VocalClassifier:
    """Regresión logística sobre el embedding medio de YAMNet y las características de voz.

    Prueba realizada: con voz mezclada sobre música, las clases "Speech" y
    "Singing" de YAMNet casi no se activan (domina "Music"), pero el embedding
    sí separa vocal de melodía. Por eso el modelo necesita ejemplos etiquetados.
    """

    weights: list[float]
    bias: float
    mean: list[float]
    std: list[float]
    threshold: float = 0.5
    trained_on: int = 0
    description: str = ""
    feature_names: list[str] = field(default_factory=lambda: list(ALL_FEATURES))
    l2: float = 50.0
    aggregation: str = "media"     # ver AGGREGATIONS
    clip: float = 4.0              # valores estandarizados recortados a ±clip

    # -- persistencia
    @classmethod
    def load(cls, path: str) -> "VocalClassifier":
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        return cls(**d)

    def save(self, path: str) -> None:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({k: v for k, v in self.__dict__.items() if not k.startswith("_")}, fh, ensure_ascii=False)
        os.replace(tmp, path)

    def __eq__(self, other):
        return isinstance(other, VocalClassifier) and all(
            getattr(self, k) == getattr(other, k) for k in
            ("weights", "bias", "mean", "std", "threshold", "trained_on", "description", "feature_names", "l2",
             "aggregation", "clip"))

    # -- uso
    def vector(self, inp: dict) -> np.ndarray | None:
        """Vector en el orden de feature_names; None si falta el embedding y hace falta."""
        feats, emb = inp.get("feats") or {}, inp.get("emb")
        out = np.zeros(len(self.feature_names))
        for i, n in enumerate(self.feature_names):
            if n[0] == "e" and n[1:].isdigit():
                if emb is None or len(emb) <= int(n[1:]):
                    return None
                out[i] = emb[int(n[1:])]
            else:
                out[i] = float(feats.get(n, 0.0))
        return out

    def predict_proba(self, inp: dict) -> float | None:
        x = self.vector(inp)
        if x is None:
            return None
        xs = (x - np.array(self.mean)) / np.array(self.std)
        if self.clip:
            # un valor muy fuera de lo visto al entrenar no puede decidir él solo
            xs = np.clip(xs, -self.clip, self.clip)
        z = float(xs @ np.array(self.weights) + self.bias)
        return float(_sigmoid(z))

    def predict(self, inp: dict, threshold: float | None = None) -> str | None:
        p = self.predict_proba(inp)
        if p is None:
            return None
        t = self.threshold if threshold is None else threshold
        return "vocal" if p >= t else "melodia"

    # -- entrenamiento
    def trained(self, inputs: list[dict], labels: list[int], l2: float | None = None,
                refit_scaler: bool | None = None) -> "VocalClassifier":
        """Devuelve un clasificador nuevo entrenado con estos ejemplos (1 = vocal).

        La penalización L2 empuja los pesos hacia los del modelo actual (no hacia
        cero): con 10-20 temas solo se corrige lo que los datos justifican.
        """
        from scipy.optimize import minimize

        X = [self.vector(i) for i in inputs]
        keep = [k for k, x in enumerate(X) if x is not None]
        if not keep or len(set(labels[k] for k in keep)) < 2:
            raise ValueError("Hacen falta ejemplos analizados de los dos tipos")
        X = np.array([X[k] for k in keep])
        y = np.array([labels[k] for k in keep], dtype=float)
        if refit_scaler is None:
            refit_scaler = self.trained_on == 0  # modelo vacío: escalar con estos datos
        mean, std = np.array(self.mean, float), np.array(self.std, float)
        if refit_scaler:
            mean = X.mean(axis=0)
            std = robust_std(X, self.feature_names)
        Xs = (X - mean) / std
        if self.clip:
            Xs = np.clip(Xs, -self.clip, self.clip)
        w0 = np.array(self.weights, float)
        b0 = float(self.bias)
        lam = self.l2 if l2 is None else l2

        def f(theta):
            w, b = theta[:-1], theta[-1]
            z = Xs @ w + b
            p = _sigmoid(z)
            loss = np.sum(np.logaddexp(0, z) - y * z) + 0.5 * lam * np.sum((w - w0) ** 2)
            g = np.concatenate([Xs.T @ (p - y) + lam * (w - w0), [np.sum(p - y)]])
            return loss, g

        res = minimize(f, np.concatenate([w0, [b0]]), jac=True, method="L-BFGS-B",
                       options={"maxiter": 500})
        w, b = res.x[:-1], float(res.x[-1])
        return VocalClassifier(weights=w.tolist(), bias=b, mean=mean.tolist(), std=std.tolist(),
                               threshold=self.threshold, trained_on=self.trained_on + len(y),
                               description=self.description, feature_names=list(self.feature_names),
                               l2=self.l2, aggregation=self.aggregation, clip=self.clip)


def robust_std(X: np.ndarray, names: list[str]) -> np.ndarray:
    """Desviación con suelo. Con pocos temas, una característica que casi no varía
    entre ellos tendría una desviación diminuta: en una carpeta nueva se dispararía
    y mandaría todos los temas a un lado. Suelo: la mitad de la mediana de las
    desviaciones de su grupo (embeddings por un lado, clases de voz por otro)."""
    sd = X.std(axis=0)
    out = sd.copy()
    is_emb = np.array([n[0] == "e" and n[1:].isdigit() for n in names])
    for mask in (is_emb, ~is_emb):
        if mask.any():
            floor = max(0.5 * float(np.median(sd[mask])), 1e-3)
            out[mask] = np.maximum(sd[mask], floor)
    return out


def empty_classifier(feature_names: list[str] | None = None, l2: float = 50.0) -> VocalClassifier:
    """Modelo sin entrenar (todos los pesos a cero). No se usa para predecir:
    solo es el punto de partida del entrenamiento."""
    names = list(feature_names or ALL_FEATURES)
    return VocalClassifier(weights=[0.0] * len(names), bias=0.0, mean=[0.0] * len(names),
                           std=[1.0] * len(names), trained_on=0, feature_names=names, l2=l2,
                           description="Sin entrenar")


def rules_classifier() -> VocalClassifier:
    """Reglas escritas a mano sobre las clases de voz de YAMNet (candidato A de la
    fase 1). Se conserva solo para comparar: con voz sobre música apenas detecta nada."""
    return VocalClassifier(
        weights=[3.0, 1.0, 2.0, 2.0, 4.0, 3.0, 0.5, 0.5, 0.5], bias=-4.0,
        mean=[0.0] * len(FEATURE_NAMES), std=[1.0] * len(FEATURE_NAMES), trained_on=0,
        feature_names=list(FEATURE_NAMES), l2=1.0, description="Reglas a mano (sin entrenar)")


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
