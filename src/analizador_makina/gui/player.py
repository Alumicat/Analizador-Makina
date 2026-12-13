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


IDLE_TEXT = "Ningún tema sonando · pulsa ▷ en una fila para escucharla"
ACCENT = "#ffb000"
PLAYER_STYLE = f"""
#PlayerBar {{ background: #16181d; border-top: 3px solid {ACCENT}; }}
#PlayerBar QLabel {{ color: #f2f2f2; font-size: 15px; }}
#PlayerBar QLabel#time {{ color: {ACCENT}; font-size: 17px; font-weight: bold; font-family: Consolas, monospace; }}
#PlayerBar QLabel#name {{ font-weight: bold; }}
#PlayerBar QPushButton {{ background: {ACCENT}; color: #111; border: none; border-radius: 8px;
                          font-size: 22px; font-weight: bold; min-width: 52px; min-height: 48px; padding: 0 10px; }}
#PlayerBar QPushButton:hover {{ background: #ffc940; }}
#PlayerBar QPushButton:pressed {{ background: #d99500; }}
#PlayerBar QPushButton:disabled {{ background: #555; color: #999; }}
#PlayerBar QPushButton#goto {{ font-size: 15px; }}
#PlayerBar QSlider::groove:horizontal {{ height: 12px; background: #3a3d45; border-radius: 6px; }}
#PlayerBar QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 6px; }}
#PlayerBar QSlider::handle:horizontal {{ background: #ffffff; width: 22px; margin: -6px 0; border-radius: 11px; }}
#PlayerBar QSlider#vol::groove:horizontal {{ height: 8px; }}
#PlayerBar QSlider#vol::handle:horizontal {{ width: 16px; margin: -5px 0; border-radius: 8px; }}
"""


class PlayerBar(QWidget):
    listened_reached = Signal(int)   # track_id
    error = Signal(str)
    goto_requested = Signal(int)     # track_id del tema que suena
    track_started = Signal(int)
    track_stopped = Signal()
    playing_changed = Signal(bool)   # suena (True) o en pausa/parado (False)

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

        self.setObjectName("PlayerBar")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(PLAYER_STYLE)
        self.setMinimumHeight(72)
        self.btn_play = QPushButton("▶")
        self.btn_play.setToolTip("Reproducir / pausa (barra espaciadora)")
        self.btn_play.clicked.connect(self.toggle)
        self.slider = JumpSlider(Qt.Horizontal)
        self.slider.setRange(0, 0)
        self.slider.sliderMoved.connect(self.player.setPosition)
        self.slider.setMinimumHeight(28)
        self.btn_stop = QPushButton("■")
        self.btn_stop.setToolTip("Parar")
        self.btn_stop.clicked.connect(self.stop_track)
        self.btn_goto = QPushButton("⌖ Ir al tema")
        self.btn_goto.setObjectName("goto")
        self.btn_goto.setToolTip("Selecciona en la tabla el tema que suena, aunque esté oculto por filtros o fuera de la vista")
        self.btn_goto.setEnabled(False)
        self.btn_goto.clicked.connect(lambda: self.track_id is not None and self.goto_requested.emit(self.track_id))
        self.lbl_time = QLabel("0:00 / 0:00")
        self.lbl_time.setObjectName("time")
        self.lbl_time.setMinimumWidth(130)
        self.lbl_time.setAlignment(Qt.AlignCenter)
        self.lbl_name = QLabel(IDLE_TEXT)
        self.lbl_name.setObjectName("name")
        self.lbl_name.setMinimumWidth(200)
        self.lbl_name.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.vol = QSlider(Qt.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setValue(volume)
        self.vol.setFixedWidth(110)
        self.vol.setObjectName("vol")
        self.vol.setToolTip("Volumen")
        self.vol.valueChanged.connect(lambda v: self.audio.setVolume(v / 100.0))

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(10)
        lay.addWidget(self.btn_play)
        lay.addWidget(self.btn_stop)
        lay.addWidget(self.btn_goto)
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
        self.btn_goto.setEnabled(True)
        self.track_started.emit(track_id)

    def toggle(self):
        from PySide6.QtMultimedia import QMediaPlayer

        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
        elif self.track_id is not None:
            self.player.play()

    def stop_track(self):
        """Botón Parar: deja de sonar y quita el resaltado."""
        self.stop()
        self.track_id = None
        self.btn_goto.setEnabled(False)
        self.lbl_name.setText(IDLE_TEXT)
        self.lbl_time.setText("0:00 / 0:00")
        self.track_stopped.emit()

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

        playing = state == QMediaPlayer.PlayingState
        self.btn_play.setText("⏸" if playing else "▶")
        self.playing_changed.emit(playing)

    def is_playing(self) -> bool:
        from PySide6.QtMultimedia import QMediaPlayer

        return self.player.playbackState() == QMediaPlayer.PlayingState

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
