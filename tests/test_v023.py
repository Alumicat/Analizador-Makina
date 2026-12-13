"""Pruebas de las correcciones de la 0.2.3."""
import logging
import threading
import time

import pytest
import requests

from analizador_makina import config, db, library, scanner
from analizador_makina.gui import workers
from analizador_makina.online import http
from analizador_makina.online.identify import Identifier

MB_URL = "https://musicbrainz.org/ws/2/x"


def _fake_mp3(path):
    path.write_bytes(b"ID3" + b"\x00" * 64)


def _two_folders(tmp_path, files=("uno.mp3", "dos.mp3")):
    """Carpetas a y b; en cada una el archivo indicado (None: vacía)."""
    out = []
    for name, fname in zip(("a", "b"), files):
        d = tmp_path / name
        d.mkdir()
        if fname:
            _fake_mp3(d / fname)
        out.append(d)
    return out


def _run_scan(folders):
    w = workers.ScanWorker([str(f) for f in folders])
    got = []
    w.finished_scan.connect(got.append)
    w.run()   # en este hilo: basta para probar la lógica
    return got[0]


# ------------------------------------------------------------------ escaneo
def test_scan_worker_varias_carpetas_sin_keyerror(tmp_path, caplog):
    """0.2.0-0.2.2: scan_folder devuelve la clave 'retry' y el hilo de escaneo no la
    tenía en su total: KeyError tras la primera carpeta, que dejaba sin escanear las demás."""
    a, b = _two_folders(tmp_path)
    with caplog.at_level(logging.ERROR, logger="analizador.workers"):
        total = _run_scan([a, b])
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR], caplog.text
    assert total["new"] == 2 and "retry" in total
    conn = db.connect(library.db_path())
    paths = {r["path"] for r in conn.execute("SELECT path FROM tracks")}
    conn.close()
    assert any(p.endswith("uno.mp3") for p in paths) and any(p.endswith("dos.mp3") for p in paths)


def test_un_error_en_una_carpeta_no_corta_las_demas(tmp_path, monkeypatch):
    a, b = _two_folders(tmp_path, files=(None, "dos.mp3"))
    real = scanner.scan_folder

    def flaky(conn, folder, **kw):
        if folder == str(a):
            raise PermissionError("acceso denegado")
        return real(conn, folder, **kw)
    monkeypatch.setattr(workers.scanner, "scan_folder", flaky)
    total = _run_scan([a, b])
    assert total["new"] == 1 and total["folder_errors"] == 1


# ------------------------------------------------------------------ carpetas en la ventana
class _NoScan:
    """Sustituye al hilo de escaneo: anota las carpetas y no arranca nada."""

    def __init__(self, folders, parent=None):
        self.started.append(list(folders))
        self.progress = self.finished_scan = self
        self._stop = threading.Event()

    def connect(self, *_):
        pass

    def start(self):
        pass

    def isRunning(self):
        return False

    def stop(self):
        pass

    def wait(self, *_):
        return True


@pytest.fixture
def window(qapp, monkeypatch):
    from analizador_makina.gui import main_window as mw

    for name in ("warning", "information"):
        monkeypatch.setattr(mw.QMessageBox, name, lambda *a, **k: None)
    monkeypatch.setattr(mw.QMessageBox, "question", lambda *a, **k: mw.QMessageBox.Yes)
    monkeypatch.setattr(_NoScan, "started", [], raising=False)
    monkeypatch.setattr(mw, "ScanWorker", _NoScan)
    cfg = config.load()
    cfg.first_run_done = True
    cfg.online_enabled = False
    w = mw.MainWindow(cfg)
    w._startup = lambda: None
    yield mw, w
    w.close()


def test_escanear_todo_con_una_carpeta_desaparecida(window, tmp_path):
    ok = tmp_path / "ok"
    ok.mkdir()
    conn = db.connect(library.db_path())
    db.add_folder(conn, str(tmp_path / "desconectada"))
    db.add_folder(conn, str(ok))
    conn.close()
    mw, w = window
    w.start_scan_and_analysis(None)
    assert _NoScan.started == [[str(ok)]]


def test_todas_las_carpetas(window, tmp_path):
    a, b = _two_folders(tmp_path)
    mw, w = window
    for f in (a, b):
        db.add_folder(w.conn, str(f))
        scanner.scan_folder(w.conn, str(f))
    w._reload_folders()
    w.model.reload()
    w.apply_filters()

    lst = w.folder_list
    assert lst.item(0).text() == mw.ALL_FOLDERS
    assert {lst.item(i).text() for i in (1, 2)} == {str(a), str(b)}
    assert w.btn_folder_filter.isHidden()

    w._filter_folder(str(a))
    assert w.proxy.rowCount() == 1 and not w.btn_folder_filter.isHidden()
    # doble clic en «Todas las carpetas»: vuelve a verse todo
    lst.itemDoubleClicked.emit(lst.item(0))
    assert w._folder_filter is None and w.proxy.rowCount() == 2 and w.btn_folder_filter.isHidden()

    # la ✕ quita solo el filtro de carpeta: el de texto sigue filtrando
    w._filter_folder(str(a))
    w.f_text.setText("dos")
    w.apply_filters()
    assert w.proxy.rowCount() == 0
    w.btn_folder_filter.click()
    assert w._folder_filter is None and w.f_text.text() == "dos" and w.proxy.rowCount() == 1

    # «Todas las carpetas» no se puede quitar ni analizar como si fuera una ruta
    lst.setCurrentRow(0)
    assert w._selected_folder() is None
    w.remove_folder()
    w.analyze_selected_folder()
    assert set(db.list_folders(w.conn)) == {str(a), str(b)}
    assert _NoScan.started == []
    lst.setCurrentRow(1)
    assert w._selected_folder() == lst.item(1).text()


# ------------------------------------------------------------------ reintentos HTTP
class _Resp:
    text = ""

    def __init__(self, status=200, payload=None, retry_after=None):
        self.status_code = status
        self._payload = payload if payload is not None else {}
        self.headers = {"Retry-After": retry_after} if retry_after is not None else {}

    def json(self):
        return self._payload


class _Session:
    """Responde siempre lo mismo y cuenta las peticiones."""
    headers = {}

    def __init__(self, **resp):
        self.resp = resp
        self.calls = 0

    def request(self, *a, **k):
        self.calls += 1
        return _Resp(**self.resp)


def _busy(retry_after="1"):
    return _Session(status=503, retry_after=retry_after)


class _RecLimiter:
    """Anota las pausas (Retry-After/espera creciente) y el descanso al rendirse."""

    def __init__(self):
        self.pauses = []

    def wait(self, **_):
        return True

    def pause(self, s):
        self.pauses.append(s)

    rest = pause


def _client(session, **kw):
    kw.setdefault("sleep", lambda s: None)
    return http.Client(db.connect(library.db_path()), session=session, **kw)


def test_reintentos_espaciados_y_pausa_al_rendirse():
    lim, s = _RecLimiter(), _busy("1")
    with pytest.raises(http.ServiceError):
        _client(s, backoff=2.0, giveup_pause=60.0).request_json("GET", MB_URL, limiter=lim)
    assert s.calls == 5
    # Retry-After: 1 es el mínimo; manda la espera creciente. Al rendirse, 60 s sin pedir.
    assert lim.pauses == [2.0, 4.0, 8.0, 16.0, 60.0]


def test_retry_after_mayor_que_la_espera_creciente():
    lim = _RecLimiter()
    with pytest.raises(http.ServiceError):
        _client(_busy("30"), backoff=2.0).request_json("GET", MB_URL, limiter=lim)
    assert lim.pauses[:2] == [30.0, 30.0] and lim.pauses[-1] == 60.0


def test_sin_limitador_las_esperas_van_a_sleep():
    slept = []
    with pytest.raises(http.ServiceError):
        _client(_busy("1"), backoff=2.0, use_limits=False, sleep=slept.append).request_json(
            "GET", MB_URL, limiter=None)
    assert slept == [2.0, 4.0, 8.0, 16.0]      # sin limitador compartido no hay descanso que dejar puesto


def test_retry_after_largo_sin_pausa_extra():
    lim = _RecLimiter()
    with pytest.raises(http.ServiceError) as e:
        _client(_busy("3600")).request_json("GET", MB_URL, limiter=lim)
    assert e.value.retry_after == 3600 and lim.pauses == []


def test_sin_red_no_pausa_el_servicio():
    class Down:
        headers = {}

        def request(self, *a, **k):
            raise requests.ConnectionError("sin red")
    lim = _RecLimiter()
    with pytest.raises(http.OfflineError):
        _client(Down()).request_json("GET", MB_URL, limiter=lim)
    assert lim.pauses == []


def test_consulta_manual_que_se_rinde_no_deja_descanso():
    lim = _RecLimiter()
    with pytest.raises(http.ServiceError):
        _client(_busy("1"), backoff=2.0, interactive=True).request_json("GET", MB_URL, limiter=lim)
    assert lim.pauses == [2.0, 4.0, 8.0, 16.0]


# ------------------------------------------------------------------ descanso del servicio
def test_descanso_no_bloquea_consultas_manuales():
    """El descanso de 60 s lo respeta la cola en segundo plano, no lo que pide el usuario a mano."""
    lim = http.RateLimiter(1000.0)
    lim.rest(30)
    t = time.monotonic()
    assert lim.wait(honor_rest=False) is True
    ok = _Session(payload={"ok": 1})
    assert _client(ok, interactive=True).request_json("GET", "https://api.discogs.com/x", limiter=lim) == {"ok": 1}
    assert time.monotonic() - t < 1


def test_descanso_se_interrumpe_al_cancelar():
    lim = http.RateLimiter(1000.0)
    lim.rest(30)
    t = time.monotonic()
    assert lim.wait(should_stop=lambda: True) is False
    with pytest.raises(http.Cancelled):
        _client(_busy(), should_stop=lambda: True).request_json("GET", MB_URL, limiter=lim)
    assert time.monotonic() - t < 1


def test_descanso_avisa_de_la_espera():
    lim = http.RateLimiter(1000.0)
    lim.rest(1.2)                           # solo se avisa de esperas de más de 1 s
    seen = []
    _client(_Session(), on_wait=lambda name, s: seen.append(name)).request_json("GET", MB_URL, limiter=lim)
    assert len(seen) == 1 and seen[0].startswith("MusicBrainz")


def test_cancelar_durante_el_descanso_deja_el_tema_pendiente(tmp_path, monkeypatch):
    conn = db.connect(library.db_path())
    _fake_mp3(tmp_path / "x.mp3")
    db.add_folder(conn, str(tmp_path))
    scanner.scan_folder(conn, str(tmp_path))
    tid = conn.execute("SELECT id FROM tracks").fetchone()[0]
    conn.execute("UPDATE tracks SET status='ok', analyzed=1 WHERE id=?", (tid,))
    db.enqueue(conn, [tid], "identify")
    conn.commit()
    cfg = config.load()
    cfg.online_enabled = True
    ident = Identifier(conn, cfg)
    ident.offline = False

    def boom(tid):
        raise http.Cancelled("cancelado")
    monkeypatch.setattr(ident, "identify_track", boom)
    before = conn.execute("SELECT year_status FROM tracks").fetchone()[0]
    stop = lambda: False   # noqa: E731
    assert ident.process_pending(should_stop=stop) == "detenido"
    assert conn.execute("SELECT year_status FROM tracks").fetchone()[0] == before
    assert conn.execute("SELECT COUNT(*) FROM queue WHERE task='identify'").fetchone()[0] == 1
    assert ident.client.should_stop is None     # la cancelación no se queda pegada al cliente
