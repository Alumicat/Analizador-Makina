"""Validación por temas enteros: grupos de duplicados nunca repartidos y
umbral elegido sin mirar los temas de prueba."""
import numpy as np

from analizador_makina import validation, vocal


def _item(i, artist="A", title=None, identity=None, fp=None):
    return {"identity": identity or f"id{i}", "artist": artist, "title": title or f"Tema {i}", "fingerprint": fp}


def test_duplicate_groups_identity_and_title():
    items = [_item(0), _item(1, identity="id0"), _item(2, artist="B", title="Rave (Original Mix)"),
             _item(3, artist="b", title="Rave"), _item(4)]
    g = validation.duplicate_groups(items)
    assert g[0] == g[1]
    assert g[2] == g[3]
    assert len({g[0], g[2], g[4]}) == 3


def test_group_folds_never_split():
    rng = np.random.default_rng(1)
    labels = [int(x) for x in rng.integers(0, 2, 60)]
    groups = [i // 3 for i in range(60)]          # grupos de 3 (duplicados)
    for i in range(60):                            # cada grupo con una sola etiqueta
        labels[i] = labels[groups[i] * 3]
    folds = validation.group_folds(labels, groups, 5)
    seen = {}
    for f, fold in enumerate(folds):
        for i in fold:
            assert seen.setdefault(groups[i], f) == f
    assert sorted(i for fold in folds for i in fold) == list(range(60))


def _data(n, rng, sep):
    d = rng.standard_normal(vocal.EMB_DIM)
    y = [i % 2 for i in range(n)]
    X = [vocal.track_inputs({}, rng.standard_normal(vocal.EMB_DIM) * 0.5 + (1 if c else -1) * sep * d) for c in y]
    return X, y


def test_validate_reports_only_heldout():
    rng = np.random.default_rng(0)
    X, y = _data(30, rng, 0.3)
    groups = list(range(30))
    start = vocal.empty_classifier(vocal.EMB_NAMES, l2=50.0)
    res = validation.validate(start, X, y, groups, k_outer=5, k_inner=3)
    assert res.error is None and res.n_folds == 5
    assert sorted(t.index for t in res.tracks) == list(range(30))   # cada tema predicho una vez, fuera
    assert res.balanced >= 0.9
    assert "temas apartados" in res.summary()


def test_duplicates_do_not_leak():
    """Etiquetas al azar con cada tema duplicado 3 veces: sin agrupar, un modelo
    que memoriza acertaría por las copias; agrupando, el acierto ronda el azar."""
    rng = np.random.default_rng(5)
    n = 20
    base = [rng.standard_normal(vocal.EMB_DIM) for _ in range(n)]
    lab = [i % 2 for i in range(n)]
    X, y, g = [], [], []
    for i in range(n):
        for _ in range(3):
            X.append(vocal.track_inputs({}, base[i] + rng.standard_normal(vocal.EMB_DIM) * 0.01))
            y.append(lab[i])
            g.append(i)
    start = vocal.empty_classifier(vocal.EMB_NAMES, l2=0.01)
    grouped = validation.validate(start, X, y, g, k_outer=5, k_inner=3)
    leaky = validation.validate(start, X, y, list(range(len(y))), k_outer=5, k_inner=3)
    assert leaky.balanced > 0.9          # la fuga infla el resultado
    assert grouped.balanced < 0.8        # agrupado no


def test_not_enough_groups():
    rng = np.random.default_rng(0)
    X, y = _data(6, rng, 0.3)
    res = validation.validate(vocal.empty_classifier(vocal.EMB_NAMES), X, y, [0, 0, 0, 0, 0, 1])
    assert res.error
