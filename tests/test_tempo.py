import pytest

from analizador_makina.tempo import estimate_tempo, fold_bpm

from conftest import click_track


@pytest.mark.parametrize("raw,expected", [
    (87.5, 175.0),     # mitad de tempo (makina)
    (90.0, 180.0),     # mitad (hardcore)
    (70.0, 140.0),     # mitad (hardtrance)
    (280.0, 140.0),    # doble (hardtrance)
    (360.0, 180.0),    # doble (hardcore)
    (45.0, 180.0),     # cuarto
    (175.0, 175.0),    # ya en rango
    (120.0, 120.0), (250.0, 250.0),  # bordes
    (500.0, 250.0),
])
def test_fold_default_range(raw, expected):
    assert fold_bpm(raw) == pytest.approx(expected)


def test_fold_custom_range():
    # rango estrecho (menos de una octava): elige la octava más cercana
    assert fold_bpm(70, 85, 115) == pytest.approx(70)
    assert fold_bpm(200, 85, 115) == pytest.approx(100)
    assert fold_bpm(50, 85, 115) == pytest.approx(100)


def test_fold_none():
    assert fold_bpm(None) is None
    assert fold_bpm(0) is None


@pytest.mark.parametrize("bpm", [140.0, 150.5, 175.0, 182.3, 200.0, 245.0])
def test_estimate_synthetic(bpm):
    segs = [click_track(bpm, 24, seed=i) for i in range(3)]
    raw, conf = estimate_tempo(segs)
    assert fold_bpm(raw) == pytest.approx(bpm, abs=0.3)
    assert conf > 0.3


def test_no_rhythm():
    import numpy as np

    raw, conf = estimate_tempo([np.zeros(16000 * 10, dtype=np.float32)])
    assert raw is None
