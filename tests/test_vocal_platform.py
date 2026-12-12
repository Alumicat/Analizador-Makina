import os
import subprocess

import numpy as np
import pytest

from analizador_makina import platform_utils, vocal


def test_features_phrase_vs_shout():
    n = 50
    zeros = np.zeros(n)
    phrase = zeros.copy()
    phrase[10:30] = 0.8           # ~10 s seguidos de voz
    shout = zeros.copy()
    shout[20] = 0.9               # un grito suelto
    fv = vocal.voice_features([{"speech": zeros, "sing": phrase, "rap": zeros}])
    fm = vocal.voice_features([{"speech": shout, "sing": zeros, "rap": zeros}])
    assert fv["longest_run"] > fm["longest_run"]
    rules = vocal.rules_classifier()
    assert rules.predict_proba({"feats": fv}) > 0.5 > rules.predict_proba({"feats": fm})


def _synthetic_inputs(n=30, seed=0):
    rng = np.random.default_rng(seed)
    direction = rng.standard_normal(vocal.EMB_DIM)
    inputs, labels = [], []
    for i in range(n):
        v = i % 2
        emb = rng.standard_normal(vocal.EMB_DIM) * 0.5 + (1.0 if v else -1.0) * direction * 0.3
        inputs.append(vocal.track_inputs({k: 0.0 for k in vocal.FEATURE_NAMES}, emb))
        labels.append(v)
    return inputs, labels


def test_training_learns_and_threshold():
    inputs, labels = _synthetic_inputs()
    new = vocal.empty_classifier().trained(inputs, labels)
    test_in, test_lab = _synthetic_inputs(seed=1)
    # misma "dirección vocal" no está garantizada entre semillas: probamos con los datos de entreno
    probs = [new.predict_proba(i) for i in inputs]
    t, acc = vocal.best_threshold(probs, labels)
    assert acc >= 0.9
    assert new.trained_on == 30


def test_prediction_needs_embedding():
    clf = vocal.empty_classifier().trained(*_synthetic_inputs())
    assert clf.predict_proba({"feats": {}, "emb": None}) is None


def test_untrained_means_no_type(tmp_path):
    from analizador_makina import library

    assert library.load_classifier() is None  # sin modelo base todavía


def test_classifier_roundtrip(tmp_path):
    clf = vocal.empty_classifier().trained(*_synthetic_inputs())
    p = tmp_path / "m.json"
    clf.save(str(p))
    assert vocal.VocalClassifier.load(str(p)) == clf


def test_yamnet_model_loads():
    from analizador_makina import analysis

    r = analysis.silence_selftest()
    assert r["classes"] == 521 and r["emb"] == 1024


def test_logmel_shape():
    y = np.zeros(16000 * 3, dtype=np.float32)
    p = vocal.log_mel_patches(y)
    assert p.shape[1:] == (96, 64) and p.shape[0] >= 5


def test_explorer_command_windows(monkeypatch, tmp_path):
    f = tmp_path / "tema.mp3"
    f.write_bytes(b"x")
    monkeypatch.setattr(platform_utils, "IS_WINDOWS", True)
    calls = []
    assert platform_utils.open_in_explorer(str(f), runner=lambda c, **k: calls.append(c))
    assert calls[0].startswith('explorer /select,"') and calls[0].endswith('tema.mp3"')


def test_explorer_missing_file(tmp_path):
    calls = []
    assert not platform_utils.open_in_explorer(str(tmp_path / "no.mp3"), runner=lambda c, **k: calls.append(c))
    assert calls == []


def test_data_dir_windows(monkeypatch, tmp_path):
    monkeypatch.delenv("ANALIZADOR_DATA_DIR", raising=False)
    monkeypatch.setattr(platform_utils, "IS_WINDOWS", True)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert platform_utils.data_dir() == os.path.join(str(tmp_path), "AnalizadorMakina")


def test_workers_leave_one_core(monkeypatch):
    monkeypatch.setattr(os, "cpu_count", lambda: 8)
    assert platform_utils.cpu_workers() == 7
    assert platform_utils.cpu_workers(20) == 7
    monkeypatch.setattr(os, "cpu_count", lambda: 1)
    assert platform_utils.cpu_workers() == 1


@pytest.mark.skipif(platform_utils.bin_path("fpcalc") is None, reason="fpcalc no disponible")
def test_chromaprint_decompress_matches_raw(music_folder):
    import json

    from analizador_makina import chromaprint

    path = str(next(music_folder.rglob("*.wav")))
    fp, _ = chromaprint.fpcalc(path)
    raw = subprocess.run([platform_utils.bin_path("fpcalc"), "-raw", "-json", path],
                         capture_output=True, text=True, check=True).stdout
    ref = np.array(json.loads(raw)["fingerprint"], dtype=np.int64).astype(np.uint32)
    dec = chromaprint.decompress(fp)
    assert np.array_equal(ref, dec)
    assert chromaprint.similarity(ref, dec) == 1.0
