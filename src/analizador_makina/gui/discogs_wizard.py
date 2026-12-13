"""Asistente "Conectar Discogs".

- Se abre en el primer arranque y desde Ajustes / Ayuda.
- Botón para abrir la página de tokens de Discogs.
- Mientras la ventana está abierta (y solo entonces) vigila el portapapeles:
  si aparece algo con forma de token, lo prueba al momento.
- Validación inmediata con la consulta de identidad: "Conectado como <usuario>".
- Guarda el token en el Administrador de credenciales de Windows, nunca en texto plano.
- "Más tarde" cierra sin conectar: la app funciona igual sin Discogs.
"""
from __future__ import annotations

import hashlib

from PySide6.QtCore import QThread, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTextBrowser,
                               QVBoxLayout)

from .. import config as config_mod, credentials, db, discogs_account, library, platform_utils
from ..online.discogs import TOKEN_PAGE

STEPS = f"""
<p>Con Discogs la app encuentra el año de muchos más temas de makina y hardcore. Es <b>opcional</b>:
sin Discogs todo funciona igual, solo se identifican menos años.</p>
<ol>
<li>Pulsa <b>"Abrir Discogs"</b> e <b>inicia sesión</b> (si no tienes cuenta, crea una gratuita).</li>
<li>Ve a <b>Settings → Developers</b>. El botón abre directamente esa página:
<br><span style="color:#555">{TOKEN_PAGE}</span></li>
<li>Pulsa <b>"Generate new token"</b>.</li>
<li><b>Copia el token</b> (selecciónalo entero y pulsa Ctrl+C).</li>
</ol>
<p>No hace falta pegarlo: <b>mientras esta ventana esté abierta</b>, la app detecta el token al copiarlo
y lo comprueba con Discogs al momento. Si prefieres, también puedes pegarlo abajo con Ctrl+V.</p>
<p style="color:#555">El token es personal: no se lo des a nadie. Se guarda cifrado en el
<b>Administrador de credenciales de Windows</b> de tu usuario y solo se envía a Discogs.
Para anularlo, genera uno nuevo en la misma página de Discogs.<br>
Discogs permite unas 60 consultas por minuto: con miles de temas la búsqueda tarda, y se hace en
segundo plano.</p>
"""


class IdentityWorker(QThread):
    """Consulta de identidad en segundo plano: (estado, usuario, mensaje)."""
    done = Signal(str, str, str)

    def __init__(self, token: str, parent=None):
        super().__init__(parent)
        self.token = token

    def run(self):
        from ..online import discogs
        from ..online.http import Client

        conn = db.connect(library.db_path())
        try:
            state, user, msg = discogs.check_identity(Client(conn, max_retries=1, interactive=True), self.token)
        except Exception:  # noqa: BLE001
            state, user, msg = "error", "", "No se pudo comprobar con Discogs. Se reintentará."
        finally:
            conn.close()
        self.done.emit(state, user, msg)


_orphans: set = set()   # comprobaciones que siguen en curso tras cerrar la ventana


def _fingerprint(text: str) -> str:
    # para no repetir la prueba del mismo texto sin guardarlo en claro
    return hashlib.sha256(text.encode("utf-8", "ignore")).hexdigest()


class ConnectDiscogsDialog(QDialog):
    connected = Signal(str)       # usuario
    disconnected = Signal()

    def __init__(self, cfg: config_mod.Config, parent=None, watch_clipboard: bool = True):
        super().__init__(parent)
        self.cfg = cfg
        self.setWindowTitle("Conectar Discogs")
        self.resize(600, 600)
        self._worker: IdentityWorker | None = None
        self._pending_token = ""
        self._seen: set[str] = set()
        lay = QVBoxLayout(self)

        self.status = QLabel()
        self.status.setWordWrap(True)
        lay.addWidget(self.status)

        txt = QTextBrowser()
        txt.setHtml(STEPS)
        txt.setOpenExternalLinks(True)
        lay.addWidget(txt, 1)

        self.btn_open = QPushButton("🌐 Abrir Discogs (Settings → Developers)")
        self.btn_open.clicked.connect(lambda: platform_utils.open_url(TOKEN_PAGE))
        lay.addWidget(self.btn_open)

        row = QHBoxLayout()
        row.addWidget(QLabel("Token:"))
        self.edit = QLineEdit()
        self.edit.setEchoMode(QLineEdit.Password)
        self.edit.setPlaceholderText("Se rellena solo al copiarlo en Discogs (o pégalo con Ctrl+V)")
        self.edit.returnPressed.connect(self.check_now)
        row.addWidget(self.edit, 1)
        self.btn_check = QPushButton("Comprobar")
        self.btn_check.clicked.connect(self.check_now)
        row.addWidget(self.btn_check)
        lay.addLayout(row)

        self.result = QLabel("")
        self.result.setWordWrap(True)
        lay.addWidget(self.result)

        btns = QHBoxLayout()
        self.btn_disconnect = QPushButton("Desconectar")
        self.btn_disconnect.setToolTip("Borra el token del Administrador de credenciales")
        self.btn_disconnect.clicked.connect(self.disconnect_account)
        self.btn_save_later = QPushButton("Guardar y comprobar más tarde")
        self.btn_save_later.setVisible(False)
        self.btn_save_later.clicked.connect(self._save_unchecked)
        self.btn_later = QPushButton("Más tarde")
        self.btn_later.setToolTip("Cerrar sin conectar. Puedes hacerlo cuando quieras desde Ajustes.")
        self.btn_later.clicked.connect(self.reject)
        self.btn_done = QPushButton("Listo")
        self.btn_done.clicked.connect(self.accept)
        btns.addWidget(self.btn_disconnect)
        btns.addStretch(1)
        btns.addWidget(self.btn_save_later)
        btns.addWidget(self.btn_later)
        btns.addWidget(self.btn_done)
        lay.addLayout(btns)
        self._refresh_status()

        # vigilancia del portapapeles: solo mientras esta ventana existe y está abierta
        self._clip = QGuiApplication.clipboard() if watch_clipboard else None
        self._poll = QTimer(self)
        self._poll.setInterval(1000)       # respaldo por si el aviso del sistema no llega
        self._poll.timeout.connect(self._clipboard_changed)
        if self._clip is not None:
            self._clip.dataChanged.connect(self._clipboard_changed)
            self._poll.start()
            QTimer.singleShot(0, self._clipboard_changed)

    # -------------------------------------------------------------- estado
    def _refresh_status(self):
        has = bool(discogs_account.get_token())
        self.status.setText(f"<b>{discogs_account.status_text(self.cfg)}</b>")
        self.btn_disconnect.setVisible(has)
        connected = has and self.cfg.discogs_status == discogs_account.STATUS_CONNECTED
        self.btn_done.setVisible(connected)
        self.btn_later.setText("Cerrar" if connected else "Más tarde")
        self.btn_done.setDefault(connected)

    def _stop_watching(self):
        self._poll.stop()
        if self._clip is not None:
            try:
                self._clip.dataChanged.disconnect(self._clipboard_changed)
            except (RuntimeError, TypeError):
                pass
            self._clip = None

    def done(self, r):      # se llama al cerrar por cualquier vía
        self._stop_watching()
        w = self._worker
        if w is not None and w.isRunning():
            # no se puede destruir un hilo en marcha: se suelta y se descarta su resultado
            w.done.disconnect(self._checked)
            w.setParent(None)
            _orphans.add(w)
            w.finished.connect(lambda w=w: _orphans.discard(w))
        super().done(r)

    # -------------------------------------------------------------- portapapeles
    def _clipboard_changed(self):
        if self._clip is None or (self._worker is not None and self._worker.isRunning()):
            return
        text = (self._clip.text() or "").strip()
        if not discogs_account.looks_like_token(text):
            return
        fp = _fingerprint(text)
        if fp in self._seen:
            return
        self._seen.add(fp)
        if text == discogs_account.get_token() and self.cfg.discogs_status == discogs_account.STATUS_CONNECTED:
            return
        self.edit.setText(text)
        self._show("Token detectado en el portapapeles. Comprobando con Discogs…", "#555")
        self.raise_()
        self.activateWindow()
        self._start_check(text)

    # -------------------------------------------------------------- comprobación
    def check_now(self):
        token = self.edit.text().strip()
        if not token:
            self._show("Copia el token en Discogs o pégalo en el campo.", "#b00020")
            return
        self._seen.add(_fingerprint(token))
        self._show("Comprobando con Discogs…", "#555")
        self._start_check(token)

    def _start_check(self, token: str):
        self._pending_token = token
        self.btn_check.setEnabled(False)
        self.btn_save_later.setVisible(False)
        self._worker = IdentityWorker(token, self)
        self._worker.done.connect(self._checked)
        self._worker.start()

    def _checked(self, state: str, user: str, msg: str):
        self.btn_check.setEnabled(True)
        token, self._pending_token = self._pending_token, ""
        if state == "ok":
            try:
                discogs_account.save_token(self.cfg, token, user, discogs_account.STATUS_CONNECTED)
            except credentials.CredentialError as e:
                self._show(f"Discogs acepta el token, pero no se pudo guardar: {e}", "#b00020")
                return
            self.edit.clear()
            self._show(f"✅ Conectado como {user}. Token guardado en el {credentials.backend_name()}.",
                       "#1b7f2a")
            self._refresh_status()
            self.connected.emit(user)
        elif state == "invalid":
            self._show("❌ " + msg, "#b00020")
        else:
            self._pending_token = token
            self._show("⚠ " + msg + " Puedes guardarlo ahora y la app lo comprobará al volver la conexión.",
                       "#b26a00")
            self.btn_save_later.setVisible(True)

    def _save_unchecked(self):
        token = self._pending_token or self.edit.text().strip()
        if not token:
            return
        discogs_account.save_token(self.cfg, token, "", discogs_account.STATUS_UNCHECKED)
        self.btn_save_later.setVisible(False)
        self.edit.clear()
        self._show(f"Token guardado en el {credentials.backend_name()}. Se comprobará en el próximo arranque.",
                   "#555")
        self._refresh_status()

    def disconnect_account(self):
        discogs_account.forget(self.cfg)
        self._seen.clear()
        self._show("Discogs desconectado. El token se ha borrado de este PC.", "#555")
        self._refresh_status()
        self.disconnected.emit()

    def _show(self, text: str, color: str):
        self.result.setText(text)
        self.result.setStyleSheet(f"color: {color}; font-weight: bold")
