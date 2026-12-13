"""Validación honesta del clasificador melodía/vocal: por temas enteros.

Reglas:
- La unidad es el TEMA. El modelo usa un único vector por tema (media de los
  fragmentos), así que los fragmentos de un tema nunca pueden repartirse entre
  entrenamiento y prueba.
- Además se agrupan los duplicados (misma huella de identidad, huella acústica
  casi igual o mismo artista + título): un grupo entero va siempre al mismo
  lado. Así una copia del mismo tema en otra carpeta o en otro formato no
  "chiva" la respuesta.
- El umbral se elige solo con los temas de entrenamiento de cada partición
  (validación cruzada interna). Los temas de prueba no intervienen en nada.
- El acierto que se informa sale únicamente de los temas apartados.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import chromaprint, filename_parser
from .vocal import VocalClassifier, best_threshold, fit, predict_track

FP_SIMILAR = 0.90       # parecido de bits mínimo para considerar la misma grabación...
FP_EQUAL = 0.30         # ...y fracción mínima de valores idénticos (medido: copia ogg 0,80,
                        # copia flac 1,0; temas distintos ≤ 0,02)


# ---------------------------------------------------------------- grupos
class _UnionFind:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, i):
        while self.p[i] != i:
            self.p[i] = self.p[self.p[i]]
            i = self.p[i]
        return i

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)


def duplicate_groups(items: list[dict]) -> list[int]:
    """items: dicts con 'identity', 'fingerprint' (Chromaprint comprimido o None),
    'artist', 'title'. Devuelve un número de grupo por elemento."""
    n = len(items)
    uf = _UnionFind(n)
    by_key: dict[tuple, int] = {}
    for i, it in enumerate(items):
        keys = []
        if it.get("identity"):
            keys.append(("id", it["identity"]))
        art = " ".join(sorted(filename_parser.artist_tokens(it.get("artist"))))
        tit = filename_parser.normalize_title(it.get("title"))
        if art and tit:
            keys.append(("at", art, tit))
        for k in keys:
            if k in by_key:
                uf.union(by_key[k], i)
            else:
                by_key[k] = i
    # huella acústica: prefiltro barato (valores de 20 bits compartidos) y
    # comparación completa solo para los pares sospechosos
    fps: list[np.ndarray | None] = []
    sets: list[set] = []
    for it in items:
        arr = None
        if it.get("fingerprint"):
            try:
                arr = chromaprint.decompress(it["fingerprint"])
            except Exception:
                arr = None
        fps.append(arr)
        sets.append(set((arr >> 12).tolist()) if arr is not None and len(arr) else set())
    for i in range(n):
        if not sets[i]:
            continue
        for j in range(i + 1, n):
            if not sets[j] or uf.find(i) == uf.find(j):
                continue
            common = len(sets[i] & sets[j]) / min(len(sets[i]), len(sets[j]))
            if common < 0.10:
                continue
            bits, eq = chromaprint.match_scores(fps[i], fps[j])
            if bits >= FP_SIMILAR and eq >= FP_EQUAL:
                uf.union(i, j)
    roots: dict[int, int] = {}
    return [roots.setdefault(uf.find(i), len(roots)) for i in range(n)]


def group_folds(labels: list[int], groups: list[int], k: int, seed: int = 0) -> list[list[int]]:
    """k particiones estratificadas por clase en las que cada grupo de
    duplicados cae entero en una sola. Devuelve índices de elementos."""
    rng = np.random.default_rng(seed)
    members: dict[int, list[int]] = {}
    for i, g in enumerate(groups):
        members.setdefault(g, []).append(i)
    glist = list(members)
    rng.shuffle(glist)
    # grupos grandes primero; cada uno a la partición con menos de su clase mayoritaria
    glist.sort(key=lambda g: -len(members[g]))
    counts = np.zeros((k, 2))
    folds: list[list[int]] = [[] for _ in range(k)]
    for g in glist:
        idx = members[g]
        n1 = sum(labels[i] for i in idx)
        n0 = len(idx) - n1
        cls = 1 if n1 >= n0 else 0
        order = sorted(range(k), key=lambda f: (counts[f, cls], counts[f].sum(), f))
        f = order[0]
        folds[f].extend(idx)
        counts[f, 0] += n0
        counts[f, 1] += n1
    return [sorted(f) for f in folds if f]


def _n_folds(labels: list[int], groups: list[int], k: int) -> int:
    """No más particiones que grupos de la clase minoritaria."""
    g1 = {g for g, y in zip(groups, labels) if y == 1}
    g0 = {g for g, y in zip(groups, labels) if y == 0}
    return max(0, min(k, len(g1), len(g0)))


# ---------------------------------------------------------- validación
@dataclass
class TrackResult:
    index: int
    label: int
    prob: float
    threshold: float
    fold: int
    group: int

    @property
    def pred(self) -> int:
        return int(self.prob >= self.threshold)

    @property
    def ok(self) -> bool:
        return self.pred == self.label


@dataclass
class ValidationResult:
    tracks: list[TrackResult] = field(default_factory=list)
    n_folds: int = 0
    n_groups: int = 0
    n_dup_tracks: int = 0          # temas que comparten grupo con otro
    thresholds: list[float] = field(default_factory=list)
    error: str | None = None

    def _cls(self, c):
        sel = [t for t in self.tracks if t.label == c]
        return sum(t.ok for t in sel), len(sel)

    @property
    def melodic(self):
        return self._cls(0)

    @property
    def vocal(self):
        return self._cls(1)

    def side_summary(self) -> str:
        """Hacia dónde caen las predicciones (detecta 'todo a un lado')."""
        if not self.tracks:
            return ""
        n = len(self.tracks)
        voc = sum(t.pred for t in self.tracks)
        return f"predice vocal {voc}/{n} ({100 * voc / n:.0f} %), melodía {n - voc}/{n}"

    @property
    def accuracy(self) -> float | None:
        if not self.tracks:
            return None
        return sum(t.ok for t in self.tracks) / len(self.tracks)

    @property
    def balanced(self) -> float | None:
        (m_ok, m_n), (v_ok, v_n) = self.melodic, self.vocal
        accs = [ok / n for ok, n in ((m_ok, m_n), (v_ok, v_n)) if n]
        return float(np.mean(accs)) if accs else None

    def summary(self) -> str:
        if self.error:
            return self.error
        (m_ok, m_n), (v_ok, v_n) = self.melodic, self.vocal

        def pct(a, b):
            return f"{100 * a / b:.1f} %" if b else "—"

        th = f"{min(self.thresholds):.2f}–{max(self.thresholds):.2f}" if self.thresholds else "—"
        return (f"Validación por temas enteros ({self.n_folds} particiones, {self.n_groups} grupos; "
                f"{self.n_dup_tracks} temas agrupados como duplicados). Acierto SOLO en temas apartados:\n"
                f"  Melodía {m_ok}/{m_n} ({pct(m_ok, m_n)})  ·  Vocal {v_ok}/{v_n} ({pct(v_ok, v_n)})  ·  "
                f"Total {m_ok + v_ok}/{m_n + v_n} ({pct(m_ok + v_ok, m_n + v_n)})  ·  "
                f"equilibrado {pct(self.balanced or 0, 1)}\n"
                f"  Umbral elegido dentro de cada partición (solo con sus temas de entrenamiento): {th}")


def _inner_threshold(start: VocalClassifier, X, y, groups, k_inner: int, seed: int, mode: str = "media") -> float:
    k = _n_folds(y, groups, k_inner)
    if k < 2:
        return start.threshold if start.threshold else 0.5
    probs = [0.0] * len(y)
    for fold in group_folds(y, groups, k, seed):
        fs = set(fold)
        tr = [i for i in range(len(y)) if i not in fs]
        if len({y[i] for i in tr}) < 2:
            for i in fold:
                probs[i] = 0.5
            continue
        m = fit(start, [X[i] for i in tr], [y[i] for i in tr], mode)
        for i in fold:
            probs[i] = predict_track(m, X[i])
    t, _ = best_threshold(probs, y)
    return t


def validate(start: VocalClassifier, inputs: list[dict], labels: list[int], groups: list[int],
             k_outer: int = 5, k_inner: int = 4, seed: int = 0, tune_threshold: bool = True,
             mode: str = "media") -> ValidationResult:
    """Validación cruzada anidada y agrupada. inputs/labels/groups alineados por tema."""
    res = ValidationResult(n_groups=len(set(groups)))
    sizes: dict[int, int] = {}
    for g in groups:
        sizes[g] = sizes.get(g, 0) + 1
    res.n_dup_tracks = sum(1 for g in groups if sizes[g] > 1)
    k = _n_folds(labels, groups, k_outer)
    if k < 2:
        res.error = "Hacen falta al menos 2 temas distintos (no duplicados) de cada tipo para validar."
        return res
    res.n_folds = k
    for f, fold in enumerate(group_folds(labels, groups, k, seed)):
        test = set(fold)
        tr = [i for i in range(len(labels)) if i not in test]
        assert not ({groups[i] for i in tr} & {groups[i] for i in fold}), "grupo repartido"
        Xtr, ytr, gtr = [inputs[i] for i in tr], [labels[i] for i in tr], [groups[i] for i in tr]
        if len(set(ytr)) < 2:
            res.error = "Una partición se quedó sin temas de un tipo; añade más temas."
            return res
        t = (_inner_threshold(start, Xtr, ytr, gtr, k_inner, seed + 1, mode) if tune_threshold
             else (start.threshold or 0.5))
        res.thresholds.append(t)
        model = fit(start, Xtr, ytr, mode)
        for i in fold:
            res.tracks.append(TrackResult(i, labels[i], float(predict_track(model, inputs[i])), t, f, groups[i]))
    res.tracks.sort(key=lambda r: r.index)
    return res


def final_threshold(start: VocalClassifier, inputs, labels, groups, k_inner: int = 5, seed: int = 0,
                    mode: str = "media") -> float:
    """Umbral para el modelo definitivo (entrenado con todos): por validación
    cruzada agrupada sobre todos los temas. No se usa para informar acierto."""
    return _inner_threshold(start, inputs, labels, groups, k_inner, seed, mode)
