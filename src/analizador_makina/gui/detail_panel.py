"""Panel de detalle del tema seleccionado: datos con su origen, tipo, género, búsqueda,
enlace de Discogs, candidatas de año y comentario."""
from __future__ import annotations

from urllib.parse import quote_plus

from PySide6.QtCore import QThread, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFormLayout, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from .. import APP_NAME, db, genres, platform_utils, review
from ..filename_parser import search_text
from ..musical_key import camelot_name
from .table_model import TYPE_LABELS, fmt_duration, year_origin

SOURCE_NAMES = {"acoustid": "AcoustID", "musicbrainz": "MusicBrainz", "discogs": "Discogs",
                "filename": "Nombre de archivo"}

# Búsquedas que se abren en el navegador del usuario: la app no consulta estas webs.
WEB_SEARCHES = (("bandcamp", "Bandcamp", "https://bandcamp.com/search?q={q}"),
                ("discogs", "Discogs", "https://www.discogs.com/search/?q={q}&type=all"),
                ("youtube", "YouTube", "https://www.youtube.com/results?search_query={q}"))


# Buscador del botón «Web» (Ajustes → General). Se abre en el navegador predeterminado del usuario.
SEARCH_ENGINES = (("google", "Google", "https://www.google.com/search?q={q}"),
                  ("bing", "Bing", "https://www.bing.com/search?q={q}"),
                  ("duckduckgo", "DuckDuckGo", "https://duckduckgo.com/?q={q}"),
                  ("brave", "Brave Search", "https://search.brave.com/search?q={q}"))


def web_search_url(site: str, text: str) -> str:
    tpl = next(t for k, _, t in WEB_SEARCHES + SEARCH_ENGINES if k == site)
    return tpl.format(q=quote_plus(text.strip()))


class DiscogsLinkWorker(QThread):
    """Consulta un enlace de Discogs en segundo plano (con su propia conexión a la BD)."""
    done = Signal(object, str)       # LinkInfo | None, mensaje de error

    def __init__(self, url: str, wanted_title: str | None, parent=None):
        super().__init__(parent)
        self.url, self.wanted = url, wanted_title

    def run(self):
        from .. import discogs_account, discogs_link, library
        from ..online.http import Client

        conn = db.connect(library.db_path())
        try:
            info = discogs_link.fetch(Client(conn, max_retries=2, interactive=True), discogs_account.get_token() or None,
                                      self.url, self.wanted)
            self.done.emit(info, "")
        except discogs_link.LinkError as e:
            self.done.emit(None, str(e))
        except Exception as e:  # noqa: BLE001
            self.done.emit(None, f"No se pudo consultar Discogs: {e}")
        finally:
            conn.close()


class TrackChoiceDialog(QDialog):
    """El lanzamiento tiene varias pistas: se propone la que más se parece al título."""

    def __init__(self, info, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Elegir la pista")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"<b>{info.artist}</b> — {info.url}<br>Este lanzamiento tiene {len(info.tracks)} "
                             "pistas. Está marcada la que más se parece al título del tema; cámbiala si no es."))
        self.list = QListWidget()
        best = max(range(len(info.tracks)), key=lambda i: info.tracks[i].score)
        for i, t in enumerate(info.tracks):
            txt = f"{t.position}  {t.title}" + (f"  ({t.artist})" if t.artist and t.artist != info.artist else "")
            txt += f"  {t.duration}" if t.duration else ""
            it = QListWidgetItem(("★ " if i == best else "") + txt)
            self.list.addItem(it)
        self.list.setCurrentRow(best)
        self.list.itemDoubleClicked.connect(lambda _it: self.accept())
        lay.addWidget(self.list)
        self.chk_master = QCheckBox("Usar el año de la primera edición (master)")
        self.chk_master.setChecked(True)
        self.has_master_choice = bool(info.master_year) and info.master_year != info.year
        self.chk_master.setVisible(self.has_master_choice)
        if self.has_master_choice:
            self.chk_master.setText(f"Usar el año de la primera edición ({info.master_year}) en vez del de "
                                    f"esta edición ({info.year or '—'})")
        lay.addWidget(self.chk_master)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Aplicar")
        bb.button(QDialogButtonBox.Cancel).setText("Cancelar")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(560, 420)


class DetailPanel(QWidget):
    changed = Signal(int)            # track_id modificado
    play_requested = Signal(int)
    open_requested = Signal(int)
    reanalyze_requested = Signal(int)
    reidentify_requested = Signal(int)

    def __init__(self, conn, cfg=None, parent=None):
        super().__init__(parent)
        self.conn = conn
        self.cfg = cfg
        self.track_id: int | None = None
        self._link_worker: DiscogsLinkWorker | None = None
        lay = QVBoxLayout(self)
        self.lbl_title = QLabel("Selecciona un tema")
        self.lbl_title.setWordWrap(True)
        self.lbl_title.setStyleSheet("font-size: 14px; font-weight: bold")
        self.lbl_title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.lbl_title)
        self.lbl_locked = QLabel("🔒 <b>Completo</b>: esta fila está bloqueada y no se puede editar. Para cambiarla, "
                                 "desmarca la casilla «Completo» en la tabla (pide confirmación).")
        self.lbl_locked.setWordWrap(True)
        self.lbl_locked.setStyleSheet("background:#eef1f6; color:#2f4f7f; padding:6px; border:1px solid #c5cfdd")
        self.lbl_locked.setVisible(False)
        lay.addWidget(self.lbl_locked)
        form = QFormLayout()
        self.fields = {}
        for key, label in [("year", "Año"), ("vtype", "Tipo"), ("genre", "Género"), ("label", "Sello"),
                           ("bpm", "BPM"), ("musical_key", "Tono"), ("duration", "Duración"),
                           ("quality", "Calidad"), ("path", "Archivo"), ("status", "Estado")]:
            w = QLabel("")
            w.setWordWrap(True)
            w.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.fields[key] = w
            form.addRow(label + ":", w)
            if key == "vtype":
                # B1: el tipo se corrige solo aquí, a propósito, con confirmación
                row = QHBoxLayout()
                self.cmb_type = QComboBox()
                self.cmb_type.addItem("Melodía", "melodia")
                self.cmb_type.addItem("Vocal", "vocal")
                self.btn_type = QPushButton("Cambiar tipo...")
                self.btn_type.setToolTip("Guarda el tipo elegido como dato manual (pide confirmación)")
                self.btn_type.clicked.connect(self._change_type)
                row.addWidget(self.cmb_type, 1)
                row.addWidget(self.btn_type)
                form.addRow("", row)
            if key == "genre":
                row = QHBoxLayout()
                self.cmb_genre = QComboBox()
                self.cmb_genre.setEditable(True)
                self.cmb_genre.setToolTip("Elige de tu lista (se edita en Ajustes) o escribe otro")
                self.btn_genre = QPushButton("Guardar")
                self.btn_genre.clicked.connect(self._save_genre)
                self.btn_genre_ok = QPushButton("✔ Confirmar")
                self.btn_genre_ok.setToolTip("Confirma el género sugerido tal cual")
                self.btn_genre_ok.clicked.connect(self._confirm_genre)
                row.addWidget(self.cmb_genre, 1)
                row.addWidget(self.btn_genre)
                row.addWidget(self.btn_genre_ok)
                form.addRow("", row)
        lay.addLayout(form)

        # B6: texto de búsqueda editable
        lay.addWidget(QLabel("<b>Texto de búsqueda</b> (artista - título, sin número de pista)"))
        srow = QHBoxLayout()
        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("Artista - Título")
        self.ed_search.returnPressed.connect(self._search_again)
        self.btn_search = QPushButton("Buscar de nuevo")
        self.btn_search.clicked.connect(self._search_again)
        srow.addWidget(self.ed_search, 1)
        srow.addWidget(self.btn_search)
        lay.addLayout(srow)
        lay.addWidget(QLabel("Buscar en la web (se abre en tu navegador):"))
        wrow = QGridLayout()
        self.web_buttons = []
        for key, label, _ in WEB_SEARCHES:
            b = QPushButton(label)
            b.setToolTip(f"Abre {label} en tu navegador con el texto de búsqueda. "
                         "Si encuentras el dato, escríbelo a mano.")
            b.clicked.connect(lambda _=False, k=key: self._open_web_search(k))
            wrow.addWidget(b, len(self.web_buttons) // 2, len(self.web_buttons) % 2)
            self.web_buttons.append(b)
        b = QPushButton("Web")
        b.setToolTip("Busca el texto en internet con el buscador elegido en Ajustes → General.")
        b.clicked.connect(lambda: self._open_web_search(getattr(self.cfg, "web_search_engine", None) or "google"))
        wrow.addWidget(b, 1, 1)
        self.web_buttons.append(b)
        lay.addLayout(wrow)
        self.lbl_search = QLabel("")
        self.lbl_search.setWordWrap(True)
        self.lbl_search.setStyleSheet("color:#777")
        lay.addWidget(self.lbl_search)

        # B4: enlace manual de Discogs
        lay.addWidget(QLabel("<b>Enlace de Discogs</b> (release o master)"))
        lrow = QHBoxLayout()
        self.ed_link = QLineEdit()
        self.ed_link.setPlaceholderText("https://www.discogs.com/release/123456-...")
        self.ed_link.returnPressed.connect(self._use_link)
        self.btn_link = QPushButton("Usar")
        self.btn_link.setToolTip("Toma año, artista, título y sello de esa ficha (origen: manual (Discogs))")
        self.btn_link.clicked.connect(self._use_link)
        lrow.addWidget(self.ed_link, 1)
        lrow.addWidget(self.btn_link)
        lay.addLayout(lrow)

        lay.addWidget(QLabel("<b>Candidatas de año</b> (doble clic abre la ficha online)"))
        self.cands = QTableWidget(0, 4)
        self.cands.setHorizontalHeaderLabels(["Año", "Fuente", "Edición", "Confianza"])
        self.cands.horizontalHeaderItem(3).setToolTip(
            "Confianza de la candidata. La primera fila es la mejor: la de más confianza y,\n"
            "si varias empatan, la edición más antigua.")
        self.cands.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.cands.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.cands.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.cands.verticalHeader().setVisible(False)
        self.cands.setMinimumHeight(110)
        self.cands.cellDoubleClicked.connect(self._open_candidate)
        lay.addWidget(self.cands, 2)
        crow = QHBoxLayout()
        self.btn_best = QPushButton("✔ Aceptar la mejor")
        self.btn_best.setToolTip("Acepta la candidata de la primera fila con un clic (queda como año manual)")
        self.btn_best.clicked.connect(self._accept_best)
        self.btn_use = QPushButton("Usar el año seleccionado")
        self.btn_use.clicked.connect(self._use_candidate)
        crow.addWidget(self.btn_best)
        crow.addWidget(self.btn_use)
        lay.addLayout(crow)

        lay.addWidget(QLabel("<b>Comentario</b>"))
        self.comment = QPlainTextEdit()
        self.comment.setPlaceholderText("Notas libres sobre el tema")
        self.comment.setMaximumHeight(90)
        lay.addWidget(self.comment)
        self.btn_save = QPushButton("Guardar comentario")
        self.btn_save.clicked.connect(self._save_comment)
        lay.addWidget(self.btn_save)

        row = QHBoxLayout()
        for text, sig in (("▶ Reproducir", self.play_requested), ("📁 Abrir carpeta", self.open_requested)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, s=sig: self.track_id and s.emit(self.track_id))
            row.addWidget(b)
        lay.addLayout(row)
        row2 = QHBoxLayout()
        b1 = QPushButton("Reanalizar")
        b1.setToolTip("Vuelve a analizar BPM, tono y tipo (los datos manuales se respetan)")
        b1.clicked.connect(lambda: self.track_id and self.reanalyze_requested.emit(self.track_id))
        b2 = QPushButton("Reintentar identificación")
        b2.clicked.connect(lambda: self.track_id and self.reidentify_requested.emit(self.track_id))
        row2.addWidget(b1)
        row2.addWidget(b2)
        lay.addLayout(row2)
        lay.addStretch(1)
        # C3: lo que se desactiva en una fila completa (reproducir y abrir carpeta siguen)
        self._edit_widgets = [self.cmb_type, self.btn_type, self.cmb_genre, self.btn_genre, self.btn_genre_ok,
                              self.ed_search, self.btn_search, self.ed_link, self.btn_link, self.cands,
                              self.btn_best, self.btn_use, self.btn_save, b1, b2]
        self.setEnabled(False)

    # ------------------------------------------------------------------ mostrar
    def _genre_list(self) -> list[str]:
        return list(getattr(self.cfg, "genres", None) or genres.DEFAULT_GENRES)

    def show_track(self, track_id: int | None):
        self.track_id = track_id
        t = db.get_track(self.conn, track_id) if track_id else None
        self.setEnabled(t is not None)
        if t is None:
            self.lbl_title.setText("Selecciona un tema")
            for w in self.fields.values():
                w.setText("")
            self.cands.setRowCount(0)
            self.comment.setPlainText("")
            self.ed_search.clear()
            self.ed_link.clear()
            self.lbl_search.setText("")
            return
        t = dict(t)
        ver = db.verified_fields(self.conn, track_id)
        locked = bool(t.get("locked"))

        def src(k):
            s = db.SOURCE_LABELS.get(t.get(f"{k}_src"), "")
            v = " · verificado" if k in ver else ""
            return f"  <span style='color:#777'>({s}{v})</span>" if s else ""

        self.lbl_title.setText(f"{t['artist'] or '¿Artista?'} — {t['title'] or t['filename']}")
        yr = "" if t["year"] is None else str(t["year"])
        origin = year_origin(t)
        warn = f"<br><span style='color:#b26a00'>⚠ {t['year_warning']}</span>" if t.get("year_warning") else ""
        self.fields["year"].setText(f"{yr or '—'}  <span style='color:#777'>({origin or 'pendiente'})</span>{warn}")
        prob = f" — prob. vocal {t['vocal_prob']*100:.0f} %" if t.get("vocal_prob") is not None else ""
        self.fields["vtype"].setText((TYPE_LABELS.get(t["vtype"]) or "Sin clasificar") + src("vtype") + prob)
        self.cmb_type.setCurrentIndex(1 if t["vtype"] == "vocal" else 0)
        g = t.get("genre") or ""
        sug = {"suggested": " <i>sugerido</i>", "audio_suggested": " <i>sugerido (audio)</i>"}.get(
            t.get("genre_src") or "", "")
        self.fields["genre"].setText((g or "—") + (sug or src("genre")))
        self.cmb_genre.blockSignals(True)
        self.cmb_genre.clear()
        items = self._genre_list()
        if g and g not in items:
            items.append(g)
        self.cmb_genre.addItems(items)
        self.cmb_genre.setCurrentText(g)
        self.cmb_genre.blockSignals(False)
        self.btn_genre_ok.setVisible(t.get("genre_src") in db.SUGGESTED_SOURCES)
        self.fields["label"].setText((t.get("label") or "—") + src("label"))
        self.fields["bpm"].setText(("—" if t["bpm"] is None else f"{t['bpm']:.2f}") + src("bpm"))
        k = t["musical_key"]
        self.fields["musical_key"].setText((f"{k} · {camelot_name(k)}" if k else "—") + src("musical_key"))
        self.fields["duration"].setText(fmt_duration(t["duration"]))
        q = [(t["ext"] or "").upper()]
        if t["bitrate"]:
            q.append(f"{t['bitrate']} kbps")
        if t["samplerate"]:
            q.append(f"{t['samplerate'] / 1000:g} kHz")
        if t["codec"]:
            q.append(str(t["codec"]))
        self.fields["quality"].setText(" · ".join(x for x in q if x))
        self.fields["path"].setText(t["path"])
        st = {"ok": "Correcto", "not_found": "No encontrado (el archivo ya no está en su ruta)",
              "error": "Error: " + (t.get("error") or "")}[t["status"]]
        self.fields["status"].setText(st)
        # texto de búsqueda: el del usuario o el que se usaría
        self.ed_search.setText(t.get("search_text") or search_text(t.get("artist"), t.get("title")))
        info = []
        if t.get("search_text"):
            info.append("Texto de búsqueda propio (manda sobre el nombre de archivo).")
        if t.get("last_search"):
            info.append(f"Última búsqueda: «{t['last_search']}»")
        if t.get("ident_error"):
            info.append(f"<span style='color:#b26a00'>⚠ {t['ident_error']}</span>")
        self.lbl_search.setText("<br>".join(info))
        self.ed_link.clear()
        self.cands.setRowCount(0)
        ranked = review.rank(db.get_candidates(self.conn, track_id))
        self._cand_rows = [c for _, c in ranked]
        self.cands.setRowCount(len(ranked))
        for i, (conf, c) in enumerate(ranked):
            rel = c["release"] or ""
            if c["artist"] or c["title"]:
                rel = f"{c['artist'] or ''} - {c['title'] or ''} · {rel}".strip(" ·-")
            vals = [str(c["year"]), SOURCE_NAMES.get(c["source"], c["source"]), rel, f"{conf * 100:.0f} %"]
            for j, v in enumerate(vals):
                it = QTableWidgetItem(("★ " if i == 0 and j == 0 else "") + v)
                if j == 2:
                    it.setToolTip(rel + (f"\n{c['url']}" if c["url"] else ""))
                self.cands.setItem(i, j, it)
        if ranked:
            self.cands.selectRow(0)
        self.btn_use.setEnabled(bool(ranked))
        self.btn_best.setEnabled(bool(ranked) and t["year_src"] not in ("manual", "discogs_manual"))
        self.comment.setPlainText(t["comment"] or "")
        self.lbl_locked.setVisible(locked)
        for w in self._edit_widgets:
            w.setEnabled(not locked)
        self.btn_use.setEnabled(not locked and bool(ranked))
        self.btn_best.setEnabled(not locked and bool(ranked) and t["year_src"] not in ("manual", "discogs_manual"))
        self.comment.setReadOnly(locked)

    def _blocked(self) -> bool:
        """Fila completa: no se edita (aviso y nada más)."""
        if self.track_id is not None and db.is_locked(self.conn, self.track_id):
            QMessageBox.information(self, APP_NAME, "Este tema está marcado como completo: desmárcalo en la "
                                    "columna «Completo» para editarlo.")
            self.show_track(self.track_id)
            return True
        return False

    # ------------------------------------------------------------------ tipo y género
    def _change_type(self):
        if self.track_id is None:
            return
        if self._blocked():
            return
        t = db.get_track(self.conn, self.track_id)
        new = self.cmb_type.currentData()
        cur = TYPE_LABELS.get(t["vtype"]) or "sin clasificar"
        if t["vtype"] == new and t["vtype_src"] == "manual":
            return
        if QMessageBox.question(
                self, APP_NAME, f"¿Cambiar el tipo de «{t['title'] or t['filename']}»?\n\n"
                f"Ahora: {cur}\nNuevo: {self.cmb_type.currentText()} (manual)\n\n"
                "Un dato manual no lo cambia ningún análisis posterior.") != QMessageBox.Yes:
            self.cmb_type.setCurrentIndex(1 if t["vtype"] == "vocal" else 0)
            return
        db.set_field(self.conn, self.track_id, "vtype", new, "manual")
        self._emit_changed()

    def _save_genre(self):
        if self.track_id is None:
            return
        if self._blocked():
            return
        g = self.cmb_genre.currentText().strip()
        db.set_field(self.conn, self.track_id, "genre", g or None, "manual")
        self._emit_changed()

    def _confirm_genre(self):
        if self.track_id is None:
            return
        if self._blocked():
            return
        genres.confirm(self.conn, self.track_id)
        self._emit_changed()

    # ------------------------------------------------------------------ búsqueda
    def _open_web_search(self, site: str):
        if not self.track_id:
            return
        text = self.ed_search.text().strip()
        if not text:
            t = db.get_track(self.conn, self.track_id)
            text = search_text(t["artist"], t["title"]) if t else ""
        if text:
            if site not in {k for k, _, _ in WEB_SEARCHES + SEARCH_ENGINES}:
                site = "google"
            QDesktopServices.openUrl(QUrl(web_search_url(site, text)))

    def _search_again(self):
        if self.track_id is None:
            return
        if self._blocked():
            return
        t = db.get_track(self.conn, self.track_id)
        text = self.ed_search.text().strip()
        default = search_text(t["artist"], t["title"])
        # solo se guarda si el usuario lo cambió (si no, sigue mandando el nombre/las etiquetas)
        value = text if (text and text != default) else None
        db.set_search_text(self.conn, self.track_id, value)
        self.reidentify_requested.emit(self.track_id)
        self.lbl_search.setText("Buscando de nuevo...")

    # ------------------------------------------------------------------ enlace de Discogs
    def _use_link(self):
        from ..discogs_link import LinkError, parse_url

        if self.track_id is None or (self._link_worker and self._link_worker.isRunning()) or self._blocked():
            return
        url = self.ed_link.text().strip()
        try:
            parse_url(url)
        except LinkError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        t = db.get_track(self.conn, self.track_id)
        self.btn_link.setEnabled(False)
        self.btn_link.setText("Consultando...")
        self._link_tid = self.track_id
        self._link_worker = DiscogsLinkWorker(url, t["title"], self)
        self._link_worker.done.connect(self._link_done)
        self._link_worker.start()

    def _link_done(self, info, error: str):
        from .. import discogs_link

        self.btn_link.setEnabled(True)
        self.btn_link.setText("Usar")
        if info is None:
            QMessageBox.warning(self, APP_NAME, error)
            return
        tid = self._link_tid
        track, use_master = None, True
        if len(info.tracks) == 1:
            track = info.tracks[0]
            if info.master_year and info.year and info.master_year != info.year:
                use_master = QMessageBox.question(
                    self, APP_NAME, f"Esta edición es de {info.year}, pero la primera edición (master) es de "
                    f"{info.master_year}.\n¿Usar {info.master_year}?") == QMessageBox.Yes
        elif info.tracks:
            dlg = TrackChoiceDialog(info, self)
            if not dlg.exec():
                return
            track = info.tracks[dlg.list.currentRow()]
            use_master = dlg.chk_master.isChecked() if dlg.has_master_choice else True
        try:
            applied = discogs_link.apply(self.conn, self.cfg, tid, info, track, use_master)
        except discogs_link.LinkError as e:          # la fila se marcó como completa mientras tanto
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        names = {"year": "Año", "artist": "Artista", "title": "Título", "label": "Sello", "genre": "Género sugerido"}
        msg = "\n".join(f"{names[k]}: {v}" for k, v in applied.items() if v)
        self.changed.emit(tid)
        if self.track_id == tid:
            self.show_track(tid)
        QMessageBox.information(self, APP_NAME, "Aplicado desde Discogs (origen: manual (Discogs)):\n\n" + msg)

    # ------------------------------------------------------------------ candidatas y comentario
    def _use_candidate(self):
        from ..online.identify import choose_candidate

        r = self.cands.currentRow()
        if self.track_id is None or r < 0 or r >= len(self._cand_rows) or self._blocked():
            return
        choose_candidate(self.conn, self.track_id, self._cand_rows[r]["id"])
        self._emit_changed()

    def _accept_best(self):
        if self.track_id is None:
            return
        if self._blocked():
            return
        review.accept_best(self.conn, [self.track_id])
        self._emit_changed()

    def _open_candidate(self, row, _col):
        if 0 <= row < len(self._cand_rows) and self._cand_rows[row]["url"]:
            platform_utils.open_url(self._cand_rows[row]["url"])

    def _save_comment(self):
        if self.track_id is None:
            return
        if self._blocked():
            return
        db.set_comment(self.conn, self.track_id, self.comment.toPlainText())
        self.changed.emit(self.track_id)

    def _emit_changed(self):
        self.changed.emit(self.track_id)
        self.show_track(self.track_id)
