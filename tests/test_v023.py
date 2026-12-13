"""Pruebas de las correcciones de la 0.2.3."""
import logging

from analizador_makina import db, library


def _fake_mp3(path):
    path.write_bytes(b"ID3" + b"\x00" * 64)


def test_scan_worker_varias_carpetas_sin_keyerror(tmp_path, caplog):
    """0.2.0-0.2.2: scan_folder devuelve la clave 'retry' y el hilo de escaneo no la
    tenía en su total: KeyError tras la primera carpeta, que dejaba sin escanear las demás."""
    from analizador_makina.gui.workers import ScanWorker

    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    _fake_mp3(a / "uno.mp3")
    _fake_mp3(b / "dos.mp3")
    conn = db.connect(library.db_path())
    db.add_folder(conn, str(a))
    db.add_folder(conn, str(b))
    conn.close()

    w = ScanWorker([str(a), str(b)])
    got = []
    w.finished_scan.connect(got.append)
    with caplog.at_level(logging.ERROR, logger="analizador.workers"):
        w.run()   # en este hilo: basta para probar la lógica

    assert not [r for r in caplog.records if r.levelno >= logging.ERROR], caplog.text
    assert got and got[0]["new"] == 2
    assert "retry" in got[0]
    conn = db.connect(library.db_path())
    paths = {r["path"] for r in conn.execute("SELECT path FROM tracks")}
    conn.close()
    assert any(p.endswith("uno.mp3") for p in paths)
    assert any(p.endswith("dos.mp3") for p in paths)


def _window(monkeypatch):
    from analizador_makina import config
    from analizador_makina.gui import main_window

    monkeypatch.setattr(main_window.QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setattr(main_window.QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(main_window.QMessageBox, "question", lambda *a, **k: main_window.QMessageBox.Yes)
    cfg = config.load()
    cfg.first_run_done = True
    cfg.online_enabled = False
    return main_window, main_window.MainWindow(cfg)


class _NoScan:
    """Sustituye al hilo de escaneo: anota las carpetas y no arranca nada."""
    started = []

    def __init__(self, folders, parent=None):
        _NoScan.started.append(list(folders))
        self.progress = self.finished_scan = _Sig()
        self._stop = __import__("threading").Event()

    def start(self):
        pass

    def isRunning(self):
        return False

    def stop(self):
        pass

    def wait(self, *_):
        return True


class _Sig:
    def connect(self, *_):
        pass


def test_escanear_todo_con_una_carpeta_desaparecida(qapp, tmp_path, monkeypatch):
    ok = tmp_path / "ok"
    ok.mkdir()
    conn = db.connect(library.db_path())
    db.add_folder(conn, str(tmp_path / "desconectada"))
    db.add_folder(conn, str(ok))
    conn.close()
    mw, w = _window(monkeypatch)
    _NoScan.started = []
    monkeypatch.setattr(mw, "ScanWorker", _NoScan)
    w.start_scan_and_analysis(None)
    assert _NoScan.started == [[str(ok)]]
    w.close()


def test_todas_las_carpetas(qapp, tmp_path, monkeypatch):
    from analizador_makina import scanner

    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    _fake_mp3(a / "uno.mp3")
    _fake_mp3(b / "dos.mp3")
    conn = db.connect(library.db_path())
    for f in (a, b):
        db.add_folder(conn, str(f))
        scanner.scan_folder(conn, str(f))
    conn.close()
    mw, w = _window(monkeypatch)
    _NoScan.started = []
    monkeypatch.setattr(mw, "ScanWorker", _NoScan)
    w.f_missing.setChecked(True)

    lst = w.folder_list
    assert lst.item(0).text() == mw.ALL_FOLDERS
    assert {lst.item(i).text() for i in (1, 2)} == {str(a), str(b)}
    assert not w.btn_folder_filter.isVisible() or w.btn_folder_filter.isHidden()

    w._filter_folder(str(a))
    assert w.proxy.rowCount() == 1
    assert not w.btn_folder_filter.isHidden()
    # doble clic en «Todas las carpetas»: vuelve a verse todo
    lst.itemDoubleClicked.emit(lst.item(0))
    assert w._folder_filter is None and w.proxy.rowCount() == 2
    assert w.btn_folder_filter.isHidden()

    # la ✕ quita solo el filtro de carpeta, no los demás
    w._filter_folder(str(b))
    w.f_text.setText("dos")
    w.apply_filters()
    w.btn_folder_filter.click()
    assert w._folder_filter is None and w.f_text.text() == "dos"

    # «Todas las carpetas» no se puede quitar ni analizar como si fuera una ruta
    lst.setCurrentRow(0)
    assert w._selected_folder() is None
    w.remove_folder()
    w.analyze_selected_folder()
    assert set(db.list_folders(w.conn)) == {str(a), str(b)}
    assert _NoScan.started == []
    lst.setCurrentRow(1)
    assert w._selected_folder() == lst.item(1).text()
    w.close()


# ------------------------------------------------------------------ reintentos HTTP
class _Resp503:
    status_code = 503
    text = ""

    def __init__(self, retry_after):
        self.headers = {"Retry-After": retry_after} if retry_after is not None else {}

    def json(self):
        return {}


class _Always503:
    headers = {}

    def __init__(self, retry_after="1"):
        self.retry_after = retry_after
        self.calls = 0

    def request(self, *a, **k):
        self.calls += 1
        return _Resp503(self.retry_after)


class _RecLimiter:
    def __init__(self):
        self.pauses = []

    def wait(self):
        pass

    def pause(self, s):
        self.pauses.append(s)


def _client(session, **kw):
    from analizador_makina.online import http
    return http.Client(db.connect(library.db_path()), session=session, sleep=kw.pop("sleep", lambda s: None), **kw)


def test_reintentos_espaciados_y_pausa_al_rendirse():
    import pytest

    from analizador_makina.online import http
    lim = _RecLimiter()
    s = _Always503("1")
    with pytest.raises(http.ServiceError):
        _client(s, backoff=2.0, giveup_pause=60.0).request_json(
            "GET", "https://musicbrainz.org/ws/2/x", limiter=lim)
    assert s.calls == 5
    # Retry-After: 1 es el mínimo; manda la espera creciente. Al rendirse, 60 s sin pedir.
    assert lim.pauses == [2.0, 4.0, 8.0, 16.0, 60.0]


def test_retry_after_mayor_que_la_espera_creciente():
    import pytest

    from analizador_makina.online import http
    lim = _RecLimiter()
    with pytest.raises(http.ServiceError):
        _client(_Always503("30"), backoff=2.0).request_json("GET", "https://musicbrainz.org/ws/2/x", limiter=lim)
    assert lim.pauses[:2] == [30.0, 30.0] and lim.pauses[-1] == 60.0


def test_sin_limitador_las_esperas_van_a_sleep():
    import pytest

    from analizador_makina.online import http
    slept = []
    with pytest.raises(http.ServiceError):
        _client(_Always503("1"), backoff=2.0, use_limits=False, sleep=slept.append).request_json(
            "GET", "https://musicbrainz.org/ws/2/x", limiter=None)
    assert slept == [2.0, 4.0, 8.0, 16.0]      # sin limitador compartido no hay pausa que dejar puesta


def test_retry_after_largo_sin_pausa_extra():
    import pytest

    from analizador_makina.online import http
    lim = _RecLimiter()
    with pytest.raises(http.ServiceError) as e:
        _client(_Always503("3600")).request_json("GET", "https://musicbrainz.org/ws/2/x", limiter=lim)
    assert e.value.retry_after == 3600 and lim.pauses == []


def test_sin_red_no_pausa_el_servicio():
    import pytest
    import requests

    from analizador_makina.online import http

    class Down:
        headers = {}

        def request(self, *a, **k):
            raise requests.ConnectionError("sin red")
    lim = _RecLimiter()
    with pytest.raises(http.OfflineError):
        _client(Down()).request_json("GET", "https://musicbrainz.org/ws/2/x", limiter=lim)
    assert lim.pauses == []
