"""Panel de detalle del tema seleccionado: datos con su origen, candidatas de año y comentario."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
                               QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from .. import db, platform_utils, review
from ..musical_key import camelot_name
from .table_model import TYPE_LABELS, fmt_duration, year_origin

SOURCE_NAMES = {"acoustid": "AcoustID", "musicbrainz": "MusicBrainz", "discogs": "Discogs",
                "filename": "Nombre de archivo"}


class DetailPanel(QWidget):
    changed = Signal(int)            # track_id modificado
    play_requested = Signal(int)
    open_requested = Signal(int)
    reanalyze_requested = Signal(int)
    reidentify_requested = Signal(int)

    def __init__(self, conn, parent=None):
        super().__init__(parent)
        self.conn = conn
        self.track_id: int | None = None
        lay = QVBoxLayout(self)
        self.lbl_title = QLabel("Selecciona un tema")
        self.lbl_title.setWordWrap(True)
        self.lbl_title.setStyleSheet("font-size: 14px; font-weight: bold")
        self.lbl_title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.lbl_title)
        form = QFormLayout()
        self.fields = {}
        for key, label in [("year", "Año"), ("vtype", "Tipo"), ("bpm", "BPM"), ("musical_key", "Tono"),
                           ("duration", "Duración"), ("quality", "Calidad"), ("path", "Archivo"),
                           ("status", "Estado")]:
            w = QLabel("")
            w.setWordWrap(True)
            w.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.fields[key] = w
            form.addRow(label + ":", w)
        lay.addLayout(form)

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
        b2 = QPushButton("Reintentar año online")
        b2.clicked.connect(lambda: self.track_id and self.reidentify_requested.emit(self.track_id))
        row2.addWidget(b1)
        row2.addWidget(b2)
        lay.addLayout(row2)
        lay.addStretch(1)
        self.setEnabled(False)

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
            return
        t = dict(t)
        ver = db.verified_fields(self.conn, track_id)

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

    def _use_candidate(self):
        from ..online.identify import choose_candidate

        r = self.cands.currentRow()
        if self.track_id is None or r < 0 or r >= len(self._cand_rows):
            return
        choose_candidate(self.conn, self.track_id, self._cand_rows[r]["id"])
        self.changed.emit(self.track_id)
        self.show_track(self.track_id)

    def _accept_best(self):
        if self.track_id is None:
            return
        review.accept_best(self.conn, [self.track_id])
        self.changed.emit(self.track_id)
        self.show_track(self.track_id)

    def _open_candidate(self, row, _col):
        if 0 <= row < len(self._cand_rows) and self._cand_rows[row]["url"]:
            platform_utils.open_url(self._cand_rows[row]["url"])

    def _save_comment(self):
        if self.track_id is None:
            return
        db.set_comment(self.conn, self.track_id, self.comment.toPlainText())
        self.changed.emit(self.track_id)
