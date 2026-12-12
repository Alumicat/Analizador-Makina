"""Identidad del tema por contenido, no por ruta.

Se resume una parte del AUDIO (saltando las etiquetas ID3/APE, los bloques de
metadatos FLAC, el átomo moov de MP4...), junto con el tamaño de esa zona de
audio. Así la identidad no cambia si el archivo se mueve o se renombra, ni si
otro programa reescribe sus etiquetas. Como respaldo está la huella Chromaprint
(ver chromaprint.py).
"""
from __future__ import annotations

import hashlib
import os
import struct

BLOCK = 64 * 1024
POSITIONS = (0.10, 0.35, 0.60, 0.85)


def _syncsafe(b: bytes) -> int:
    return (b[0] << 21) | (b[1] << 14) | (b[2] << 7) | b[3]


def _skip_id3v2(fh, start: int) -> int:
    fh.seek(start)
    head = fh.read(10)
    if len(head) == 10 and head[:3] == b"ID3":
        size = _syncsafe(head[6:10]) + 10
        if head[5] & 0x10:
            size += 10
        return start + size
    return start


def _mp3_end(fh, size: int) -> int:
    end = size
    if end >= 128:
        fh.seek(end - 128)
        if fh.read(3) == b"TAG":
            end -= 128
    if end >= 32:
        fh.seek(end - 32)
        foot = fh.read(32)
        if foot[:8] == b"APETAGEX":
            tag_size = struct.unpack("<I", foot[12:16])[0]
            flags = struct.unpack("<I", foot[20:24])[0]
            end -= tag_size + (32 if flags & 0x80000000 else 0)
    return max(end, 0)


def _flac_start(fh, start: int) -> int:
    fh.seek(start)
    if fh.read(4) != b"fLaC":
        return start
    pos = start + 4
    while True:
        fh.seek(pos)
        h = fh.read(4)
        if len(h) < 4:
            return pos
        last = h[0] & 0x80
        length = (h[1] << 16) | (h[2] << 8) | h[3]
        pos += 4 + length
        if last:
            return pos


def _riff_data(fh, size: int) -> tuple[int, int] | None:
    fh.seek(0)
    head = fh.read(12)
    if head[:4] not in (b"RIFF", b"RF64") or head[8:12] != b"WAVE":
        return None
    pos = 12
    while pos + 8 <= size:
        fh.seek(pos)
        cid, clen = struct.unpack("<4sI", fh.read(8))
        if cid == b"data":
            return pos + 8, min(pos + 8 + clen, size)
        pos += 8 + clen + (clen & 1)
    return None


def _mp4_mdat(fh, size: int) -> tuple[int, int] | None:
    pos = 0
    while pos + 8 <= size:
        fh.seek(pos)
        h = fh.read(8)
        if len(h) < 8:
            break
        asize, atype = struct.unpack(">I4s", h)
        header = 8
        if asize == 1:
            asize = struct.unpack(">Q", fh.read(8))[0]
            header = 16
        elif asize == 0:
            asize = size - pos
        if asize < header:
            break
        if atype == b"mdat":
            return pos + header, min(pos + asize, size)
        pos += asize
    return None


def _ogg_audio_start(fh, size: int) -> int:
    """Primera página Ogg con granule > 0 (las de cabecera y comentarios tienen 0)."""
    pos = 0
    for _ in range(64):
        fh.seek(pos)
        h = fh.read(27)
        if len(h) < 27 or h[:4] != b"OggS":
            return 0
        granule = struct.unpack("<q", h[6:14])[0]
        nseg = h[26]
        segs = fh.read(nseg)
        body = sum(segs)
        if granule > 0:
            return pos
        pos += 27 + nseg + body
    return 0


def audio_region(path: str) -> tuple[int, int]:
    """(inicio, fin) de la zona de audio del archivo, sin etiquetas."""
    size = os.path.getsize(path)
    ext = os.path.splitext(path)[1].lower()
    with open(path, "rb") as fh:
        try:
            if ext == ".mp3":
                return _skip_id3v2(fh, 0), _mp3_end(fh, size)
            if ext == ".flac":
                return _flac_start(fh, _skip_id3v2(fh, 0)), size
            if ext == ".wav":
                r = _riff_data(fh, size)
                if r:
                    return r
            if ext in (".m4a", ".mp4", ".aac"):
                r = _mp4_mdat(fh, size)
                if r:
                    return r
            if ext == ".ogg":
                return _ogg_audio_start(fh, size), size
        except (struct.error, OSError, ValueError):
            pass
    return 0, size


def compute_identity(path: str) -> tuple[str, int]:
    """Devuelve (identidad, tamaño_de_audio). Lee como mucho 256 KB."""
    start, end = audio_region(path)
    if end <= start:
        start, end = 0, os.path.getsize(path)
    length = end - start
    h = hashlib.blake2b(digest_size=16)
    h.update(str(length).encode())
    with open(path, "rb") as fh:
        if length <= BLOCK * len(POSITIONS) * 2:
            fh.seek(start)
            h.update(fh.read(length))
        else:
            for p in POSITIONS:
                fh.seek(start + int((length - BLOCK) * p))
                h.update(fh.read(BLOCK))
    return h.hexdigest(), length
