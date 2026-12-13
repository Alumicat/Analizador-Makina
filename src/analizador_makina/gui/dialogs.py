"""Ventanas auxiliares: token de Discogs, ajustes, primer uso, calibración."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                               QListWidget, QListWidgetItem, QPushButton, QSpinBox, QTabWidget,
                               QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout, QWidget)

from .. import (APP_NAME, __version__, calibration, config as config_mod, db, discogs_account, errorlog, genres,
               library, platform_utils, vocal)
from ..musical_key import camelot_name, parse_key

class FirstRunDialog(QDialog):
    def __init__(self, cfg: config_mod.Config, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.setWindowTitle(f"Bienvenido a {APP_NAME}")
        self.resize(560, 420)
        lay = QVBoxLayout(self)
        t = QTextBrowser()
        t.setHtml(f"""
        <h2>{APP_NAME}</h2>
        <p>Analiza tu música y muestra por tema el año, si es <b>melodía</b> o <b>vocal</b>, el BPM,
        el tono, la duración y la calidad.</p>
        <p><b>Tus archivos nunca se modifican:</b> no se mueven, no se renombran, no se borran y no se
        les escriben etiquetas. Todo lo que la app descubre o corriges se guarda en su propia base de datos.
        (Solo si tú lo pides, <i>Exportar selección</i> hace copias en otra carpeta con las etiquetas.)</p>
        <p><b>Cómo empezar:</b></p>
        <ol>
          <li>Pulsa <b>"Añadir carpeta"</b> y elige una carpeta de música.</li>
          <li>Pulsa <b>"Analizar esta carpeta"</b> (puedes ir carpeta a carpeta).</li>
          <li>Opcional: conecta tu cuenta de Discogs para encontrar más años (se abre a continuación;
          puedes dejarlo para más tarde).</li>
          <li>Recomendado: usa <b>Herramientas → Calibración</b> con 10-20 temas tuyos para que el
          detector de melodía/vocal aprenda tu criterio.</li>
        </ol>
        <p>Nada sale de tu PC salvo las consultas a AcoustID, MusicBrainz y Discogs para buscar el año, y la
        comprobación de actualizaciones en GitHub.</p>
        """)
        lay.addWidget(t, 1)
        ok = QPushButton("Empezar")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        lay.addWidget(ok)


class SettingsDialog(QDialog):
    recompute_needed = Signal()
    check_updates_requested = Signal()

    def __init__(self, cfg: config_mod.Config, parent=None, conn=None, tab: str | None = None):
        super().__init__(parent)
        self.cfg = cfg
        self.conn = conn
        self.setWindowTitle("Ajustes")
        self.resize(620, 560)
        outer = QVBoxLayout(self)
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs, 1)

        # --- General
        gen = QWidget()
        lay = QVBoxLayout(gen)
        form = QFormLayout()
        self.listened = QSpinBox()
        self.listened.setRange(1, 600)
        self.listened.setSuffix(" s")
        self.listened.setValue(int(cfg.listened_seconds))
        form.addRow("Marcar como escuchado tras sonar:", self.listened)
        self.threshold = QDoubleSpinBox()
        self.threshold.setRange(0.05, 0.95)
        self.threshold.setSingleStep(0.05)
        self.threshold.setValue(float(cfg.vocal_threshold))
        self.threshold.setToolTip("Probabilidad a partir de la cual un tema se considera vocal")
        form.addRow("Umbral de vocal:", self.threshold)
        self.doubt_low, self.doubt_high = QDoubleSpinBox(), QDoubleSpinBox()
        for w, v in ((self.doubt_low, cfg.doubt_low), (self.doubt_high, cfg.doubt_high)):
            w.setRange(0.0, 1.0)
            w.setSingleStep(0.05)
            w.setDecimals(2)
            w.setValue(float(v))
        drow = QHBoxLayout()
        drow.addWidget(self.doubt_low)
        drow.addWidget(QLabel("a"))
        drow.addWidget(self.doubt_high)
        dl = QLabel("Zona Dudoso (probabilidad):")
        dl.setToolTip("Si la probabilidad de vocal cae en esta zona, el tema queda como Dudoso en vez de\n"
                      "forzar Melodía o Vocal. Para desactivarla, pon los dos valores iguales.")
        form.addRow(dl, drow)
        self.bpm_min = QDoubleSpinBox()
        self.bpm_min.setRange(40, 300)
        self.bpm_min.setValue(float(cfg.bpm_min))
        self.bpm_max = QDoubleSpinBox()
        self.bpm_max.setRange(60, 400)
        self.bpm_max.setValue(float(cfg.bpm_max))
        bpm_row = QHBoxLayout()
        bpm_row.addWidget(self.bpm_min)
        bpm_row.addWidget(QLabel("a"))
        bpm_row.addWidget(self.bpm_max)
        form.addRow("Rango de BPM (plegado):", bpm_row)
        self.workers = QSpinBox()
        self.workers.setRange(0, 64)
        self.workers.setSpecialValueText("Automático")
        self.workers.setValue(int(cfg.workers))
        form.addRow("Procesos de análisis:", self.workers)
        self.online = QCheckBox("Buscar el año online (AcoustID, MusicBrainz, Discogs)")
        self.online.setChecked(bool(cfg.online_enabled))
        form.addRow(self.online)
        self.acoustid = QLineEdit(cfg.acoustid_key)
        self.acoustid.setPlaceholderText("Vacío = usar la clave incluida")
        form.addRow("Clave propia de AcoustID:", self.acoustid)
        self.auto_update = QCheckBox("Buscar actualizaciones al arrancar (como mucho una vez al día)")
        self.auto_update.setChecked(bool(getattr(cfg, "check_updates", True)))
        form.addRow(self.auto_update)
        lay.addLayout(form)
        g = QGroupBox("Discogs")
        gl = QHBoxLayout(g)
        self.lbl_discogs = QLabel()
        self._update_discogs_label()
        gl.addWidget(self.lbl_discogs, 1)
        b = QPushButton("Conectar Discogs...")
        b.clicked.connect(self._discogs)
        gl.addWidget(b)
        lay.addWidget(g)
        row = QHBoxLayout()
        b1 = QPushButton("Abrir carpeta de datos")
        b1.clicked.connect(lambda: platform_utils.open_folder(platform_utils.data_dir()))
        b2 = QPushButton("Copiar informe de errores")
        b2.clicked.connect(lambda: copy_error_report(self))
        b3 = QPushButton("Valores por defecto")
        b3.clicked.connect(self._defaults)
        row.addWidget(b1)
        row.addWidget(b2)
        row.addWidget(b3)
        lay.addLayout(row)
        lay.addStretch(1)
        self.tabs.addTab(gen, "General")

        # --- Géneros
        gw = QWidget()
        gl2 = QVBoxLayout(gw)
        gl2.addWidget(QLabel("<b>Tu lista de géneros</b> (la columna Género y el filtro usan esta lista)"))
        self.genre_list = QListWidget()
        for name in cfg.genres:
            it = QListWidgetItem(name)
            it.setFlags(it.flags() | Qt.ItemIsEditable)
            self.genre_list.addItem(it)
        gl2.addWidget(self.genre_list, 1)
        grow = QHBoxLayout()
        b_add = QPushButton("Añadir")
        b_add.clicked.connect(self._add_genre)
        b_ren = QPushButton("Renombrar")
        b_ren.clicked.connect(lambda: self.genre_list.currentItem() and
                              self.genre_list.editItem(self.genre_list.currentItem()))
        b_del = QPushButton("Quitar")
        b_del.setToolTip("Quita el género de la lista. Los temas que ya lo tienen lo conservan.")
        b_del.clicked.connect(lambda: self.genre_list.takeItem(self.genre_list.currentRow()))
        b_up = QPushButton("▲")
        b_up.clicked.connect(lambda: self._move_genre(-1))
        b_dn = QPushButton("▼")
        b_dn.clicked.connect(lambda: self._move_genre(1))
        for w in (b_add, b_ren, b_del, b_up, b_dn):
            grow.addWidget(w)
        grow.addStretch(1)
        gl2.addLayout(grow)
        gl2.addWidget(QLabel("<b>Estilos sin asignar</b>: estilos de Discogs/MusicBrainz que no están en tu "
                             "mapa. Asígnalos a un género y los temas sugeridos con ese estilo se actualizan."))
        self.unmapped = QTableWidget(0, 3)
        self.unmapped.setHorizontalHeaderLabels(["Estilo", "Temas", "Asignar a"])
        self.unmapped.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.unmapped.verticalHeader().setVisible(False)
        self.unmapped.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.unmapped.setEditTriggers(QAbstractItemView.NoEditTriggers)
        gl2.addWidget(self.unmapped, 1)
        urow = QHBoxLayout()
        self.cmb_assign = QComboBox()
        b_assign = QPushButton("Asignar los seleccionados")
        b_assign.clicked.connect(self._assign_styles)
        urow.addWidget(QLabel("Género:"))
        urow.addWidget(self.cmb_assign, 1)
        urow.addWidget(b_assign)
        gl2.addLayout(urow)
        self.genre_list.model().rowsInserted.connect(lambda *_: self._refresh_assign_combo())
        self.genre_list.model().rowsRemoved.connect(lambda *_: self._refresh_assign_combo())
        self.genre_list.itemChanged.connect(lambda *_: self._refresh_assign_combo())
        self._refresh_assign_combo()
        self._load_unmapped()
        self.tabs.addTab(gw, "Géneros")

        # --- Acerca de
        aw = QWidget()
        al = QVBoxLayout(aw)
        about = QLabel(f"<h3>{APP_NAME} {__version__}</h3>"
                       "<p>Analiza tu biblioteca sin modificar nunca los archivos originales.</p>"
                       "<p>Licencia GPL-3.0. Código: <a href='https://github.com/Alumicat/Analizador-Makina'>"
                       "github.com/Alumicat/Analizador-Makina</a></p>"
                       "<p>Detección de voz: YAMNet (Google, Apache 2.0). Huella: Chromaprint/AcoustID. "
                       "Datos: MusicBrainz y Discogs.</p>"
                       f"<p>Tus datos (base de datos, ajustes, referencias y copias de seguridad) están en:<br>"
                       f"<code>{platform_utils.data_dir()}</code><br>fuera de la carpeta de la aplicación: "
                       "actualizar no los toca.</p>")
        about.setWordWrap(True)
        about.setOpenExternalLinks(True)
        about.setTextInteractionFlags(Qt.TextBrowserInteraction)
        al.addWidget(about)
        b_upd = QPushButton("Buscar actualizaciones")
        b_upd.clicked.connect(self.check_updates_requested.emit)
        al.addWidget(b_upd)
        al.addStretch(1)
        self.tabs.addTab(aw, "Acerca de")
        if tab == "about":
            self.tabs.setCurrentWidget(aw)

        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Save).setText("Guardar")
        btns.button(QDialogButtonBox.Cancel).setText("Cancelar")
        btns.accepted.connect(self.save)
        btns.rejected.connect(self.reject)
        outer.addWidget(btns)

    # -- géneros
    def _genres_now(self) -> list[str]:
        out = []
        for i in range(self.genre_list.count()):
            name = self.genre_list.item(i).text().strip()
            if name and name.lower() not in {x.lower() for x in out}:
                out.append(name)
        return out

    def _refresh_assign_combo(self):
        cur = self.cmb_assign.currentText()
        self.cmb_assign.clear()
        self.cmb_assign.addItems(self._genres_now())
        if cur:
            self.cmb_assign.setCurrentText(cur)

    def _add_genre(self):
        it = QListWidgetItem("Nuevo género")
        it.setFlags(it.flags() | Qt.ItemIsEditable)
        self.genre_list.addItem(it)
        self.genre_list.setCurrentItem(it)
        self.genre_list.editItem(it)

    def _move_genre(self, d):
        r = self.genre_list.currentRow()
        if r < 0 or not 0 <= r + d < self.genre_list.count():
            return
        it = self.genre_list.takeItem(r)
        self.genre_list.insertItem(r + d, it)
        self.genre_list.setCurrentRow(r + d)

    def _load_unmapped(self):
        rows = genres.unmapped(self.conn, self.cfg) if self.conn is not None else []
        self.unmapped.setRowCount(len(rows))
        for i, r in enumerate(rows):
            self.unmapped.setItem(i, 0, QTableWidgetItem(r["style"]))
            self.unmapped.setItem(i, 1, QTableWidgetItem(str(r["count"])))
            self.unmapped.setItem(i, 2, QTableWidgetItem(""))

    def _assign_styles(self):
        g = self.cmb_assign.currentText().strip()
        if not g or self.conn is None:
            return
        self.cfg.genres = self._genres_now()
        n = 0
        for row in sorted({i.row() for i in self.unmapped.selectedIndexes()}):
            n += genres.assign(self.conn, self.cfg, self.unmapped.item(row, 0).text(), g)
        config_mod.save(self.cfg)
        self._load_unmapped()
        self.recompute_needed.emit()
        QMessageBox.information(self, "Géneros", f"Asignado. {n} temas sugeridos actualizados a «{g}».")

    # -- resto
    def _update_discogs_label(self):
        self.lbl_discogs.setText(discogs_account.status_text(self.cfg))

    def _discogs(self):
        from .discogs_wizard import ConnectDiscogsDialog

        dlg = ConnectDiscogsDialog(self.cfg, self)
        p = self.parent()
        if p is not None and hasattr(p, "_discogs_connected"):
            dlg.connected.connect(p._discogs_connected)
            dlg.disconnected.connect(p._update_discogs_status)
        dlg.exec()
        self._update_discogs_label()

    def _defaults(self):
        self.listened.setValue(config_mod.DEFAULT_LISTENED_SECONDS)
        self.threshold.setValue(config_mod.DEFAULT_VOCAL_THRESHOLD)
        self.doubt_low.setValue(config_mod.DEFAULT_DOUBT_LOW)
        self.doubt_high.setValue(config_mod.DEFAULT_DOUBT_HIGH)
        self.bpm_min.setValue(config_mod.DEFAULT_BPM_MIN)
        self.bpm_max.setValue(config_mod.DEFAULT_BPM_MAX)
        self.workers.setValue(0)

    def save(self):
        if self.bpm_min.value() >= self.bpm_max.value():
            QMessageBox.warning(self, "Ajustes", "El BPM mínimo debe ser menor que el máximo.")
            return
        lo, hi = round(self.doubt_low.value(), 2), round(self.doubt_high.value(), 2)
        if lo > hi:
            QMessageBox.warning(self, "Ajustes", "En la zona Dudoso, el primer valor debe ser menor que el segundo.")
            return
        glist = self._genres_now()
        if not glist:
            QMessageBox.warning(self, "Ajustes", "La lista de géneros no puede quedar vacía.")
            return
        changed = (abs(self.threshold.value() - self.cfg.vocal_threshold) > 1e-9 or
                   self.bpm_min.value() != self.cfg.bpm_min or self.bpm_max.value() != self.cfg.bpm_max or
                   lo != self.cfg.doubt_low or hi != self.cfg.doubt_high)
        self.cfg.listened_seconds = self.listened.value()
        self.cfg.vocal_threshold = round(self.threshold.value(), 2)
        self.cfg.doubt_low, self.cfg.doubt_high = lo, hi
        self.cfg.bpm_min = self.bpm_min.value()
        self.cfg.bpm_max = self.bpm_max.value()
        self.cfg.workers = self.workers.value()
        self.cfg.online_enabled = self.online.isChecked()
        self.cfg.acoustid_key = self.acoustid.text().strip()
        self.cfg.check_updates = self.auto_update.isChecked()
        self.cfg.genres = glist
        config_mod.save(self.cfg)
        if changed:
            self.recompute_needed.emit()
        self.accept()


def copy_error_report(parent, extra: dict | None = None):
    QGuiApplication.clipboard().setText(errorlog.build_report(extra=extra))
    QMessageBox.information(parent, "Informe de errores",
                            "Informe copiado. Pégalo (Ctrl+V) en el mensaje para quien te ayuda con la app.")


# --- Calibración ------------------------------------------------------------------

CAL_COLS = ["Archivo", "Analizado", "Tipo real", "BPM real", "Tono real", "Año real", "Comentario"]
FIELD_OF_COL = {2: "vtype", 3: "bpm", 4: "musical_key", 5: "year"}

CAL_HELP = """<p><b>Calibración</b>: elige entre 10 y 20 temas tuyos que conozcas bien (al menos 5 melódicos y
5 vocales). Los archivos no se mueven ni se copian. Cuando estén analizados, escribe o confirma los datos
reales (doble clic en la celda). Cada dato que confirmas queda <b>verificado</b> (en verde) y ningún análisis
posterior lo cambia.</p>
<p><b>Qué ajusta:</b> reentrena el detector de melodía/vocal con tus temas, propone el umbral y el rango de
BPM del plegado. <b>Qué no hace:</b> no mejora la identificación del año. Con menos de 20 temas el resultado
es orientativo. Nada se aplica sin tu confirmación, y los ajustes son solo tuyos.</p>"""


class CalibrationDialog(QDialog):
    analyze_requested = Signal()
    reanalyze_requested = Signal(list)
    data_changed = Signal(int)
    settings_changed = Signal()

    def __init__(self, conn, cfg: config_mod.Config, parent=None):
        super().__init__(parent)
        self.conn = conn
        self.cfg = cfg
        self.report = None
        self.setWindowTitle("Calibración con temas de referencia")
        self.resize(1000, 720)
        lay = QVBoxLayout(self)
        h = QLabel(CAL_HELP)
        h.setWordWrap(True)
        lay.addWidget(h)
        self.banner = QLabel()
        self.banner.setWordWrap(True)
        self.banner.setStyleSheet("background:#fff4e5; color:#7a4a00; padding:6px; border:1px solid #f0c27a")
        lay.addWidget(self.banner)
        row = QHBoxLayout()
        b_add = QPushButton("Añadir temas de referencia")
        b_add.clicked.connect(self.add_refs)
        b_conf = QPushButton("Confirmar fila tal cual")
        b_conf.setToolTip("Marca como verificados los valores que ya tiene la fila seleccionada")
        b_conf.clicked.connect(self.confirm_rows)
        b_rm = QPushButton("Quitar de referencias")
        b_rm.setToolTip("El tema sigue en la biblioteca; solo deja de usarse para calibrar")
        b_rm.clicked.connect(self.remove_refs)
        row.addWidget(b_add)
        row.addWidget(b_conf)
        row.addWidget(b_rm)
        b_rean = QPushButton("Reanalizar referencias")
        b_rean.setToolTip("Vuelve a analizar los temas de referencia con las 6 ventanas de 15 s de esta versión")
        b_rean.clicked.connect(self.reanalyze_refs)
        row.addWidget(b_rean)
        row.addStretch(1)
        self.lbl_count = QLabel()
        row.addWidget(self.lbl_count)
        lay.addLayout(row)

        self.table = QTableWidget(0, len(CAL_COLS))
        self.table.setHorizontalHeaderLabels(CAL_COLS)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.itemChanged.connect(self._item_changed)
        lay.addWidget(self.table, 2)

        row2 = QHBoxLayout()
        b_calc = QPushButton("Calcular calibración")
        b_calc.clicked.connect(self.calculate)
        row2.addWidget(b_calc)
        b_diag = QPushButton("Exportar datos de diagnóstico (sin audio)...")
        b_diag.setToolTip("Archivo comprimido con lo que mide el detector en cada ventana, tu tipo verificado,\n"
                          "la predicción y la probabilidad. Sin audio, sin rutas ni nombres: ids anónimos.")
        b_diag.clicked.connect(self.export_diagnostics)
        row2.addWidget(b_diag)
        row2.addStretch(1)
        b_reset = QPushButton("Volver a valores por defecto")
        b_reset.clicked.connect(self.reset)
        row2.addWidget(b_reset)
        lay.addLayout(row2)
        self.txt = QPlainTextEdit()
        self.txt.setReadOnly(True)
        lay.addWidget(self.txt, 1)
        self.chk_model = QCheckBox()
        self.chk_bpm = QCheckBox()
        self.chk_model.setVisible(False)
        self.chk_bpm.setVisible(False)
        lay.addWidget(self.chk_model)
        lay.addWidget(self.chk_bpm)
        self.btn_apply = QPushButton("Aplicar lo marcado")
        self.btn_apply.setEnabled(False)
        self.btn_apply.clicked.connect(self.apply)
        lay.addWidget(self.btn_apply)
        close = QPushButton("Cerrar")
        close.clicked.connect(self.accept)
        lay.addWidget(close)
        self._loading = False
        self.reload()

    def reload(self):
        self._loading = True
        rows = self.conn.execute(
            "SELECT t.*, (SELECT 1 FROM analysis a WHERE a.track_id=t.id) AS has_an FROM tracks t "
            "WHERE is_reference=1 ORDER BY filename").fetchall()
        self.table.setRowCount(len(rows))
        self.ids = []
        for i, r in enumerate(rows):
            self.ids.append(r["id"])
            ver = db.verified_fields(self.conn, r["id"])
            vals = [r["filename"], "Sí" if r["has_an"] else ("Error" if r["status"] == "error" else "Pendiente"),
                    {"vocal": "Vocal", "melodia": "Melodía"}.get(r["vtype"], ""),
                    "" if r["bpm"] is None else f"{r['bpm']:.1f}",
                    r["musical_key"] or "", "" if r["year"] is None else str(r["year"]), r["comment"] or ""]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c in (0, 1):
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                if c == 0:
                    it.setToolTip(r["path"])
                if c == 4 and v:
                    it.setToolTip(camelot_name(v))
                if FIELD_OF_COL.get(c) in ver:
                    it.setForeground(Qt.darkGreen)
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                    it.setToolTip("Verificado")
                self.table.setItem(i, c, it)
        n = len(rows)
        self.lbl_count.setText(f"{n} temas de referencia" + ("" if n >= calibration.RECOMMENDED_REFS else
                                                             f" (se recomiendan {calibration.RECOMMENDED_REFS})"))
        self._update_banner(rows)
        self._loading = False

    def _update_banner(self, rows):
        n_v = n_m = 0
        for r in rows:
            if r["vtype_src"] == "manual" or "vtype" in db.verified_fields(self.conn, r["id"]):
                n_v += r["vtype"] == "vocal"
                n_m += r["vtype"] == "melodia"
        old = sum(1 for tid in library.old_analysis_ids(self.conn) if tid in set(self.ids))
        msgs = []
        rec = calibration.RECOMMENDED_REFS // 2
        if n_v < rec or n_m < rec:
            msgs.append(f"⚠ Pocas referencias: {n_m} melodías y {n_v} vocales con el tipo confirmado. "
                        f"Con menos de {rec} de cada tipo el detector puede irse a un lado en carpetas "
                        f"nuevas; lo ideal son {calibration.RECOMMENDED_REFS} o más de cada tipo, de estilos "
                        "y épocas variados (incluye temas de las carpetas que se clasifican mal).")
        if old:
            msgs.append(f"⚠ {old} referencias se analizaron con la versión anterior: pulsa "
                        "«Reanalizar referencias» para usar las 6 ventanas.")
        self.banner.setText("<br>".join(msgs))
        self.banner.setVisible(bool(msgs))

    def reanalyze_refs(self):
        if not self.ids:
            return
        self.reanalyze_requested.emit(list(self.ids))
        QMessageBox.information(self, "Calibración", f"{len(self.ids)} referencias en cola para reanalizar. "
                                "Cuando terminen, pulsa «Calcular calibración».")

    def export_diagnostics(self):
        from .. import diagnostics

        path, _ = QFileDialog.getSaveFileName(self, "Exportar datos de diagnóstico", "diagnostico_makina.zip",
                                              "Archivo comprimido (*.zip)")
        if not path:
            return
        include = QMessageBox.question(
            self, "Datos de diagnóstico", "¿Incluir también los temas SIN tipo verificado (solo con la predicción)?\n"
            "Ayuda a ver cómo se reparte una carpeta nueva. En ningún caso se incluyen audio, rutas ni nombres.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes
        try:
            info = diagnostics.export(self.conn, self.cfg, path, include_unlabeled=include)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Datos de diagnóstico", f"No se pudo exportar:\n{e}")
            return
        QMessageBox.information(self, "Datos de diagnóstico",
                                f"Exportados {info['temas']} temas ({info['etiquetados']} con tipo verificado, "
                                f"{info['segmentos']} ventanas).\n\n{path}\n\nNo contiene audio, rutas ni nombres.")

    def add_refs(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Elegir temas de referencia", "",
                                                "Audio (*.mp3 *.flac *.wav *.m4a *.ogg)")
        if not files:
            return
        calibration.add_reference_files(self.conn, files)
        self.reload()
        self.analyze_requested.emit()

    def remove_refs(self):
        for idx in {i.row() for i in self.table.selectedIndexes()}:
            calibration.remove_reference(self.conn, self.ids[idx])
        self.reload()

    def confirm_rows(self):
        for idx in {i.row() for i in self.table.selectedIndexes()}:
            tid = self.ids[idx]
            t = db.get_track(self.conn, tid)
            for f in ("vtype", "bpm", "musical_key", "year"):
                if t[f] is not None:
                    calibration.confirm_field(self.conn, tid, f, t[f])
            self.data_changed.emit(tid)
        self.reload()

    def _item_changed(self, item: QTableWidgetItem):
        if self._loading:
            return
        tid = self.ids[item.row()]
        c = item.column()
        text = item.text().strip()
        try:
            if c == 2:
                low = text.lower()
                v = "vocal" if low.startswith("v") else "melodia" if low.startswith("m") else None
                if v is None:
                    raise ValueError("Escribe Melodía o Vocal")
                calibration.confirm_field(self.conn, tid, "vtype", v)
            elif c == 3:
                b = float(text.replace(",", "."))
                if not 40 <= b <= 400:
                    raise ValueError("BPM fuera de rango")
                calibration.confirm_field(self.conn, tid, "bpm", round(b, 2))
            elif c == 4:
                k = parse_key(text)
                if not k:
                    raise ValueError("Tono no reconocido (ejemplos: 8A, Am, La menor)")
                calibration.confirm_field(self.conn, tid, "musical_key", k)
            elif c == 5:
                y = int(text)
                if not 1900 <= y <= 2100:
                    raise ValueError("Año fuera de rango")
                calibration.confirm_field(self.conn, tid, "year", y)
            elif c == 6:
                db.set_comment(self.conn, tid, text)
        except ValueError as e:
            msg = str(e)
            QMessageBox.warning(self, "Calibración", msg if "invalid" not in msg and "could not" not in msg
                                else "Valor no válido")
        self.data_changed.emit(tid)
        self.reload()

    def calculate(self):
        self.report = rep = calibration.compute(self.conn, self.cfg)
        lines = [rep.as_text(), "", "Propuestas:"]
        self.chk_model.setVisible(False)
        self.chk_bpm.setVisible(False)
        if rep.proposed_classifier is not None:
            before = ("sin modelo entrenado" if rep.current_accuracy is None
                      else f"{rep.current_accuracy*100:.0f} % (si ya calibraste con estos temas, el modelo actual"
                           " los ha visto y esta cifra es optimista)")
            v = rep.validation
            (mo, mn), (vo, vn) = v.melodic, v.vocal
            lines.append(f"• Reentrenar el detector de melodía/vocal con tus {rep.type_total} temas.")
            lines.append(f"   Acierto del modelo actual: {before}.")
            lines.append(f"   Acierto estimado tras reentrenar, medido SOLO con temas que el modelo no vio "
                         f"(temas enteros y duplicados agrupados, {v.n_folds} particiones): melodía {mo}/{mn}, "
                         f"vocal {vo}/{vn}, equilibrado {rep.heldout_accuracy*100:.0f} %.")
            if rep.mode_results:
                lines.append("   Comparación de métodos (temas apartados, acierto equilibrado):")
                for mode, res in rep.mode_results.items():
                    mark = "  ← elegido" if mode == rep.chosen_mode else ""
                    txt = res.error or f"{(res.balanced or 0) * 100:.0f} % · {res.side_summary()}"
                    lines.append(f"     - {vocal.AGGREGATIONS[mode]}: {txt}{mark}")
            lines.append(f"   Umbral propuesto: {rep.proposed_threshold:.2f} (actual {self.cfg.vocal_threshold:.2f}); "
                         f"zona Dudoso {calibration._doubt_zone(self.cfg, rep.proposed_threshold)[0]:.2f}-"
                         f"{calibration._doubt_zone(self.cfg, rep.proposed_threshold)[1]:.2f}.")
            d = rep.library_distribution
            if d and sum(d.values()):
                tot = sum(d.values())
                lines.append(f"   El resto de la biblioteca quedaría: vocal {d['vocal']} ({100*d['vocal']/tot:.0f} %), "
                             f"melodía {d['melodia']} ({100*d['melodia']/tot:.0f} %), dudoso {d['dudoso']} "
                             f"({100*d['dudoso']/tot:.0f} %). Si casi todo cae a un lado, sospecha de las referencias.")
            self.chk_model.setText(f"Aplicar el detector reentrenado y el umbral {rep.proposed_threshold:.2f}")
            self.chk_model.setChecked(False)
            self.chk_model.setVisible(True)
        if rep.proposed_bpm_min is not None:
            lines.append(f"• Rango de BPM para el plegado: {rep.proposed_bpm_min:.0f}-{rep.proposed_bpm_max:.0f} "
                         f"(actual {self.cfg.bpm_min:.0f}-{self.cfg.bpm_max:.0f}).")
            self.chk_bpm.setText(f"Aplicar el rango de BPM {rep.proposed_bpm_min:.0f}-{rep.proposed_bpm_max:.0f}")
            self.chk_bpm.setChecked(False)
            self.chk_bpm.setVisible(True)
        if rep.proposed_classifier is None and rep.proposed_bpm_min is None:
            lines.append("• Ninguna todavía: faltan temas confirmados (ver avisos).")
        lines += ["", "Recuerda: la calibración no reentrena YAMNet ni mejora la identificación del año."]
        self.txt.setPlainText("\n".join(lines))
        self.btn_apply.setEnabled(rep.proposed_classifier is not None or rep.proposed_bpm_min is not None)

    def apply(self):
        if not self.report:
            return
        if not (self.chk_model.isChecked() or self.chk_bpm.isChecked()):
            QMessageBox.information(self, "Calibración", "Marca primero lo que quieres aplicar.")
            return
        msg = "Se aplicarán los cambios marcados y se recalcularán Tipo y BPM de toda la biblioteca " \
              "(sin tocar los datos manuales ni los archivos)."
        if self.report.n_refs < calibration.RECOMMENDED_REFS:
            msg += f"\n\nAviso: solo hay {self.report.n_refs} temas de referencia; el resultado es orientativo."
        if QMessageBox.question(self, "Aplicar calibración", msg + "\n\n¿Continuar?") != QMessageBox.Yes:
            return
        calibration.apply(self.conn, self.cfg, self.report, self.chk_model.isChecked(), self.chk_bpm.isChecked())
        self.settings_changed.emit()
        QMessageBox.information(self, "Calibración", "Calibración aplicada.")
        self.btn_apply.setEnabled(False)

    def reset(self):
        if QMessageBox.question(self, "Valores por defecto",
                                "¿Volver al detector incluido, umbral 0,50 y rango de BPM 120-250?") != QMessageBox.Yes:
            return
        calibration.reset_defaults(self.conn, self.cfg)
        self.settings_changed.emit()
        QMessageBox.information(self, "Calibración", "Valores por defecto restaurados.")
