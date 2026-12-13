"""Género por audio: clasificador entrenado con las secciones de la calibración.

Solo SUGIERE (origen «Sugerido (audio)») y solo si la calibración lo activó:
- cada género de la lista (salvo «Otros») tiene al menos MIN_REFS_PER_GENRE
  temas de referencia, y
- su acierto equilibrado, medido dejando temas enteros fuera (los duplicados
  van juntos), supera MIN_BALANCED.

Nunca pisa un género manual, de etiqueta, online ni sugerido por Discogs: solo
rellena el género vacío o el que ya era «Sugerido (audio)». No toca filas completas.

Modelo: un clasificador logístico por género (uno contra el resto) sobre el
embedding medio de YAMNet y el BPM del análisis; gana el más probable.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field

import numpy as np

from . import platform_utils, vocal

log = logging.getLogger("analizador.genre_model")

MIN_REFS_PER_GENRE = 10
MIN_BALANCED = 0.80
FEATURES = list(vocal.EMB_NAMES) + ["bpm"]


def model_path() -> str:
    return os.path.join(platform_utils.data_dir(), "modelo_genero_usuario.json")


def inputs_with_bpm(inp: dict, bpm: float | None) -> dict:
    """Entrada del clasificador de voz + el BPM (None si no hay)."""
    out = dict(inp)
    out["feats"] = dict(inp.get("feats") or {})
    out["feats"]["bpm"] = bpm
    return out


def _fill_bpm(inp: dict, mean: float) -> dict:
    if (inp.get("feats") or {}).get("bpm") is None:
        inp = dict(inp)
        inp["feats"] = dict(inp.get("feats") or {})
        inp["feats"]["bpm"] = mean
    return inp


@dataclass
class GenreModel:
    genres: list
    models: list                    # VocalClassifier (como dict), uno por género
    bpm_mean: float = 160.0
    balanced: float | None = None   # acierto equilibrado en temas apartados
    trained_on: int = 0
    description: str = ""
    _clfs: list = field(default=None, repr=False, compare=False)

    def classifiers(self) -> list[vocal.VocalClassifier]:
        if self._clfs is None:
            self._clfs = [m if isinstance(m, vocal.VocalClassifier) else vocal.VocalClassifier(**m)
                          for m in self.models]
        return self._clfs

    def probs(self, inp: dict) -> dict[str, float] | None:
        inp = _fill_bpm(inp, self.bpm_mean)
        ps = [c.predict_proba(inp) for c in self.classifiers()]
        if any(p is None for p in ps):
            return None
        tot = sum(ps) or 1.0
        return {g: p / tot for g, p in zip(self.genres, ps)}

    def predict(self, inp: dict) -> tuple[str, float] | None:
        p = self.probs(inp)
        if not p:
            return None
        g = max(p, key=p.get)
        return g, p[g]

    def save(self, path: str | None = None) -> None:
        path = path or model_path()
        d = {"genres": self.genres, "bpm_mean": self.bpm_mean, "balanced": self.balanced,
             "trained_on": self.trained_on, "description": self.description,
             "models": [{k: v for k, v in c.__dict__.items() if not k.startswith("_")} for c in self.classifiers()]}
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(d, fh, ensure_ascii=False)
        os.replace(tmp, path)

    @classmethod
    def load(cls, path: str) -> "GenreModel":
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        return cls(**d)


def load_active() -> GenreModel | None:
    p = model_path()
    if not os.path.exists(p):
        return None
    try:
        return GenreModel.load(p)
    except (OSError, ValueError, TypeError) as e:
        log.warning("Modelo de género dañado: %s", e)
        return None


# ------------------------------------------------------------------ entrenamiento
def fit(inputs: list[dict], labels: list[str], genres: list[str]) -> GenreModel:
    bpms = [(i.get("feats") or {}).get("bpm") for i in inputs]
    known = [b for b in bpms if b is not None]
    mean = float(np.mean(known)) if known else 160.0
    X = [_fill_bpm(i, mean) for i in inputs]
    models = []
    for g in genres:
        y = [1 if lab == g else 0 for lab in labels]
        models.append(vocal.empty_classifier(FEATURES).trained(X, y))
    return GenreModel(genres=list(genres), models=models, bpm_mean=mean, trained_on=len(inputs))


def group_folds_multi(labels: list[str], groups: list[int], k: int, seed: int = 0) -> list[list[int]]:
    """Particiones estratificadas por género; un grupo de duplicados cae entero en una."""
    rng = np.random.default_rng(seed)
    members: dict[int, list[int]] = {}
    for i, g in enumerate(groups):
        members.setdefault(g, []).append(i)
    glist = list(members)
    rng.shuffle(glist)
    glist.sort(key=lambda g: -len(members[g]))
    classes = sorted(set(labels))
    counts = {f: {c: 0 for c in classes} for f in range(k)}
    folds: list[list[int]] = [[] for _ in range(k)]
    for g in glist:
        idx = members[g]
        main = max(classes, key=lambda c: sum(labels[i] == c for i in idx))
        f = min(range(k), key=lambda f: (counts[f][main], sum(counts[f].values()), f))
        folds[f].extend(idx)
        for i in idx:
            counts[f][labels[i]] += 1
    return [sorted(f) for f in folds if f]


@dataclass
class GenreValidation:
    genres: list
    preds: list = field(default_factory=list)      # género predicho por tema (temas apartados)
    labels: list = field(default_factory=list)
    n_folds: int = 0
    error: str | None = None

    def recall(self, g) -> tuple[int, int]:
        sel = [p == g for p, lab in zip(self.preds, self.labels) if lab == g]
        return sum(sel), len(sel)

    @property
    def balanced(self) -> float | None:
        accs = [ok / n for ok, n in (self.recall(g) for g in self.genres) if n]
        return float(np.mean(accs)) if accs else None

    def confusion(self) -> list[list[int]]:
        """filas = género real, columnas = predicho (en el orden de genres)."""
        m = [[0] * len(self.genres) for _ in self.genres]
        pos = {g: i for i, g in enumerate(self.genres)}
        for p, lab in zip(self.preds, self.labels):
            if p in pos and lab in pos:
                m[pos[lab]][pos[p]] += 1
        return m


def validate(inputs: list[dict], labels: list[str], groups: list[int], genres: list[str],
             k: int = 5, seed: int = 0) -> GenreValidation:
    res = GenreValidation(genres=list(genres), labels=list(labels))
    per = {g: len({grp for grp, lab in zip(groups, labels) if lab == g}) for g in genres}
    k = min(k, min(per.values()) if per else 0)
    if len(genres) < 2 or k < 2:
        res.error = "Hacen falta al menos 2 géneros con 2 temas distintos cada uno para validar."
        return res
    res.n_folds = k
    preds: list[str | None] = [None] * len(labels)
    for fold in group_folds_multi(labels, groups, k, seed):
        test = set(fold)
        tr = [i for i in range(len(labels)) if i not in test]
        if len({labels[i] for i in tr}) < len(genres):
            res.error = "Una partición se quedó sin temas de algún género; añade más referencias."
            return res
        m = fit([inputs[i] for i in tr], [labels[i] for i in tr], genres)
        for i in fold:
            p = m.predict(inputs[i])
            preds[i] = p[0] if p else None
    res.preds = preds
    return res


@dataclass
class GenreReport:
    genres: list = field(default_factory=list)
    counts: dict = field(default_factory=dict)          # género -> referencias analizadas
    validation: GenreValidation | None = None
    eligible: bool = False
    reasons: list = field(default_factory=list)        # por qué no se sugiere
    proposed: GenreModel | None = None
    item_ids: list = field(default_factory=list)       # track_id de cada tema validado

    def text(self) -> str:
        lines = ["Género por audio:"]
        lines.append("  Referencias por género: " + ", ".join(f"{g} {self.counts.get(g, 0)}" for g in self.genres))
        v = self.validation
        if v is not None and not v.error and v.balanced is not None:
            per = " · ".join(f"{g} {ok}/{n}" for g, (ok, n) in ((g, v.recall(g)) for g in self.genres))
            lines.append(f"  Acierto en temas apartados ({v.n_folds} particiones, temas enteros): {per} · "
                         f"equilibrado {v.balanced * 100:.0f} % (hace falta más del {MIN_BALANCED * 100:.0f} %)")
        elif v is not None and v.error:
            lines.append(f"  {v.error}")
        if self.eligible:
            lines.append("  ✔ Cumple las condiciones: se puede activar la sugerencia de género por audio.")
        else:
            lines.append("  ✘ No se sugerirá ningún género por audio:")
            lines += [f"     - {r}" for r in self.reasons]
        return "\n".join(lines)


def evaluate(inputs: list[dict], labels: list[str], groups: list[int], genres: list[str],
             item_ids: list[int] | None = None) -> GenreReport:
    rep = GenreReport(genres=list(genres), item_ids=list(item_ids or []))
    rep.counts = {g: sum(1 for lab in labels if lab == g) for g in genres}
    if not genres:
        rep.reasons.append("No hay géneros en Ajustes (aparte de «Otros»).")
        return rep
    if len(genres) < 2:
        rep.reasons.append("Hace falta al menos 2 géneros en Ajustes para distinguirlos.")
    few = [g for g in genres if rep.counts[g] < MIN_REFS_PER_GENRE]
    if few:
        rep.reasons.append("Cada género necesita al menos %d referencias analizadas; faltan en: %s." % (
            MIN_REFS_PER_GENRE, ", ".join(f"{g} ({rep.counts[g]})" for g in few)))
    present = [g for g in genres if rep.counts[g] > 0]
    sel = [i for i, lab in enumerate(labels) if lab in present]
    if len(present) >= 2:
        rep.validation = validate([inputs[i] for i in sel], [labels[i] for i in sel],
                                  [groups[i] for i in sel], present)
        rep.item_ids = [rep.item_ids[i] for i in sel] if rep.item_ids else []
        v = rep.validation
        if v.error:
            rep.reasons.append(v.error)
        elif (v.balanced or 0) <= MIN_BALANCED:
            rep.reasons.append(f"El acierto equilibrado en temas apartados es {v.balanced * 100:.0f} %, "
                               f"y debe superar el {MIN_BALANCED * 100:.0f} %.")
    elif not rep.reasons:
        rep.reasons.append("Hacen falta referencias de al menos 2 géneros.")
    rep.eligible = not rep.reasons
    if rep.eligible:
        m = fit([inputs[i] for i in sel], [labels[i] for i in sel], present)
        m.balanced = rep.validation.balanced
        m.description = (f"Género por audio con {len(sel)} referencias; acierto en temas apartados "
                         f"{m.balanced * 100:.0f} %")
        rep.proposed = m
    return rep


# ------------------------------------------------------------------ aplicar a la biblioteca
def set_audio_genre(conn, track_id: int, genre: str) -> bool:
    """Solo rellena un género vacío o el que ya era «Sugerido (audio)»; nunca en filas completas."""
    cur = conn.execute("""UPDATE tracks SET genre=?, genre_src='audio_suggested'
                          WHERE id=? AND locked=0 AND (genre IS NULL OR genre='' OR genre_src='audio_suggested')
                            AND id NOT IN (SELECT track_id FROM verified WHERE field='genre')""",
                       (genre, track_id))
    return cur.rowcount > 0


def clear_audio_suggestions(conn) -> int:
    cur = conn.execute("UPDATE tracks SET genre=NULL, genre_src=NULL WHERE genre_src='audio_suggested' AND locked=0")
    conn.commit()
    return cur.rowcount


def deactivate(conn) -> int:
    try:
        os.remove(model_path())
    except FileNotFoundError:
        pass
    return clear_audio_suggestions(conn)
