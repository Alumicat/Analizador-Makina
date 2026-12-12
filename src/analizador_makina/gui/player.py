"""Reproductor integrado (barra fija abajo). Reproducir nunca modifica el archivo.

Motor: QMediaPlayer de Qt 6 (en Windows usa su propio FFmpeg, que lee mp3, flac,
wav, m4a y ogg). Si un formato fallara en algún PC, se decodifica a WAV temporal
con el ffmpeg incluido y se reproduce eso.
"""
from __future__ import annotations

import logging
import os
import subprocess
import tempfile

from PySide6.QtCore import QElapsedTimer, Qt, QTimer, QUrl, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSlider, QStyle, QWidget

from .. import platform_utils
from ..listen import ListenTracker

log = logging.getLogger("analizador.player")


class JumpSlider(QSlider):
    """Barra de progreso que salta directamente al punto donde se hace clic."""

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            val = QStyle.sliderValueFromPosition(self.minimum(), self.maximum(),
                                                 int(ev.position().x()), self.width())
            self.setValue(val)
            self.sliderMoved.emit(val)
        super().mousePressEvent(ev)


def _fmt(ms: int) -> str:
    s = max(ms, 0) // 1000
    return f"{s // 60}:{s % 60:02d}"


class PlayerBar(QWidget):
    listened_reached = Signal(int)   # track_id
    error = Signal(str)

    def __init__(self, listened_seconds: int = 15, volume: int = 80, parent=None):
        super().__init__(parent)
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.audio.setVolume(volume / 100.0)
        self.track_id: int | None = None
        self.path: str | None = None
        self._tmp_wav: str | None = None
        self._tried_fallback = False
        self.tracker = ListenTracker(listened_seconds)
        self._clock = QElapsedTimer()

        self.btn_play = QPushButton("▶")
        self.btn_play.setFixedWidth(40)
        self.btn_play.setToolTip("Reproducir / pausa (barra espaciadora)")
        self.btn_play.clicked.connect(self.toggle)
        self.slider = JumpSlider(Qt.Horizontal)
        self.slider.setRange(0, 0)
        self.slider.sliderMoved.connect(self.player.setPosition)
        self.lbl_time = QLabel("0:00 / 0:00")
        self.lbl_name = QLabel("Ningún tema")
        self.lbl_name.setMinimumWidth(200)
        self.lbl_name.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.vol = QSlider(Qt.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setValue(volume)
        self.vol.setFixedWidth(100)
        self.vol.setToolTip("Volumen")
        self.vol.valueChanged.connect(lambda v: self.audio.setVolume(v / 100.0))

        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.addWidget(self.btn_play)
        lay.addWidget(self.lbl_name, 2)
        lay.addWidget(self.slider, 5)
        lay.addWidget(self.lbl_time)
        lay.addWidget(QLabel("🔊"))
        lay.addWidget(self.vol)

        self.player.positionChanged.connect(self._on_pos)
        self.player.durationChanged.connect(lambda d: self.slider.setRange(0, int(d)))
        self.player.playbackStateChanged.connect(self._on_state)
        self.player.errorOccurred.connect(self._on_error)

        self._tick = QTimer(self)
        self._tick.setInterval(250)
        self._tick.timeout.connect(self._on_tick)
        self._tick.start()
        self._clock.start()

    # -- control
    def play_track(self, track_id: int, path: str, name: str):
        if not os.path.exists(path):
            self.error.emit(f"El archivo ya no está en su sitio:\n{path}")
            return
        self.stop()
        self.track_id, self.path = track_id, path
        self._tried_fallback = False
        self.tracker.new_track()
        self.lbl_name.setText(name)
        self.lbl_name.setToolTip(path)
        self.player.setSource(QUrl.fromLocalFile(path))
        self.player.play()

    def toggle(self):
        from PySide6.QtMultimedia import QMediaPlayer

        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
        elif self.track_id is not None:
            self.player.play()

    def stop(self):
        self.player.stop()
        self.player.setSource(QUrl())
        self._cleanup_tmp()

    def set_listened_seconds(self, s: int):
        self.tracker.threshold_ms = int(s) * 1000

    def user_unmarked(self, track_id: int):
        """El usuario desmarcó a mano el tema que suena: no se vuelve a marcar solo."""
        if track_id == self.track_id:
            self.tracker.user_unmarked()

    def user_marked(self, track_id: int):
        if track_id == self.track_id:
            self.tracker.already_marked()

    # -- eventos
    def _on_tick(self):
        from PySide6.QtMultimedia import QMediaPlayer

        elapsed = self._clock.restart()
        playing = self.player.playbackState() == QMediaPlayer.PlayingState
        if self.tracker.feed(elapsed, playing) and self.track_id is not None:
            self.listened_reached.emit(self.track_id)

    def _on_pos(self, pos):
        if not self.slider.isSliderDown():
            self.slider.setValue(int(pos))
        self.lbl_time.setText(f"{_fmt(pos)} / {_fmt(self.player.duration())}")

    def _on_state(self, state):
        from PySide6.QtMultimedia import QMediaPlayer

        self.btn_play.setText("⏸" if state == QMediaPlayer.PlayingState else "▶")

    def _on_error(self, err, msg=""):
        log.warning("Error del reproductor con %s: %s %s", self.path, err, msg)
        if not self._tried_fallback and self.path:
            self._tried_fallback = True
            wav = self._decode_to_wav(self.path)
            if wav:
                self.player.setSource(QUrl.fromLocalFile(wav))
                self.player.play()
                return
        self.error.emit(f"No se puede reproducir este archivo:\n{self.path}\n{msg}")

    def _decode_to_wav(self, path: str) -> str | None:
        """Plan B: ffmpeg incluido -> WAV temporal (el original no se toca)."""
        ff = platform_utils.bin_path("ffmpeg")
        if not ff:
            return None
        self._cleanup_tmp()
        fd, tmp = tempfile.mkstemp(suffix=".wav", prefix="analizador_")
        os.close(fd)
        try:
            subprocess.run([ff, "-nostdin", "-v", "error", "-y", "-i", path, "-vn", "-ac", "2", "-ar", "44100", tmp],
                           check=True, timeout=300, **platform_utils.subprocess_kwargs())
        except Exception as e:  # noqa: BLE001
            log.warning("ffmpeg no pudo decodificar para reproducir: %s", e)
            os.remove(tmp)
            return None
        self._tmp_wav = tmp
        return tmp

    def _cleanup_tmp(self):
        if self._tmp_wav:
            try:
                os.remove(self._tmp_wav)
            except OSError:
                pass
            self._tmp_wav = None

    def volume(self) -> int:
        return self.vol.value()
