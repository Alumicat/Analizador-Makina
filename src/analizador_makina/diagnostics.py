"""Exportar datos de diagnóstico del detector melodía/vocal (sin audio ni rutas).

Archivo .zip con:
- diagnostico.json: versión, modelo, umbrales y, por tema, un identificador
  anónimo (hash), el tipo y el género del usuario (los de su sección de
  calibración o, fuera de las referencias, los confirmados), la sección, el BPM
  del análisis, la predicción de tipo y su probabilidad, el género que sugeriría
  el audio (si hay modelo activo), y por segmento su posición relativa y sus
  características de voz.
- embeddings.npy: los embeddings YAMNet de cada segmento (float16), en el orden
  de diagnostico.json ("seg_index").

No incluye nombres de archivo, rutas, artistas, títulos ni comentarios. El
identificador es un SHA-256 de la huella de contenido con una sal aleatoria por
exportación, así que no permite reconocer el archivo.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import time
import zipfile

import numpy as np

from . import __version__, calibration, db, genre_model, library, vocal


def export(conn, cfg, path: str, include_unlabeled: bool = False) -> dict:
    clf = library.load_classifier()
    gmodel = genre_model.load_active()
    salt = os.urandom(16).hex()
    tracks, embs = [], []
    rows = conn.execute("""SELECT t.id, t.identity, t.vtype, t.vtype_src, t.is_reference, t.duration, t.vocal_prob,
                                  t.genre, t.genre_src, t.ref_genre, t.ref_type, a.bpm_raw, a.vocal_features, a.embedding, a.seg_embeddings, a.seg_features, a.seg_positions,
                                  a.analysis_version
                           FROM tracks t JOIN analysis a ON a.track_id=t.id
                           WHERE t.status='ok' AND a.embedding IS NOT NULL""").fetchall()
    for r in rows:
        ver = db.verified_fields(conn, r["id"])
        if r["is_reference"]:
            label = r["ref_type"] if r["ref_type"] in calibration.TYPES else None
            glabel = r["ref_genre"] if label else None
        else:
            label = r["vtype"] if (("vtype" in ver or r["vtype_src"] in db.MANUAL_SOURCES)
                                   and r["vtype"] in ("melodia", "vocal")) else None
            glabel = r["genre"] if ("genre" in ver or r["genre_src"] in db.MANUAL_SOURCES) else None
        if label is None and not include_unlabeled:
            continue
        inp = library.track_inputs_from_row(r)
        bpm = library.analysis_bpm(r["bpm_raw"], cfg)
        gpred = gmodel.predict(genre_model.inputs_with_bpm(inp, bpm)) if gmodel is not None else None
        prob = vocal.predict_track(clf, inp) if clf is not None else None
        segs = db.segs_from_blob(r["seg_embeddings"])
        if segs is None:        # análisis antiguo: un único "segmento" con la media
            segs = db.emb_from_blob(r["embedding"]).reshape(1, -1)
            seg_feats = [json.loads(r["vocal_features"] or "{}")]
            seg_pos = None
        else:
            seg_feats = json.loads(r["seg_features"] or "[]")
            seg_pos = json.loads(r["seg_positions"] or "null")
        dur = r["duration"] or 0
        seg_list = []
        for k in range(len(segs)):
            seg_prob = clf.predict_proba(inp["segs"][k]) if (clf is not None and inp.get("segs")) else None
            seg_list.append({
                "seg_index": len(embs),
                "posicion_relativa": round(seg_pos[k][0] / dur, 3) if (seg_pos and dur) else None,
                "caracteristicas": seg_feats[k] if k < len(seg_feats) else {},
                "probabilidad": seg_prob,
            })
            embs.append(np.asarray(segs[k], np.float16))
        tracks.append({
            "id": hashlib.sha256((salt + r["identity"]).encode()).hexdigest()[:16],
            "tipo_usuario": label,
            "genero_usuario": glabel,
            "seccion": calibration.section_name(r["ref_genre"], r["ref_type"]) if r["is_reference"] else None,
            "referencia": bool(r["is_reference"]),
            "bpm": bpm,
            "genero_prediccion": gpred[0] if gpred else None,
            "prediccion": vocal.decide(prob, cfg.vocal_threshold, cfg.doubt_low, cfg.doubt_high),
            "probabilidad": prob,
            "version_analisis": r["analysis_version"],
            "caracteristicas_tema": json.loads(r["vocal_features"] or "{}"),
            "segmentos": seg_list,
        })
    meta = {
        "formato": 2,
        "app": __version__,
        "fecha": time.strftime("%Y-%m-%d"),
        "modelo": None if clf is None else {"descripcion": clf.description, "agregacion": clf.aggregation,
                                            "entrenado_con": clf.trained_on},
        "modelo_genero": None if gmodel is None else {"descripcion": gmodel.description, "generos": gmodel.genres},
        "generos": calibration.section_genres(cfg),
        "umbral": cfg.vocal_threshold, "dudoso": [cfg.doubt_low, cfg.doubt_high],
        "ventanas": {"posiciones": cfg.fragment_positions, "segundos": cfg.fragment_seconds},
        "caracteristicas": vocal.FEATURE_NAMES,
        "temas": tracks,
    }
    buf = io.BytesIO()
    np.save(buf, np.array(embs, np.float16) if embs else np.zeros((0, vocal.EMB_DIM), np.float16))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("diagnostico.json", json.dumps(meta, ensure_ascii=False))
        z.writestr("embeddings.npy", buf.getvalue())
        z.writestr("LEEME.txt", "Datos de diagnóstico de Ordena tu música (Analizador Makina). Sin audio, rutas ni nombres de archivo.\n")
    return {"temas": len(tracks), "segmentos": len(embs),
            "etiquetados": sum(1 for t in tracks if t["tipo_usuario"])}


def load(path: str) -> tuple[list[dict], list[int], list[str]]:
    """Lee un archivo exportado: (entradas del clasificador por tema, etiquetas, ids).
    Solo los temas con tipo del usuario."""
    with zipfile.ZipFile(path) as z:
        meta = json.loads(z.read("diagnostico.json"))
        embs = np.load(io.BytesIO(z.read("embeddings.npy"))).astype(np.float32)
    inputs, labels, ids = [], [], []
    for t in meta["temas"]:
        if t["tipo_usuario"] not in ("melodia", "vocal"):
            continue
        segs = [s for s in t["segmentos"]]
        seg_e = np.array([embs[s["seg_index"]] for s in segs])
        seg_f = [s["caracteristicas"] for s in segs]
        inp = vocal.track_inputs(t["caracteristicas_tema"], seg_e.mean(axis=0), seg_f if len(segs) > 1 else None,
                                 seg_e if len(segs) > 1 else None)
        inputs.append(inp)
        labels.append(1 if t["tipo_usuario"] == "vocal" else 0)
        ids.append(t["id"])
    return inputs, labels, ids
