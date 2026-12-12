"""Ventanas auxiliares: token de Discogs, ajustes, primer uso, calibración."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                               QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QTextBrowser,
                               QVBoxLayout)

from .. import APP_NAME, calibration, config as config_mod, db, errorlog, platform_utils
from ..musical_key import camelot_name, parse_key
from ..online.discogs import TOKEN_PAGE

DISCOGS_TUTORIAL = f"""
<h3>Cómo conseguir el token de Discogs</h3>
<p>Con el token, la app encuentra el año de muchos más temas de makina y hardcore.
Sin él funciona igual, pero identifica menos.</p>
<ol>
<li>Entra en <b>discogs.com</b> e inicia sesión. Si no tienes cuenta, crea una gratuita con
"Registrarse" y confirma el correo que te envían.</li>
<li>Con la sesión iniciada, pulsa el botón <b>"Abrir página de Discogs"</b> de esta ventana.
Si no se abre, ve a <b>{TOKEN_PAGE}</b>, o entra en tu perfil, luego <i>Settings</i> y después la
pestaña <i>Developers</i>.</li>
<li>Pulsa el botón <b>"Generate new token"</b>.</li>
<li>Aparece una cadena larga de letras y números: es tu token. Selecciónala entera y cópiala
con <b>Ctrl+C</b>.</li>
<li>Vuelve a esta ventana, pégalo en el campo <b>"Token de Discogs"</b> con <b>Ctrl+V</b> y pulsa
<b>"Probar token"</b>.</li>
<li>Si aparece el aviso verde de que funciona, pulsa <b>"Guardar"</b>. Ya no tendrás que repetirlo.</li>
</ol>
<p><b>⚠ El token es personal: no se lo des a nadie.</b> Si quieres anularlo, vuelve a la misma
página de Discogs y genera uno nuevo.</p>
<p><b>⏱ Discogs limita las consultas a unas 60 por minuto</b>, así que con miles de temas la
búsqueda puede tardar más de una hora. Es normal y se puede dejar en segundo plano.</p>
<p style="color:#666">El token se guarda solo en tu PC (carpeta de datos de la app) y únicamente
se envía a Discogs.</p>
"""


class DiscogsTokenDialog(QDialog):
    def __init__(self, cfg: config_mod.Config, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.setWindowTitle("¿Cómo consigo el token de Discogs?")
        self.resize(620, 640)
        lay = QVBoxLayout(self)
        txt = QTextBrowser()
        txt.setHtml(DISCOGS_TUTORIAL)
        txt.setOpenExternalLinks(True)
        lay.addWidget(txt, 1)
        btn_open = QPushButton("Abrir página de Discogs")
        btn_open.clicked.connect(lambda: platform_utils.open_url(TOKEN_PAGE))
        lay.addWidget(btn_open)
        row = QHBoxLayout()
        row.addWidget(QLabel("Token de Discogs:"))
        self.edit = QLineEdit(cfg.discogs_token)
        self.edit.setPlaceholderText("Pega aquí el token con Ctrl+V")
        self.edit.setEchoMode(QLineEdit.PasswordEchoOnEdit)
        row.addWidget(self.edit, 1)
        self.btn_test = QPushButton("Probar token")
        self.btn_test.clicked.connect(self.test)
        row.addWidget(self.btn_test)
        lay.addLayout(row)
        self.result = QLabel("")
        self.result.setWordWrap(True)
        lay.addWidget(self.result)
        btns = QDialogButtonBox()
        self.btn_save = btns.addButton("Guardar", QDialogButtonBox.AcceptRole)
        btns.addButton("Cancelar", QDialogButtonBox.RejectRole)
        self.btn_delete = btns.addButton("Borrar token", QDialogButtonBox.DestructiveRole)
        btns.accepted.connect(self.save)
        btns.rejected.connect(self.reject)
        self.btn_delete.clicked.connect(self.delete)
        lay.addWidget(btns)
        self._worker = None
        self._tested_ok = False

    def test(self):
        from .workers import TokenTestWorker

        self.btn_test.setEnabled(False)
        self.result.setStyleSheet("")
        self.result.setText("Comprobando con Discogs...")
        self._worker = TokenTestWorker(self.edit.text().strip(), self)
        self._worker.done.connect(self._tested)
        self._worker.start()

    def _tested(self, ok: bool, msg: str):
        self.btn_test.setEnabled(True)
        self._tested_ok = ok
        self.result.setText(("✅ " if ok else "❌ ") + msg)
        self.result.setStyleSheet("color: #1b7f2a; font-weight: bold" if ok else "color: #b00020; font-weight: bold")

    def save(self):
        token = self.edit.text().strip()
        if token and not self._tested_ok:
            r = QMessageBox.question(self, "Token sin probar",
                                     "No has probado el token o la prueba falló. ¿Guardarlo de todas formas?")
            if r != QMessageBox.Yes:
                return
        self.cfg.discogs_token = token
        config_mod.save(self.cfg)
        self.accept()

    def delete(self):
        self.cfg.discogs_token = ""
        config_mod.save(self.cfg)
        self.edit.clear()
        self.result.setText("Token borrado.")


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
        les escriben etiquetas. Todo lo que la app descubre o corriges se guarda en su propia base de datos.</p>
        <p><b>Cómo empezar:</b></p>
        <ol>
          <li>Pulsa <b>"Añadir carpeta"</b> y elige una carpeta de música.</li>
          <li>Pulsa <b>"Analizar esta carpeta"</b> (puedes ir carpeta a carpeta).</li>
          <li>Opcional: configura el token de Discogs para encontrar más años.</li>
          <li>Recomendado: usa <b>Herramientas → Calibración</b> con 10-20 temas tuyos para que el
          detector de melodía/vocal aprenda tu criterio.</li>
        </ol>
        <p>Nada sale de tu PC salvo las consultas a AcoustID, MusicBrainz y Discogs para buscar el año.</p>
        """)
        lay.addWidget(t, 1)
        b = QPushButton("¿Cómo consigo el token de Discogs?")
        b.clicked.connect(lambda: DiscogsTokenDialog(cfg, self).exec())
        lay.addWidget(b)
        ok = QPushButton("Empezar")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        lay.addWidget(ok)


class SettingsDialog(QDialog):
    recompute_needed = Signal()

    def __init__(self, cfg: config_mod.Config, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.setWindowTitle("Ajustes")
        self.resize(520, 480)
        lay = QVBoxLayout(self)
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
        lay.addLayout(form)

        g = QGroupBox("Discogs")
        gl = QHBoxLayout(g)
        self.lbl_discogs = QLabel()
        self._update_discogs_label()
        gl.addWidget(self.lbl_discogs, 1)
        b = QPushButton("¿Cómo consigo el token de Discogs?")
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
        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Save).setText("Guardar")
        btns.button(QDialogButtonBox.Cancel).setText("Cancelar")
        btns.accepted.connect(self.save)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _update_discogs_label(self):
        self.lbl_discogs.setText("Token configurado ✅" if self.cfg.discogs_token else "Sin token (se identifican menos temas)")

    def _discogs(self):
        DiscogsTokenDialog(self.cfg, self).exec()
        self._update_discogs_label()

    def _defaults(self):
        self.listened.setValue(config_mod.DEFAULT_LISTENED_SECONDS)
        self.threshold.setValue(config_mod.DEFAULT_VOCAL_THRESHOLD)
        self.bpm_min.setValue(config_mod.DEFAULT_BPM_MIN)
        self.bpm_max.setValue(config_mod.DEFAULT_BPM_MAX)
        self.workers.setValue(0)

    def save(self):
        if self.bpm_min.value() >= self.bpm_max.value():
            QMessageBox.warning(self, "Ajustes", "El BPM mínimo debe ser menor que el máximo.")
            return
        changed = (abs(self.threshold.value() - self.cfg.vocal_threshold) > 1e-9 or
                   self.bpm_min.value() != self.cfg.bpm_min or self.bpm_max.value() != self.cfg.bpm_max)
        self.cfg.listened_seconds = self.listened.value()
        self.cfg.vocal_threshold = round(self.threshold.value(), 2)
        self.cfg.bpm_min = self.bpm_min.value()
        self.cfg.bpm_max = self.bpm_max.value()
        self.cfg.workers = self.workers.value()
        self.cfg.online_enabled = self.online.isChecked()
        self.cfg.acoustid_key = self.acoustid.text().strip()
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
        self._loading = False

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
            lines.append(f"   Umbral propuesto: {rep.proposed_threshold:.2f} (actual {self.cfg.vocal_threshold:.2f}).")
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
