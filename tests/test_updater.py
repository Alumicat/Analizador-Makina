"""Actualizador: consulta, descarga verificada y simulación completa de una actualización."""
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import zipfile

import pytest

from analizador_makina import config, db, library, updater


class FakeResp:
    def __init__(self, status=200, data=None, content=b"", text=""):
        self.status_code, self._data, self.content, self.text = status, data, content, text
        self.headers = {"Content-Length": str(len(content))}

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def iter_content(self, n):
        for i in range(0, len(self.content), n):
            yield self.content[i:i + n]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeSession:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, **kw):
        self.calls.append((url, kw.get("headers", {})))
        r = self.routes.get(url)
        if isinstance(r, Exception):
            raise r
        return r


def release_json(version="0.2.1"):
    name = f"AnalizadorMakina-{version}-windows.zip"
    return {"tag_name": f"v{version}", "body": "## Novedades\n- Cambio visible", "html_url": "https://x/rel",
            "assets": [{"name": name, "browser_download_url": f"https://dl/{name}", "size": 10},
                       {"name": name + ".sha256", "browser_download_url": f"https://dl/{name}.sha256"}]}


def test_versions_and_release_parsing():
    assert updater.is_newer("0.2.1", "0.2.0") and updater.is_newer("v1.0.0", "0.9.9")
    assert not updater.is_newer("0.2.0", "0.2.0") and not updater.is_newer("basura", "0.2.0")
    rel = updater.parse_release(release_json())
    assert rel.version == "0.2.1" and rel.sha_url.endswith(".sha256") and "Cambio visible" in rel.notes


def test_check_throttle_offline_and_user_agent():
    cfg = config.load()
    s = FakeSession({updater.API_LATEST: FakeResp(data=release_json("9.9.9"))})
    rel = updater.check(cfg, session=s)
    assert rel and rel.version == "9.9.9"
    assert s.calls[0][1]["User-Agent"].startswith("AnalizadorMakina/")
    assert updater.check(cfg, session=s) is None and len(s.calls) == 1   # menos de 24 h: no consulta
    cfg.last_update_check = time.time() - 25 * 3600
    off = FakeSession({updater.API_LATEST: ConnectionError("sin red")})
    assert updater.check(cfg, session=off) is None                         # sin red: silencio
    with pytest.raises(ConnectionError):
        updater.check(cfg, session=off, force=True)                        # manual: se informa
    same = FakeSession({updater.API_LATEST: FakeResp(data=release_json(updater.__version__))})
    assert updater.check(cfg, session=same, force=True) is None
    cfg.check_updates = False
    assert updater.check(cfg, session=s) is None


def _zip_bytes(files: dict, top="AnalizadorMakina") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(f"{top}/{name}" if top else name, data)
    return buf.getvalue()


def test_download_verify_and_extract(tmp_path):
    payload = _zip_bytes({updater.EXE_NAME: b"exe nuevo", "VERSION.txt": "0.2.1", "_internal/lib.dll": b"x"})
    sha = hashlib.sha256(payload).hexdigest()
    s = FakeSession({"https://dl/z.zip": FakeResp(content=payload)})
    z = updater.download("https://dl/z.zip", str(tmp_path / "z.zip"), session=s)
    updater.verify(z, updater.parse_sha_file(f"{sha}  AnalizadorMakina-0.2.1-windows.zip\n"))
    with pytest.raises(updater.UpdateError):
        updater.verify(z, "0" * 64)
    app = tmp_path / "AnalizadorMakina"
    app.mkdir()
    new = updater.extract(z, str(app))
    assert os.path.basename(os.path.dirname(new)) == "AnalizadorMakina.nueva"
    assert open(os.path.join(new, "VERSION.txt")).read() == "0.2.1"
    # ruta maliciosa dentro del zip
    bad = tmp_path / "malo.zip"
    bad.write_bytes(_zip_bytes({"../../fuera.txt": b"x", updater.EXE_NAME: b"e"}, top=None))
    with pytest.raises(updater.UpdateError):
        updater.extract(str(bad), str(app))
    assert not (tmp_path / "fuera.txt").exists()


def _install(folder, version, extra=None):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / updater.EXE_NAME).write_text(f"programa {version}")
    (folder / "VERSION.txt").write_text(version)
    (folder / "_internal").mkdir(exist_ok=True)
    (folder / "_internal" / "base.dll").write_text(f"dll {version}")
    for k, v in (extra or {}).items():
        (folder / k).write_text(v)


def _tree(folder):
    return {os.path.relpath(os.path.join(r, f), folder): open(os.path.join(r, f), "rb").read()
            for r, _, fs in os.walk(folder) for f in fs}


@pytest.fixture
def user_data():
    """Base de datos del usuario con datos reales en la carpeta de datos (fuera de la app)."""
    conn = db.connect(library.db_path())
    tid = db.insert_track(conn, {"identity": "h1", "path": "/m/a.mp3", "folder": "/m", "filename": "a.mp3"})
    db.set_field(conn, tid, "year", 1996, "manual")
    db.set_comment(conn, tid, "de mi colección")
    db.set_listened(conn, [tid], True)
    conn.close()
    with open(library.db_path(), "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _db_hash():
    with open(library.db_path(), "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def test_full_update_simulation(tmp_path, user_data):
    app = tmp_path / "Programas" / "AnalizadorMakina"
    _install(app, "0.2.0", {"LEEME.md": "viejo"})
    old_tree = _tree(app)
    payload = _zip_bytes({updater.EXE_NAME: "programa 0.2.1", "VERSION.txt": "0.2.1",
                          "_internal/base.dll": "dll 0.2.1", "_internal/nueva.dll": "nueva"})
    (tmp_path / "u.zip").write_bytes(payload)
    new_dir = updater.extract(str(tmp_path / "u.zip"), str(app))
    # la "app vieja" es un proceso que se cierra al poco
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.5)"])
    threading.Thread(target=proc.wait, daemon=True).start()     # que no quede zombi (somos su padre)
    launched, tested = [], []
    res = updater.apply_update(str(app), new_dir, pid=proc.pid,
                               selftest=lambda d: (tested.append(d) or True, "ok"),
                               launch=launched.append, sleep=lambda s: None)
    assert res["ok"] and res["from"] == "0.2.0" and res["to"] == "0.2.1" and not res["rolled_back"]
    assert proc.poll() is not None                       # esperó a que la app se cerrara
    assert (app / "VERSION.txt").read_text() == "0.2.1"
    assert (app / "_internal" / "nueva.dll").exists()
    assert not (app / "LEEME.md").exists()              # lo que ya no existe en la nueva no se queda
    assert _tree(updater.sibling(str(app), ".anterior")) == old_tree   # copia de la versión previa
    assert tested == [os.path.normpath(str(app))] and launched == [os.path.join(os.path.normpath(str(app)),
                                                                                updater.EXE_NAME)]
    assert _db_hash() == user_data                      # los datos del usuario, intactos
    r = updater.pop_result()
    assert r["ok"] and "0.2.1" in r["message"] and updater.pop_result() is None
    updater.cleanup_staging(str(app))
    assert not os.path.exists(updater.sibling(str(app), ".nueva"))
    # la app sigue abriendo la base de datos con todo
    conn = db.connect(library.db_path())
    t = conn.execute("SELECT * FROM tracks").fetchone()
    assert (t["year"], t["year_src"], t["comment"], t["listened"]) == (1996, "manual", "de mi colección", 1)


def test_update_rolls_back_when_selftest_fails(tmp_path, user_data):
    app = tmp_path / "AnalizadorMakina"
    _install(app, "0.2.0")
    old_tree = _tree(app)
    (tmp_path / "u.zip").write_bytes(_zip_bytes({updater.EXE_NAME: "rota", "VERSION.txt": "0.2.1"}))
    new_dir = updater.extract(str(tmp_path / "u.zip"), str(app))
    launched = []
    res = updater.apply_update(str(app), new_dir, selftest=lambda d: (False, "modelo_yamnet: fallo"),
                               launch=launched.append, sleep=lambda s: None)
    assert not res["ok"] and res["rolled_back"]
    assert _tree(app) == old_tree                       # vuelve exactamente la anterior
    assert launched                                      # y se reabre (la anterior)
    assert _db_hash() == user_data
    assert "restaurado" in updater.pop_result()["message"]


def test_update_retries_locked_files(tmp_path, monkeypatch):
    app = tmp_path / "AnalizadorMakina"
    _install(app, "0.2.0")
    (tmp_path / "u.zip").write_bytes(_zip_bytes({updater.EXE_NAME: "nuevo", "VERSION.txt": "0.2.1"}))
    new_dir = updater.extract(str(tmp_path / "u.zip"), str(app))
    real_move = shutil.move
    fails = {"n": 0}

    def flaky_move(s, d):
        if os.path.basename(s) == updater.EXE_NAME and fails["n"] < 3:
            fails["n"] += 1
            raise PermissionError(32, "El proceso no tiene acceso al archivo porque está siendo utilizado")
        return real_move(s, d)

    monkeypatch.setattr(updater.shutil, "move", flaky_move)
    res = updater.apply_update(str(app), new_dir, selftest=lambda d: (True, ""), sleep=lambda s: None)
    assert res["ok"] and fails["n"] == 3 and (app / "VERSION.txt").read_text() == "0.2.1"


def test_update_gives_up_cleanly_if_always_locked(tmp_path, monkeypatch):
    app = tmp_path / "AnalizadorMakina"
    _install(app, "0.2.0")
    old_tree = _tree(app)
    (tmp_path / "u.zip").write_bytes(_zip_bytes({updater.EXE_NAME: "nuevo", "VERSION.txt": "0.2.1"}))
    new_dir = updater.extract(str(tmp_path / "u.zip"), str(app))

    def locked_copy(*a, **k):
        raise PermissionError(32, "bloqueado")

    monkeypatch.setattr(updater.shutil, "copy2", locked_copy)
    res = updater.apply_update(str(app), new_dir, selftest=lambda d: (True, ""), sleep=lambda s: None)
    assert not res["ok"] and "anterior sigue instalada" in res["message"]
    assert _tree(app) == old_tree


@pytest.mark.skipif(sys.platform == "win32", reason="ejecutable de prueba como script de shell")
def test_run_selftest_uses_exit_code_and_isolated_data(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    exe = app / updater.EXE_NAME
    exe.write_text('#!/bin/sh\n[ -n "$ANALIZADOR_SELFTEST_QUIET" ] || exit 3\n'
                   'case "$ANALIZADOR_DATA_DIR" in *am_update_selftest_*) ;; *) exit 4;; esac\n'
                   'echo \'{"ok": true}\' > "$3"\nexit 0\n')
    exe.chmod(0o755)
    ok, detail = updater.run_selftest(str(app))
    assert ok and json.loads(detail)["ok"]
    exe.write_text("#!/bin/sh\nexit 1\n")
    assert updater.run_selftest(str(app))[0] is False


def test_launch_helper_runs_new_exe_from_staging(tmp_path):
    calls = []
    updater.launch_helper(str(tmp_path / "x.nueva" / "AnalizadorMakina"), str(tmp_path / "x"),
                          popen=lambda args, **kw: calls.append((args, kw)))
    args, kw = calls[0]
    assert args[0].endswith(updater.EXE_NAME) and ".nueva" in args[0]
    assert args[1:4] == ["--aplicar-actualizacion", "--destino", str(tmp_path / "x")]
    assert kw["cwd"].endswith("AnalizadorMakina")
