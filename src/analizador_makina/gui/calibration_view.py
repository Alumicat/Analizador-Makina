"""Vista «Calibración» (pestaña de la ventana principal): secciones por género y tipo.

Al ser una pestaña y no una ventana modal, la barra de reproducción sigue visible y
se pueden escuchar los temas mientras se revisan.
"""
from __future__ import annotations

import os

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout,
                               QHeaderView, QLabel, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
                               QScrollArea, QSplitter, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout,
                               QWidget)

from .. import AUDIO_EXTENSIONS, calibration, config as config_mod, db, genre_model, library, vocal
from . import icons

CAL_HELP = (
    "<b>Calibración por género y tipo.</b> Pon en cada sección temas tuyos que conozcas bien (lo ideal, 10 o más "
    "por sección, de épocas variadas). Añadir un tema a una sección le <b>confirma</b> su tipo y su género; "
    "moverlo los cambia; quitarlo de las referencias no lo borra de la biblioteca ni toca el archivo. "
    "Puedes arrastrar archivos desde el Explorador a una sección. Pulsa ▶ para escucharlos mientras revisas. "
    "<b>Reentrenar</b> mide el acierto solo con temas que el modelo no vio y no aplica nada sin tu confirmación. "
    "No mejora la identificación del año.")

BANNER_STYLE = "background:#fff4e5; color:#7a4a00; padding:6px; border:1px solid #f0c27a"
WARN_STYLE = "color:#b26a00"


def _name(r) -> str:
    a, t = r["artist"], r["title"]
    if a or t:
        return f"{a or '¿Artista?'} — {t or r['filename']}"
    return r["filename"]


def _audio_paths(urls) -> list[str]:
    out = []
    for u in urls:
        p = u.toLocalFile()
        if p and os.path.isfile(p) and p.lower().endswith(AUDIO_EXTENSIONS):
            out.append(p)
        elif p and os.path.isdir(p):
            for root, _dirs, files in os.walk(p):
                out += [os.path.join(root, f) for f in sorted(files) if f.lower().endswith(AUDIO_EXTENSIONS)]
    return out


class SectionBox(QGroupBox):
    """Una sección (género, tipo): botón Añadir, lista de temas, contador y aviso."""

    COLS = ["", "Artista — Título", "Estado", "", ""]

    def __init__(self, view: "CalibrationView", genre: str | None, vtype: str | None, rows: list):
        super().__init__(calibration.section_name(genre, vtype))
        self.view, self.genre, self.vtype = view, genre, vtype
        self.ids = [r["id"] for r in rows]
        self.setAcceptDrops(vtype is not None)
        lay = QVBoxLayout(self)
        head = QHBoxLayout()
        n = len(rows)
        self.lbl_count = QLabel(f"<b>{n}</b> tema{'s' if n != 1 else ''}")
        head.addWidget(self.lbl_count)
        self.lbl_warn = QLabel("")
        self.lbl_warn.setStyleSheet(WARN_STYLE)
        if vtype is not None and genre is not None and n < calibration.MIN_PER_SECTION:
            self.lbl_warn.setText(f"⚠ Menos de {calibration.MIN_PER_SECTION}: añade más")
        elif genre is None and vtype is not None:
            self.lbl_warn.setText("Temporal: asígnalos a su género (selecciona varios y «Mover a»)")
        elif vtype is None:
            self.lbl_warn.setText("Sin tipo confirmado: muévelos a su sección para usarlos")
        self.lbl_warn.setWordWrap(True)
        head.addWidget(self.lbl_warn, 1)
        lay.addLayout(head)
        btns = QHBoxLayout()
        if vtype is not None and genre is not None:
            b_add = QPushButton("Añadir temas de referencia ...")
            b_add.setToolTip("Elige uno o varios archivos (también puedes arrastrarlos aquí). No se mueven ni se copian.")
            b_add.clicked.connect(self._add)
            btns.addWidget(b_add)
        self.b_move = QToolButton()
        self.b_move.setText("Mover seleccionados a")
        self.b_move.setPopupMode(QToolButton.InstantPopup)
        self.b_move.setMenu(self._move_menu(lambda key: self.view.move(self.selected_ids(), key)))
        btns.addWidget(self.b_move)
        b_rm = QPushButton("Quitar seleccionados")
        b_rm.setToolTip("Dejan de ser referencia. Siguen en la biblioteca con sus datos; el archivo no se toca.")
        b_rm.clicked.connect(lambda: self.view.remove(self.selected_ids()))
        btns.addWidget(b_rm)
        btns.addStretch(1)
        lay.addLayout(btns)

        self.table = QTableWidget(len(rows), len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        for c, w in ((0, 36), (2, 150), (3, 90), (4, 70)):
            hh.setSectionResizeMode(c, QHeaderView.Fixed)
            self.table.setColumnWidth(c, w)
        for i, r in enumerate(rows):
            self.table.setCellWidget(i, 0, view.play_button(r["id"]))
            it = QTableWidgetItem(_name(r))
            it.setToolTip(r["path"])
            self.table.setItem(i, 1, it)
            st = QTableWidgetItem(self._status(r))
            if r["locked"]:
                st.setToolTip("Fila completa: no se puede mover a una sección de otro tipo o género")
            self.table.setItem(i, 2, st)
            mv = QToolButton()
            mv.setText("Mover a")
            mv.setPopupMode(QToolButton.InstantPopup)
            mv.setMenu(self._move_menu(lambda key, tid=r["id"]: self.view.move([tid], key)))
            self.table.setCellWidget(i, 3, mv)
            rm = QPushButton("Quitar")
            rm.setToolTip("Quitar de las referencias (no se borra de la biblioteca ni se toca el archivo)")
            rm.clicked.connect(lambda _=False, tid=r["id"]: self.view.remove([tid]))
            self.table.setCellWidget(i, 4, rm)
        visible = max(min(len(rows), 8), 2)
        self.table.setMinimumHeight(visible * 30 + 30)
        self.table.setMaximumHeight(max(min(len(rows), 12), 2) * 30 + 32)
        self.table.cellDoubleClicked.connect(lambda row, _c: self.view.play_requested.emit(self.ids[row]))
        lay.addWidget(self.table)

    def _status(self, r) -> str:
        parts = []
        if r["locked"]:
            parts.append("🔒 Completo")
        if r["status"] == "not_found":
            parts.append("No encontrado")
        elif r["status"] == "error":
            parts.append("Error al leer")
        elif not r["has_an"]:
            parts.append("Pendiente de análisis")
        else:
            parts.append("Analizado")
        if self.genre is None and r["genre"]:
            parts.append(f"género: {r['genre']}")
        return " · ".join(parts)

    def _move_menu(self, fn) -> QMenu:
        m = QMenu(self)
        for key in self.view.target_sections():
            if key == (self.genre, self.vtype):
                continue
            m.addAction(calibration.section_name(*key), lambda k=key: fn(k))
        return m

    def selected_ids(self) -> list[int]:
        return [self.ids[r] for r in sorted({i.row() for i in self.table.selectedIndexes()})]

    def _add(self):
        files, _ = QFileDialog.getOpenFileNames(self, f"Temas de referencia: {self.title()}", "",
                                                "Audio (*.mp3 *.flac *.wav *.m4a *.ogg)")
        if files:
            self.view.add_files(files, self.genre, self.vtype)

    # arrastrar y soltar desde el Explorador
    def dragEnterEvent(self, ev):
        if self.vtype is not None and ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dragMoveEvent(self, ev):
        if self.vtype is not None and ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        paths = _audio_paths(ev.mimeData().urls())
        if paths:
            ev.acceptProposedAction()
            self.view.add_files(paths, self.genre, self.vtype)


class CalibrationView(QWidget):
    play_requested = Signal(int)           # reproducir o pausar ese tema
    analyze_requested = Signal()
    reanalyze_requested = Signal(list)
    data_changed = Signal(int)
    settings_changed = Signal()
    show_requested = Signal(int)           # seleccionar el tema en la biblioteca

    def __init__(self, conn, cfg: config_mod.Config, parent=None):
        super().__init__(parent)
        self.conn, self.cfg = conn, cfg
        self.report: calibration.Report | None = None
        self._play_buttons: dict[int, list[QToolButton]] = {}
        self._playing: tuple[int | None, bool] = (None, False)
        self._icons = {k: icons.make_icon(k) for k in ("play", "pause")}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        h = QLabel(CAL_HELP)
        h.setWordWrap(True)
        outer.addWidget(h)
        self.banner = QLabel()
        self.banner.setWordWrap(True)
        self.banner.setStyleSheet(BANNER_STYLE)
        outer.addWidget(self.banner)

        split = QSplitter(Qt.Vertical)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        split.addWidget(self.scroll)

        bottom = QWidget()
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        b_train = QPushButton("Reentrenar")
        b_train.setToolTip("Entrena el detector de tipo con todas las secciones y el de género, y muestra el informe")
        b_train.clicked.connect(self.retrain)
        row.addWidget(b_train)
        b_rean = QPushButton("Reanalizar referencias")
        b_rean.setToolTip("Vuelve a analizar los temas de referencia (las filas completas se saltan)")
        b_rean.clicked.connect(self.reanalyze_refs)
        row.addWidget(b_rean)
        b_diag = QPushButton("Exportar datos de diagnóstico (sin audio)...")
        b_diag.setToolTip("Archivo comprimido con lo que mide el detector en cada ventana, tu tipo y tu género,\n"
                          "la predicción y la probabilidad. Sin audio, sin rutas ni nombres: ids anónimos.")
        b_diag.clicked.connect(self.export_diagnostics)
        row.addWidget(b_diag)
        row.addStretch(1)
        b_reset = QPushButton("Volver a valores por defecto")
        b_reset.clicked.connect(self.reset)
        row.addWidget(b_reset)
        bl.addLayout(row)
        self.txt = QPlainTextEdit()
        self.txt.setReadOnly(True)
        self.txt.setPlaceholderText("Pulsa «Reentrenar» para ver el informe.")
        f = self.txt.font()
        f.setFamily("Consolas")
        f.setStyleHint(QFont.StyleHint.Monospace)
        self.txt.setFont(f)
        bl.addWidget(self.txt, 2)
        bl.addWidget(QLabel("<b>Temas de referencia que el modelo no reconoce como de su sección</b> "
                            "(medido con temas apartados; escúchalos para revisarlos):"))
        self.mis = QTableWidget(0, 4)
        self.mis.setHorizontalHeaderLabels(["", "Artista — Título", "Sección", "El modelo dice"])
        self.mis.verticalHeader().setVisible(False)
        self.mis.verticalHeader().setDefaultSectionSize(30)
        self.mis.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.mis.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.mis.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.mis.setColumnWidth(0, 36)
        self.mis.setColumnWidth(2, 170)
        self.mis.setColumnWidth(3, 220)
        self.mis.cellDoubleClicked.connect(self._mis_double)
        bl.addWidget(self.mis, 1)
        self.chk_model = QCheckBox()
        self.chk_genre = QCheckBox()
        self.chk_bpm = QCheckBox()
        for c in (self.chk_model, self.chk_genre, self.chk_bpm):
            c.setVisible(False)
            bl.addWidget(c)
        self.btn_apply = QPushButton("Aplicar lo marcado")
        self.btn_apply.setEnabled(False)
        self.btn_apply.clicked.connect(self.apply)
        bl.addWidget(self.btn_apply)
        split.addWidget(bottom)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        outer.addWidget(split, 1)
        self._mis_ids: list[int] = []
        self._reload_timer = QTimer(self)
        self._reload_timer.setSingleShot(True)
        self._reload_timer.setInterval(800)
        self._reload_timer.timeout.connect(self.reload)
        self.reload()

    # ------------------------------------------------------------------ reproducción
    def play_button(self, tid: int) -> QToolButton:
        b = QToolButton()
        b.setAutoRaise(True)
        b.setIconSize(QSize(24, 24))
        b.setToolTip("Reproducir / pausa")
        b.clicked.connect(lambda _=False, t=tid: self.play_requested.emit(t))
        b.destroyed.connect(lambda _=None, t=tid, bb=b: self._forget(t, bb))
        self._play_buttons.setdefault(tid, []).append(b)
        self._set_icon(b, tid)
        return b

    def _forget(self, tid, b):
        lst = self._play_buttons.get(tid)
        if lst and b in lst:
            lst.remove(b)

    def _set_icon(self, b, tid):
        pid, active = self._playing
        b.setIcon(self._icons["pause" if (tid == pid and active) else "play"])

    def set_playing(self, tid: int | None, active: bool):
        old = self._playing[0]
        self._playing = (tid, bool(active))
        for t in {old, tid}:
            for b in list(self._play_buttons.get(t, [])):
                try:
                    self._set_icon(b, t)
                except RuntimeError:          # botón ya destruido
                    self._forget(t, b)

    # ------------------------------------------------------------------ secciones
    def target_sections(self) -> list[tuple]:
        return [(g, vt) for g in calibration.section_genres(self.cfg) for vt in calibration.TYPES]

    def schedule_reload(self):
        self._reload_timer.start()

    def reload(self):
        secs = calibration.sections(self.conn, self.cfg)
        old = self.scroll.takeWidget()
        if old is not None:
            old.deleteLater()
        w = QWidget()
        grid = QGridLayout(w)
        grid.addWidget(QLabel("<b>Melódico</b>"), 0, 0, Qt.AlignHCenter)
        grid.addWidget(QLabel("<b>Vocal</b>"), 0, 1, Qt.AlignHCenter)
        row = 1
        self.boxes: dict = {}
        genres_ = calibration.section_genres(self.cfg)
        for g in genres_ + [None]:
            if g is None and not any((None, vt) in secs for vt in calibration.TYPES):
                continue
            for col, vt in enumerate(calibration.TYPES):
                if (g, vt) in secs:
                    box = SectionBox(self, g, vt, secs[(g, vt)])
                    self.boxes[(g, vt)] = box
                    grid.addWidget(box, row, col)
            row += 1
        if (None, None) in secs:
            box = SectionBox(self, None, None, secs[(None, None)])
            self.boxes[(None, None)] = box
            grid.addWidget(box, row, 0, 1, 2)
            row += 1
        if not genres_:
            grid.addWidget(QLabel("No hay géneros en Ajustes (aparte de «Otros»): añade alguno para tener "
                                  "secciones."), row, 0, 1, 2)
        grid.setRowStretch(row + 1, 1)
        self.scroll.setWidget(w)
        self._update_banner(secs)

    def _update_banner(self, secs):
        msgs = []
        refs = [r for rows in secs.values() for r in rows]
        unassigned = sum(len(secs.get((None, vt), [])) for vt in calibration.TYPES)
        if unassigned:
            msgs.append(f"⚠ {unassigned} referencias de versiones anteriores están en «Sin género asignado»: "
                        "selecciónalas y usa «Mover seleccionados a» para llevarlas a su género. Siguen sirviendo "
                        "para el tipo mientras tanto.")
        ref_ids = {r["id"] for r in refs}
        old = sum(1 for tid in library.old_analysis_ids(self.conn) if tid in ref_ids)
        if old:
            msgs.append(f"⚠ {old} referencias se analizaron con una versión anterior: pulsa «Reanalizar "
                        "referencias» para usar las 6 ventanas.")
        gm = genre_model.load_active()
        if gm is not None:
            msgs.append(f"Género por audio activo: {gm.description}.")
        self.banner.setText("<br>".join(msgs))
        self.banner.setVisible(bool(msgs))

    def add_files(self, paths: list[str], genre, vtype):
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            ch = calibration.add_to_section(self.conn, paths, genre, vtype)
        finally:
            QGuiApplication.restoreOverrideCursor()
        for tid in ch.done + ch.locked:
            self.data_changed.emit(tid)
        self.reload()
        if ch.message():
            QMessageBox.information(self, "Calibración", f"Añadidos {len(ch.done)} temas. " + ch.message())
        if ch.done:
            self.analyze_requested.emit()

    def move(self, ids: list[int], key):
        if not ids:
            QMessageBox.information(self, "Calibración", "Selecciona primero uno o varios temas de la sección.")
            return
        ch = calibration.move_to_section(self.conn, ids, *key)
        for tid in ids:
            self.data_changed.emit(tid)
        self.reload()
        if ch.message():
            QMessageBox.information(self, "Calibración", f"Movidos {len(ch.done)} temas a "
                                    f"«{calibration.section_name(*key)}». " + ch.message())

    def remove(self, ids: list[int]):
        if not ids:
            QMessageBox.information(self, "Calibración", "Selecciona primero uno o varios temas de la sección.")
            return
        if QMessageBox.question(self, "Calibración", f"¿Quitar {len(ids)} temas de las referencias?\n\n"
                                "Siguen en la biblioteca con sus datos y el archivo no se toca.") != QMessageBox.Yes:
            return
        for tid in ids:
            calibration.remove_reference(self.conn, tid)
            self.data_changed.emit(tid)
        self.reload()

    # ------------------------------------------------------------------ acciones
    def reanalyze_refs(self):
        ids = [r["id"] for r in calibration.reference_rows(self.conn)]
        if not ids:
            return
        todo, skipped = db.split_locked(self.conn, ids)
        if todo:
            self.reanalyze_requested.emit(todo)
        QMessageBox.information(self, "Calibración", f"{len(todo)} referencias en cola para reanalizar"
                                + (f"; {skipped} completas se saltan" if skipped else "")
                                + ". Cuando terminen, pulsa «Reentrenar».")

    def export_diagnostics(self):
        from .. import diagnostics

        path, _ = QFileDialog.getSaveFileName(self, "Exportar datos de diagnóstico", "diagnostico_makina.zip",
                                              "Archivo comprimido (*.zip)")
        if not path:
            return
        include = QMessageBox.question(
            self, "Datos de diagnóstico", "¿Incluir también los temas SIN tipo confirmado (solo con la predicción)?\n"
            "Ayuda a ver cómo se reparte una carpeta nueva. En ningún caso se incluyen audio, rutas ni nombres.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes
        try:
            info = diagnostics.export(self.conn, self.cfg, path, include_unlabeled=include)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Datos de diagnóstico", f"No se pudo exportar:\n{e}")
            return
        QMessageBox.information(self, "Datos de diagnóstico",
                                f"Exportados {info['temas']} temas ({info['etiquetados']} con tipo confirmado, "
                                f"{info['segmentos']} ventanas).\n\n{path}\n\nNo contiene audio, rutas ni nombres.")

    def retrain(self):
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.report = rep = calibration.compute(self.conn, self.cfg)
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.txt.setPlainText(self.report_text(rep))
        self._fill_mismatches(rep)
        self._fill_checks(rep)

    def report_text(self, rep: calibration.Report) -> str:
        lines = [rep.as_text(), ""]
        st = rep.sections_text()
        if st:
            lines += [st, ""]
        lines.append("Propuestas:")
        if rep.proposed_classifier is not None:
            before = ("sin modelo entrenado" if rep.current_accuracy is None
                      else f"{rep.current_accuracy * 100:.0f} % (si ya calibraste con estos temas, el modelo actual"
                           " los ha visto y esta cifra es optimista)")
            v = rep.validation
            (mo, mn), (vo, vn) = v.melodic, v.vocal
            lines.append(f"• Detector de tipo reentrenado con las {rep.type_total} referencias de todas las secciones.")
            lines.append(f"   Acierto del modelo actual: {before}.")
            lines.append(f"   Acierto estimado tras reentrenar, medido SOLO con temas que el modelo no vio "
                         f"(temas enteros y duplicados agrupados, {v.n_folds} particiones): melodía {mo}/{mn}, "
                         f"vocal {vo}/{vn}, equilibrado {rep.heldout_accuracy * 100:.0f} %.")
            for mode, res in rep.mode_results.items():
                mark = "  ← elegido" if mode == rep.chosen_mode else ""
                txt = res.error or f"{(res.balanced or 0) * 100:.0f} % · {res.side_summary()}"
                lines.append(f"     - {vocal.AGGREGATIONS[mode]}: {txt}{mark}")
            lo, hi = calibration._doubt_zone(self.cfg, rep.proposed_threshold)
            lines.append(f"   Umbral propuesto: {rep.proposed_threshold:.2f} (actual {self.cfg.vocal_threshold:.2f}); "
                         f"zona Dudoso {lo:.2f}-{hi:.2f}.")
            d = rep.library_distribution
            if d and sum(d.values()):
                tot = sum(d.values())
                lines.append(f"   El resto de la biblioteca quedaría: vocal {d['vocal']} ({100 * d['vocal'] / tot:.0f} %), "
                             f"melodía {d['melodia']} ({100 * d['melodia'] / tot:.0f} %), dudoso {d['dudoso']} "
                             f"({100 * d['dudoso'] / tot:.0f} %). Si casi todo cae a un lado, sospecha de las "
                             "referencias.")
        if rep.proposed_bpm_min is not None:
            lines.append(f"• Rango de BPM para el plegado: {rep.proposed_bpm_min:.0f}-{rep.proposed_bpm_max:.0f} "
                         f"(actual {self.cfg.bpm_min:.0f}-{self.cfg.bpm_max:.0f}).")
        if rep.proposed_classifier is None and rep.proposed_bpm_min is None:
            lines.append("• Ninguna para el tipo ni el BPM todavía (ver avisos).")
        if rep.genre is not None:
            lines += ["", rep.genre.text()]
        lines += ["", "Las filas completas no se recalculan. La calibración no reentrena YAMNet ni mejora la "
                      "identificación del año."]
        return "\n".join(lines)

    def _fill_mismatches(self, rep):
        self.mis.setRowCount(0)
        self._mis_ids = [m.track_id for m in rep.mismatches]
        self.mis.setRowCount(len(rep.mismatches))
        for i, m in enumerate(rep.mismatches):
            t = db.get_track(self.conn, m.track_id)
            self.mis.setCellWidget(i, 0, self.play_button(m.track_id))
            self.mis.setItem(i, 1, QTableWidgetItem(_name(t) if t else str(m.track_id)))
            self.mis.setItem(i, 2, QTableWidgetItem(m.section))
            self.mis.setItem(i, 3, QTableWidgetItem(m.says))

    def _mis_double(self, row, _col):
        if 0 <= row < len(self._mis_ids):
            self.show_requested.emit(self._mis_ids[row])

    def _fill_checks(self, rep):
        for c in (self.chk_model, self.chk_genre, self.chk_bpm):
            c.setVisible(False)
            c.setChecked(False)
        self._genre_action = None
        if rep.proposed_classifier is not None:
            self.chk_model.setText(f"Aplicar el detector de tipo reentrenado y el umbral {rep.proposed_threshold:.2f}")
            self.chk_model.setVisible(True)
        g = rep.genre
        if g is not None and g.eligible:
            self.chk_genre.setText("Activar la sugerencia de género por audio (marcada «Sugerido (audio)»; "
                                   "nunca cambia un género que ya tengas)")
            self.chk_genre.setVisible(True)
            self._genre_action = "activate"
        elif genre_model.load_active() is not None:
            self.chk_genre.setText("Desactivar la sugerencia de género por audio actual (ya no cumple las "
                                   "condiciones) y quitar los géneros «Sugerido (audio)»")
            self.chk_genre.setVisible(True)
            self.chk_genre.setChecked(True)
            self._genre_action = "deactivate"
        if rep.proposed_bpm_min is not None:
            self.chk_bpm.setText(f"Aplicar el rango de BPM {rep.proposed_bpm_min:.0f}-{rep.proposed_bpm_max:.0f}")
            self.chk_bpm.setVisible(True)
        self.btn_apply.setEnabled(any(c.isVisible() for c in (self.chk_model, self.chk_genre, self.chk_bpm)))

    def apply(self):
        rep = self.report
        if not rep:
            return
        genre_action = self._genre_action if self.chk_genre.isChecked() else None
        if not (self.chk_model.isChecked() or self.chk_bpm.isChecked() or genre_action):
            QMessageBox.information(self, "Calibración", "Marca primero lo que quieres aplicar.")
            return
        msg = ("Se aplicarán los cambios marcados y se recalcularán Tipo, BPM y género sugerido de la biblioteca "
               "(sin tocar los datos manuales, las filas completas ni los archivos).")
        if rep.n_refs < calibration.RECOMMENDED_REFS:
            msg += f"\n\nAviso: solo hay {rep.n_refs} temas de referencia; el resultado es orientativo."
        if QMessageBox.question(self, "Aplicar calibración", msg + "\n\n¿Continuar?") != QMessageBox.Yes:
            return
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            calibration.apply(self.conn, self.cfg, rep, self.chk_model.isChecked(), self.chk_bpm.isChecked(),
                              genre_action)
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.settings_changed.emit()
        self.btn_apply.setEnabled(False)
        self._update_banner(calibration.sections(self.conn, self.cfg))
        QMessageBox.information(self, "Calibración", "Calibración aplicada.")

    def reset(self):
        if QMessageBox.question(self, "Valores por defecto",
                                "¿Volver al detector incluido, umbral 0,50, rango de BPM 120-250 y sin sugerencia "
                                "de género por audio?\n\nLas secciones y sus temas no se tocan.") != QMessageBox.Yes:
            return
        calibration.reset_defaults(self.conn, self.cfg)
        self.settings_changed.emit()
        self.reload()
        QMessageBox.information(self, "Calibración", "Valores por defecto restaurados.")
