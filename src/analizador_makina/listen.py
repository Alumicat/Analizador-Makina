"""Regla de "escuchado automático", sin dependencias de Qt para poder probarla.

Cuenta el tiempo SONANDO, no la posición: saltar al drop también cuenta, y
estar en pausa no. Si el usuario desmarca a mano el tema mientras suena, no se
vuelve a marcar solo hasta que empiece otra reproducción.
"""
from __future__ import annotations


class ListenTracker:
    def __init__(self, threshold_seconds: float = 15):
        self.threshold_ms = int(threshold_seconds * 1000)
        self.new_track()

    def new_track(self):
        self.played_ms = 0
        self.fired = False
        self.suppressed = False

    def feed(self, elapsed_ms: int, playing: bool) -> bool:
        """Devuelve True una sola vez, cuando se alcanza el umbral."""
        if not playing or self.fired or self.suppressed:
            return False
        # protección ante saltos raros del reloj (suspensión del PC)
        self.played_ms += max(0, min(int(elapsed_ms), 2000))
        if self.played_ms >= self.threshold_ms:
            self.fired = True
            return True
        return False

    def user_unmarked(self):
        self.suppressed = True

    def already_marked(self):
        self.fired = True
