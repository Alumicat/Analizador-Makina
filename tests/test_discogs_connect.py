"""Conectar Discogs: token en almacén seguro, migración desde texto plano,
detección en el portapapeles, validación y revalidación al arrancar."""
import json
import os
import sys

import pytest

from analizador_makina import config, credentials, discogs_account, platform_utils

TOKEN = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcd"   # 40 caracteres, inventado


def test_looks_like_token():
    assert discogs_account.looks_like_token(TOKEN)
    assert discogs_account.looks_like_token("  " + TOKEN + "\n")
    assert not discogs_account.looks_like_token("hola que tal")
    assert not discogs_account.looks_like_token("https://www.discogs.com/settings/developers")
    assert not discogs_account.looks_like_token("abc123")
    assert not discogs_account.looks_like_token(TOKEN[:20] + " " + TOKEN[20:])


def test_secret_roundtrip_and_never_in_config():
    cfg = config.load()
    discogs_account.save_token(cfg, TOKEN, "usuario", discogs_account.STATUS_CONNECTED)
    assert discogs_account.get_token() == TOKEN
    with open(config.config_path(), encoding="utf-8") as fh:
        text = fh.read()
    assert TOKEN not in text and "discogs_token" not in text
    assert json.loads(text)["discogs_user"] == "usuario"
    assert discogs_account.status_text(cfg) == "Discogs: conectado como usuario"
    discogs_account.forget(cfg)
    assert discogs_account.get_token() == ""
    assert "sin conectar" in discogs_account.status_text(cfg)


def test_migrates_plaintext_token():
    with open(config.config_path(), "w", encoding="utf-8") as fh:
        json.dump({"discogs_token": TOKEN, "volume": 33}, fh)
    cfg = config.load()
    assert cfg.volume == 33
    assert discogs_account.migrate_plaintext(cfg) is True
    assert discogs_account.get_token() == TOKEN
    with open(config.config_path(), encoding="utf-8") as fh:
        assert TOKEN not in fh.read()
    assert discogs_account.migrate_plaintext(config.load()) is False


def test_invalid_token_not_used():
    cfg = config.load()
    discogs_account.save_token(cfg, TOKEN, "", discogs_account.STATUS_INVALID)
    assert discogs_account.usable_token(cfg) == ""
    discogs_account.set_status(cfg, discogs_account.STATUS_UNCHECKED)
    assert discogs_account.usable_token(cfg) == TOKEN


@pytest.mark.skipif(sys.platform != "win32", reason="Administrador de credenciales: solo Windows")
def test_windows_credential_manager():
    name = "prueba_" + os.urandom(4).hex()
    credentials.set_secret(name, TOKEN + "ñ")
    try:
        assert credentials.get_secret(name) == TOKEN + "ñ"
        assert not os.path.exists(os.path.join(platform_utils.data_dir(), "credenciales_desarrollo.json"))
    finally:
        credentials.delete_secret(name)
    assert credentials.get_secret(name) is None
    credentials.delete_secret(name)      # borrar lo que no existe no falla


def test_check_identity_states():
    from analizador_makina.online import discogs
    from analizador_makina.online.http import ServiceError

    class C:
        def __init__(self, result):
            self.result = result

        def request_json(self, *a, **k):
            if isinstance(self.result, Exception):
                raise self.result
            return self.result

    assert discogs.check_identity(C({"username": "pepe"}), TOKEN) == ("ok", "pepe", "Conectado como pepe")
    assert discogs.check_identity(C(ServiceError("x", 401)), TOKEN)[0] == "invalid"
    assert discogs.check_identity(C(ServiceError("x", 503)), TOKEN)[0] == "error"
    assert discogs.check_identity(C(OSError("sin red")), TOKEN)[0] == "error"


# ------------------------------------------------------------------ interfaz
class FakeWorker:
    """Sustituye la consulta real: responde según el token."""
    answers = {}

    def __init__(self, token, parent=None):
        from PySide6.QtCore import QObject, Signal

        class _S(QObject):
            done = Signal(str, str, str)
            finished = Signal()
        self._s = _S()
        self.done = self._s.done
        self.finished = self._s.finished
        self.token = token

    def start(self):
        state, user = self.answers.get(self.token, ("invalid", ""))
        self.done.emit(state, user, "Conectado como " + user if state == "ok" else "rechazado")

    def isRunning(self):
        return False


def test_wizard_detects_clipboard_and_saves(qapp, monkeypatch):
    from PySide6.QtGui import QGuiApplication

    from analizador_makina.gui import discogs_wizard

    monkeypatch.setattr(discogs_wizard, "IdentityWorker", FakeWorker)
    FakeWorker.answers = {TOKEN: ("ok", "makinero")}
    QGuiApplication.clipboard().setText("texto normal")
    cfg = config.load()
    dlg = discogs_wizard.ConnectDiscogsDialog(cfg)
    got = []
    dlg.connected.connect(got.append)
    dlg._clipboard_changed()
    assert got == []                                     # texto normal: no hace nada
    QGuiApplication.clipboard().setText(TOKEN)
    dlg._clipboard_changed()
    assert got == ["makinero"]
    assert "Conectado como makinero" in dlg.result.text()
    assert discogs_account.get_token() == TOKEN
    assert config.load().discogs_status == discogs_account.STATUS_CONNECTED
    assert dlg.btn_done.isVisibleTo(dlg) and dlg.btn_disconnect.isVisibleTo(dlg)
    # al cerrar deja de vigilar el portapapeles
    dlg.reject()
    assert dlg._clip is None and not dlg._poll.isActive()
    dlg.disconnect_account()
    assert discogs_account.get_token() == ""


def test_wizard_invalid_and_offline(qapp, monkeypatch):
    from analizador_makina.gui import discogs_wizard

    monkeypatch.setattr(discogs_wizard, "IdentityWorker", FakeWorker)
    other = "Z" * 40
    FakeWorker.answers = {TOKEN: ("invalid", ""), other: ("error", "")}
    cfg = config.load()
    dlg = discogs_wizard.ConnectDiscogsDialog(cfg, watch_clipboard=False)
    dlg.edit.setText(TOKEN)
    dlg.check_now()
    assert "❌" in dlg.result.text() and discogs_account.get_token() == ""
    dlg.edit.setText(other)
    dlg.check_now()
    assert dlg.btn_save_later.isVisibleTo(dlg)           # sin conexión: ofrece guardar
    dlg._save_unchecked()
    assert discogs_account.get_token() == other
    assert cfg.discogs_status == discogs_account.STATUS_UNCHECKED
    dlg.reject()


def test_startup_wizard_and_revalidation(qapp, monkeypatch):
    from analizador_makina.gui import main_window

    opened = []
    monkeypatch.setattr(main_window.FirstRunDialog, "exec", lambda self: 0)
    monkeypatch.setattr(main_window.ConnectDiscogsDialog, "exec", lambda self: opened.append(1) or 0)
    monkeypatch.setattr(main_window, "IdentityWorker", FakeWorker)
    cfg = config.load()
    w = main_window.MainWindow(cfg)
    w._startup()
    assert opened == [1] and cfg.discogs_wizard_shown       # primer arranque: se abre
    w._startup()
    assert opened == [1]                                    # "Más tarde": no vuelve a abrirse solo
    # token revocado: la revalidación lo detecta y muestra el aviso de reconectar
    discogs_account.save_token(cfg, TOKEN, "pepe", discogs_account.STATUS_CONNECTED)
    FakeWorker.answers = {TOKEN: ("invalid", "")}
    w.revalidate_discogs()
    assert cfg.discogs_status == discogs_account.STATUS_INVALID
    assert w.discogs_banner.isVisibleTo(w)
    # sin conexión: se conserva todo
    discogs_account.set_status(cfg, discogs_account.STATUS_CONNECTED, "pepe")
    FakeWorker.answers = {TOKEN: ("error", "")}
    w.revalidate_discogs()
    assert cfg.discogs_status == discogs_account.STATUS_CONNECTED and discogs_account.get_token() == TOKEN
    assert not w.discogs_banner.isVisibleTo(w)
    w.close()
