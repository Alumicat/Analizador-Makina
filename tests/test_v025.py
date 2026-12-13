"""0.2.5: ninguna transacción de escritura abierta mientras se espera a la red."""
from analizador_makina import config, db, library
from analizador_makina.online import http, identify


class _Resp:
    def __init__(self, status, payload):
        self.status_code = status
        self.headers = {}
        self.text = str(payload)
        self._p = payload

    def json(self):
        return self._p


class _WatchSession:
    """Anota si la conexión tenía una transacción abierta en cada petición."""

    def __init__(self, conn, status=200, payload=None):
        self.conn, self.status, self.payload = conn, status, payload or {"recordings": []}
        self.headers = {}
        self.in_tx = []

    def request(self, method, url, **kw):
        self.in_tx.append(self.conn.in_transaction)
        return _Resp(self.status, self.payload)


def _identifier(status):
    conn = db.connect(library.db_path())
    tid = db.insert_track(conn, {"identity": "i", "path": "/m/a.mp3", "folder": "/m",
                                 "filename": "DJ X - Tema.mp3", "duration": 360.0})
    db.set_field(conn, tid, "artist", "DJ X", "filename")
    db.set_field(conn, tid, "title", "Tema", "filename")
    sess = _WatchSession(conn, status)
    client = http.Client(conn, session=sess, sleep=lambda s: None, backoff=0, use_limits=False)
    return conn, tid, sess, identify.Identifier(conn, config.Config(), client=client)


def test_text_search_runs_without_open_transaction():
    conn, tid, sess, ident = _identifier(200)
    ident.identify_track(tid)
    assert sess.in_tx and not any(sess.in_tx)
    assert db.get_track(conn, tid)["last_search"]


def test_503_retries_do_not_hold_the_database():
    conn, tid, sess, ident = _identifier(503)
    try:
        ident.identify_track(tid)
    except http.ServiceError:
        pass
    assert len(sess.in_tx) > 1 and not any(sess.in_tx)
