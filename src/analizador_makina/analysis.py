"""Análisis de un tema: BPM, tonalidad, características de voz y huella.

Se ejecuta en procesos aparte (concurrent.futures) con prioridad baja. Cada
proceso carga YAMNet una sola vez. Solo se decodifican fragmentos del tema.
"""
from __future__ import annotations

import os
import time
import traceback

import numpy as np

from . import audio_io, chromaprint, musical_key, platform_utils, tempo, vocal

SR = 16000
_yamnet: vocal.Yamnet | None = None


def model_paths() -> tuple[str, str]:
    return (platform_utils.resource_path("models", "yamnet.onnx"),
            platform_utils.resource_path("models", "yamnet_class_map.csv"))


def worker_init(low_priority: bool = True) -> None:
    global _yamnet
    if low_priority:
        platform_utils.set_low_priority()
    m, c = model_paths()
    _yamnet = vocal.Yamnet(m, c, threads=1)


def get_yamnet() -> vocal.Yamnet:
    global _yamnet
    if _yamnet is None:
        m, c = model_paths()
        _yamnet = vocal.Yamnet(m, c, threads=1)
    return _yamnet


def analyze_file(track_id: int, path: str, duration: float | None, positions: list[float],
                 seconds: float, want_fingerprint: bool = True) -> dict:
    """Devuelve un dict con los resultados o con 'error'. Nunca lanza."""
    t0 = time.time()
    out: dict = {"track_id": track_id}
    _crash = os.environ.get("ANALIZADOR_TEST_CRASH_ON")  # solo para las pruebas automáticas
    if _crash and _crash in path:
        os._exit(3)
    try:
        if not duration:
            duration = audio_io.probe_duration(path) or 0.0
        segs, seg_pos = [], []
        for start, dur in audio_io.fragment_starts(duration, positions, seconds):
            y = audio_io.decode_segment(path, start, dur, SR)
            if len(y) > SR:
                segs.append(y)
                seg_pos.append([round(start, 2), round(dur, 2)])
        if not segs:
            raise audio_io.AudioError("No se pudo decodificar audio")
        bpm_raw, bpm_conf = tempo.estimate_tempo(segs, SR)
        key, key_conf = musical_key.estimate_key(segs, SR)
        yn = get_yamnet()
        frag_voice, embs, seg_embs, seg_feats = [], [], [], []
        for y in segs:
            scores, emb = yn.run(y)
            fv = yn.voice_tracks(scores)
            frag_voice.append(fv)
            if len(emb):
                embs.append(emb)
                seg_embs.append(emb.mean(axis=0))
                seg_feats.append(vocal.voice_features([fv]))
        feats = vocal.voice_features(frag_voice)
        emb_mean = np.concatenate(embs).mean(axis=0) if embs else None
        out.update(bpm_raw=bpm_raw, bpm_confidence=bpm_conf, key=key, key_confidence=key_conf,
                   vocal_features=feats, duration=duration,
                   embedding=emb_mean.astype(np.float32) if emb_mean is not None else None,
                   seg_embeddings=np.array(seg_embs, np.float32) if seg_embs else None,
                   seg_features=seg_feats, seg_positions=seg_pos[:len(seg_embs)])
        if want_fingerprint:
            try:
                fp, fp_dur = chromaprint.fpcalc(path)
                out.update(fingerprint=fp, fp_duration=fp_dur)
            except chromaprint.FpcalcError as e:
                out["fp_error"] = str(e)
    except Exception as e:  # noqa: BLE001 - un archivo malo no para el análisis
        out["error"] = f"{type(e).__name__}: {e}"
        out["traceback"] = traceback.format_exc(limit=3)
    out["seconds"] = time.time() - t0
    return out


def silence_selftest() -> dict:
    """Comprueba que el modelo carga y responde (para --selftest)."""
    yn = get_yamnet()
    scores, emb = yn.run(np.zeros(SR * 2, dtype=np.float32))
    return {"patches": int(scores.shape[0]), "classes": int(scores.shape[1]), "emb": int(emb.shape[1])}
