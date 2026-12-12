import os
import shutil
import subprocess
import sys

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from analizador_makina import platform_utils  # noqa: E402

FFMPEG = platform_utils.bin_path("ffmpeg")
HAS_FFMPEG = FFMPEG is not None


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    d = tmp_path / "datos_app"
    d.mkdir()
    monkeypatch.setenv("ANALIZADOR_DATA_DIR", str(d))
    # credenciales con un nombre propio de cada prueba: nunca las reales de la app
    monkeypatch.setenv("ANALIZADOR_CRED_PREFIX", f"AnalizadorMakinaPrueba-{os.urandom(6).hex()}/")
    yield d
    from analizador_makina import credentials
    try:
        credentials.delete_secret("discogs_token")
    except Exception:
        pass


def click_track(bpm: float, seconds: float = 30.0, sr: int = 16000, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * sr)) / sr
    y = np.zeros_like(t)
    beat = 60.0 / bpm
    kt = np.arange(int(0.12 * sr)) / sr
    kick = np.sin(2 * np.pi * (50 + 120 * np.exp(-kt * 30)) * kt) * np.exp(-kt * 18)
    hat = rng.standard_normal(int(0.03 * sr)) * np.exp(-np.arange(int(0.03 * sr)) / sr * 120) * 0.3
    for i in range(int(seconds / beat)):
        s = int(i * beat * sr)
        e = min(s + len(kick), len(y))
        y[s:e] += kick[: e - s]
        s2 = int((i + 0.5) * beat * sr)
        if s2 + len(hat) < len(y):
            y[s2:s2 + len(hat)] += hat
    for f in (220.0, 261.63, 329.63, 440.0):  # La menor
        y += 0.05 * np.sin(2 * np.pi * f * t)
    return (y * 0.5).astype(np.float32)


def write_audio(path: str, y: np.ndarray, sr: int = 16000, metadata: dict | None = None) -> str:
    """Escribe y codifica con ffmpeg según la extensión."""
    raw = path + ".f32"
    y.astype(np.float32).tofile(raw)
    cmd = [FFMPEG, "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", raw]
    for k, v in (metadata or {}).items():
        cmd += ["-metadata", f"{k}={v}"]
    ext = os.path.splitext(path)[1].lower()
    if ext == ".m4a":
        cmd += ["-c:a", "aac", "-b:a", "128k"]
    elif ext == ".ogg":
        cmd += ["-c:a", "libvorbis"] if _has_encoder("libvorbis") else ["-c:a", "vorbis", "-strict", "-2", "-ac", "2"]
    elif ext == ".mp3":
        cmd += ["-c:a", "libmp3lame", "-b:a", "192k"]
    cmd.append(path)
    subprocess.run(cmd, check=True)
    os.remove(raw)
    return path


_ENC = {}


def _has_encoder(name):
    if name not in _ENC:
        out = subprocess.run([FFMPEG, "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
        _ENC[name] = f" {name} " in out
    return _ENC[name]


@pytest.fixture(scope="session")
def music_folder(tmp_path_factory):
    """Carpeta de prueba con los 5 formatos, subcarpetas y un archivo corrupto."""
    if not HAS_FFMPEG:
        pytest.skip("ffmpeg no disponible")
    base = tmp_path_factory.mktemp("musica")
    sub = base / "Makina 1997"
    sub.mkdir()
    write_audio(str(base / "01 - DJ Prueba - Tema Uno (Original Mix).mp3"), click_track(175, 40),
                metadata={"artist": "DJ Prueba", "title": "Tema Uno", "date": "1997"})
    write_audio(str(sub / "Artista Dos - Tema Dos [FREE].flac"), click_track(140, 40, seed=1))
    write_audio(str(sub / "Tercero - Tema Tres.wav"), click_track(190, 40, seed=2))
    write_audio(str(base / "Cuarto - Tema Cuatro.m4a"), click_track(160, 40, seed=3),
                metadata={"artist": "Cuarto", "title": "Tema Cuatro"})
    write_audio(str(base / "Quinto - Tema Cinco.ogg"), click_track(200, 40, seed=4))
    (base / "Roto - Corrupto.mp3").write_bytes(b"esto no es audio" * 100)
    (base / "notas.txt").write_text("no es audio")
    return base


@pytest.fixture(scope="session")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app
