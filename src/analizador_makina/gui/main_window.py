"""Ventana principal de Ordena tu música (nombre interno: Analizador Makina)."""
from __future__ import annotations

import csv
import logging
import os

from PySide6.QtCore import QByteArray, QModelIndex, Qt, QTimer
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDockWidget, QFileDialog, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
                               QMenu, QMessageBox, QProgressBar, QPushButton, QScrollArea, QSpinBox,
                               QTabWidget, QTableView, QToolButton, QVBoxLayout, QWidget)

from .. import APP_NAME, __version__, config as config_mod, db, discogs_account, library, platform_utils, review
from ..musical_key import ALL_CAMELOT, camelot_name
from .calibration_view import CalibrationView
from .delegates import GenreDelegate, ListenedDelegate, LockDelegate, PlayDelegate
from .detail_panel import DetailPanel
from .dialogs import FirstRunDialog, SettingsDialog, copy_error_report
from .discogs_wizard import ConnectDiscogsDialog, IdentityWorker
from .player import PlayerBar
from .review_dialog import ReviewDialog
from .table_model import COL, COLUMNS, ID_ROLE, LOCKED_MSG, Filters, TrackFilterProxy, TrackTableModel
from .workers import AnalysisWorker, IdentifyWorker, ScanWorker

log = logging.getLogger("analizador.gui")


# Primera fila de la lista de carpetas: quita el filtro de carpeta (no es una ruta)
ALL_FOLDERS = "Todas las carpetas"


class MainWindow(QMainWindow):
    def __init__(self, cfg: config_mod.Config):
        super().__init__()
        self.cfg = cfg
        self.conn = db.connect(library.db_path())
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1400, 850)
        self.scan_worker: ScanWorker | None = None
        self.analysis_worker: AnalysisWorker | None = None
        self.identify_worker: IdentifyWorker | None = None
        self._after_scan: tuple[str | None] | None = None
        self._pending_refresh: set[int] = set()

        # --- modelo y tabla
        self.model = TrackTableModel(self.conn, self)
        self.model.on_error = lambda m: QMessageBox.warning(self, APP_NAME, m)
        self.model.on_changed = self._track_changed
        self.proxy = TrackFilterProxy(self)
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(30)   # cabe la casilla de 24 px
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        hh = self.table.horizontalHeader()
        hh.setSectionsMovable(True)
        hh.setContextMenuPolicy(Qt.CustomContextMenu)
        hh.customContextMenuRequested.connect(self._header_menu)
        for i, c in enumerate(COLUMNS):
            self.table.setColumnWidth(i, int(self.cfg.column_widths.get(c.key, c.width)))
            self.table.setColumnHidden(i, c.key in self.cfg.hidden_columns)
        self.table.setItemDelegateForColumn(COL["listened"], ListenedDelegate(self.table))
        self.table.setItemDelegateForColumn(COL["play"], PlayDelegate(self.table))
        self.table.setItemDelegateForColumn(COL["locked"], LockDelegate(self.table))
        self.table.setMouseTracking(True)                       # resalte del botón de reproducir
        self.table.viewport().setAttribute(Qt.WA_Hover, True)
        self.table.setItemDelegateForColumn(COL["genre"], GenreDelegate(lambda: list(self.cfg.genres), self.table))
        self.table.clicked.connect(self._cell_clicked)
        self.table.doubleClicked.connect(self._cell_double_clicked)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._row_menu)
        self.table.selectionModel().currentRowChanged.connect(self._row_changed)

        # --- filtros
        filters = self._build_filters()
        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(4, 4, 4, 4)
        lib = QWidget()
        ll = QVBoxLayout(lib)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(filters)
        ll.addWidget(self.table, 1)
        self.lbl_rows = QLabel()
        ll.addWidget(self.lbl_rows)
        # C2a: la calibración es una pestaña: la barra de reproducción sigue visible debajo
        self.tabs = QTabWidget()
        self.tabs.addTab(lib, "Biblioteca")
        self.calibration = CalibrationView(self.conn, self.cfg)
        self.tabs.addTab(self.calibration, "Calibración")
        self.tabs.currentChanged.connect(self._tab_changed)
        cl.addWidget(self.tabs, 1)
        self.player = PlayerBar(self.cfg.listened_seconds, self.cfg.volume)
        self.player.listened_reached.connect(self._auto_listened)
        self.player.error.connect(lambda m: QMessageBox.warning(self, APP_NAME, m))
        self.player.track_started.connect(self._player_started)
        self.player.track_stopped.connect(self._player_stopped)
        self.player.playing_changed.connect(self._player_state)
        self.player.goto_requested.connect(self.goto_playing)
        cl.addWidget(self.player)
        self.setCentralWidget(central)
        self.calibration.play_requested.connect(self.play_or_pause)
        self.calibration.analyze_requested.connect(lambda: self.start_analysis(None))
        self.calibration.reanalyze_requested.connect(self.reanalyze)
        self.calibration.data_changed.connect(self._track_changed)
        self.calibration.settings_changed.connect(self._settings_changed)
        self.calibration.show_requested.connect(self._show_in_library)

        # --- paneles
        self._build_folder_dock()
        self.detail = DetailPanel(self.conn, self.cfg)
        self.detail.changed.connect(self._track_changed)
        self.detail.play_requested.connect(self.play)
        self.detail.open_requested.connect(self.open_folder_of)
        self.detail.reanalyze_requested.connect(lambda tid: self.reanalyze([tid]))
        self.detail.reidentify_requested.connect(lambda tid: self.reidentify([tid]))
        d = QDockWidget("Detalle", self)
        d.setObjectName("detalle")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.detail)
        d.setWidget(scroll)
        d.setMinimumWidth(360)
        self.addDockWidget(Qt.RightDockWidgetArea, d)

        self._build_discogs_banner(cl)
        self._build_menu()
        QShortcut(QKeySequence(Qt.Key_Space), self.table, activated=self.player.toggle)
        self.statusBar().showMessage("Listo")
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(500)
        self._refresh_timer.timeout.connect(self._flush_refresh)
        self._refresh_timer.start()

        if self.cfg.window_geometry:
            self.restoreGeometry(QByteArray.fromBase64(self.cfg.window_geometry.encode()))
        if self.cfg.window_state:
            self.restoreState(QByteArray.fromBase64(self.cfg.window_state.encode()))
        self.model.reload()
        self._update_counts()
        self._update_model_banner()
        self._update_review_action()
        QTimer.singleShot(300, self._startup)

    # ------------------------------------------------------------------ construcción
    def _build_menu(self):
        mb = self.menuBar()
        m = mb.addMenu("&Archivo")
        m.addAction("Añadir carpeta...", self.add_folder)
        m.addAction("Exportar selección (copias con etiquetas)...", lambda: self.export_selection(self.selected_ids()))
        m.addAction("Exportar a CSV lo que se ve...", self.export_csv)
        m.addSeparator()
        m.addAction("Abrir carpeta de datos", lambda: platform_utils.open_folder(platform_utils.data_dir()))
        m.addSeparator()
        m.addAction("Salir", self.close)
        h = mb.addMenu("&Herramientas")
        self.act_review = h.addAction("Revisar años...", self.open_review)
        h.addSeparator()
        h.addAction("Calibración", self.open_calibration)
        h.addAction("Ajustes...", self.open_settings)
        h.addAction("Conectar Discogs...", self.open_discogs_wizard)
        h.addAction("Reintentar identificación de todos los sin identificar y pendientes",
                    self.retry_identification)
        h.addSeparator()
        h.addAction("Copiar informe de errores", lambda: copy_error_report(self, self._report_extra()))
        a = mb.addMenu("A&yuda")
        a.addAction("Conectar Discogs...", self.open_discogs_wizard)
        a.addAction("Buscar actualizaciones", lambda: self.check_updates(manual=True))
        a.addAction("Acerca de", self.about)

    def _build_discogs_banner(self, layout):
        self.discogs_banner = QWidget()
        bl = QHBoxLayout(self.discogs_banner)
        bl.setContentsMargins(6, 2, 6, 2)
        self.discogs_banner.setStyleSheet("background:#fff4e5; color:#7a4a00")
        bl.addWidget(QLabel("⚠ Discogs ya no acepta tu token (quizá lo regeneraste o lo anulaste). "
                            "Hasta reconectar, los años se buscan sin Discogs."), 1)
        b = QPushButton("Reconectar")
        b.clicked.connect(self.open_discogs_wizard)
        bl.addWidget(b)
        x = QPushButton("Ocultar")
        x.clicked.connect(lambda: self.discogs_banner.setVisible(False))
        bl.addWidget(x)
        self.discogs_banner.setVisible(False)
        layout.insertWidget(0, self.discogs_banner)
        self.lbl_discogs_status = QLabel()
        self.statusBar().addPermanentWidget(self.lbl_discogs_status)
        self.lbl_locked = QLabel()
        self.lbl_locked.setToolTip("Temas marcados como completos (bloqueados)")
        self.statusBar().addPermanentWidget(self.lbl_locked)

    def _build_folder_dock(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.folder_list = QListWidget()
        self.folder_list.setToolTip("Carpetas de música. Quitar una carpeta no borra sus datos ni toca sus archivos.")
        self.folder_list.itemDoubleClicked.connect(self._folder_double_clicked)
        lay.addWidget(QLabel("<b>Carpetas</b>"))
        lay.addWidget(self.folder_list, 1)
        grid = QGridLayout()
        b_add = QPushButton("Añadir carpeta")
        b_add.clicked.connect(self.add_folder)
        b_rm = QPushButton("Quitar carpeta")
        b_rm.clicked.connect(self.remove_folder)
        b_one = QPushButton("Analizar esta carpeta")
        b_one.clicked.connect(self.analyze_selected_folder)
        b_all = QPushButton("Analizar todo")
        b_all.clicked.connect(lambda: self.start_scan_and_analysis(None))
        b_show = QPushButton("Ver solo esta carpeta")
        b_show.clicked.connect(self._show_selected_folder)
        grid.addWidget(b_add, 0, 0)
        grid.addWidget(b_rm, 0, 1)
        grid.addWidget(b_one, 1, 0)
        grid.addWidget(b_all, 1, 1)
        grid.addWidget(b_show, 2, 0, 1, 2)
        lay.addLayout(grid)
        lay.addWidget(QLabel("<b>Progreso</b>"))
        self.progress = QProgressBar()
        self.progress.setFormat("%v / %m")
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        lay.addWidget(self.progress)
        self.lbl_progress = QLabel("Sin tareas")
        self.lbl_progress.setWordWrap(True)
        lay.addWidget(self.lbl_progress)
        row = QHBoxLayout()
        self.btn_pause = QPushButton("⏸ Pausa")
        self.btn_pause.clicked.connect(self.toggle_pause)
        self.btn_cancel = QPushButton("⏹ Cancelar")
        self.btn_cancel.clicked.connect(self.cancel_tasks)
        self.btn_pause.setEnabled(False)
        self.btn_cancel.setEnabled(False)
        row.addWidget(self.btn_pause)
        row.addWidget(self.btn_cancel)
        lay.addLayout(row)
        self.lbl_online = QLabel("")
        self.lbl_online.setWordWrap(True)
        self.lbl_online.setStyleSheet("color:#555")
        lay.addWidget(self.lbl_online)
        self.lbl_model = QLabel("")
        self.lbl_model.setWordWrap(True)
        lay.addWidget(self.lbl_model)
        d = QDockWidget("Biblioteca", self)
        d.setObjectName("biblioteca")
        d.setWidget(w)
        d.setMinimumWidth(260)
        self.addDockWidget(Qt.LeftDockWidgetArea, d)
        self._reload_folders()

    def _build_filters(self) -> QWidget:
        w = QWidget()
        g = QGridLayout(w)
        g.setContentsMargins(0, 0, 0, 0)
        self.f_text = QLineEdit()
        self.f_text.setPlaceholderText("Buscar en artista, título y comentario")
        self.f_text.setClearButtonEnabled(True)
        self.f_ymin, self.f_ymax = QSpinBox(), QSpinBox()
        for s in (self.f_ymin, self.f_ymax):
            s.setRange(1899, 2100)
            s.setSpecialValueText("—")
            s.setValue(1899)
            s.setFixedWidth(70)
        self.f_type = QComboBox()
        self.f_type.addItems(["Tipo: todos", "Melodía", "Vocal", "Dudoso", "Sin clasificar"])
        self.f_genre = QComboBox()
        self._fill_genre_filter()
        self.f_listened = QComboBox()
        self.f_listened.addItems(["Escuchada: todas", "Escuchadas", "No escuchadas"])
        self.f_bmin, self.f_bmax = QSpinBox(), QSpinBox()
        for s in (self.f_bmin, self.f_bmax):
            s.setRange(0, 400)
            s.setSpecialValueText("—")
            s.setValue(0)
            s.setFixedWidth(60)
        self.f_key = QComboBox()
        self.f_key.addItem("Tono: todos", None)
        for k in ALL_CAMELOT:
            self.f_key.addItem(f"{k}  {camelot_name(k)}", k)
        self.f_ext = QComboBox()
        self.f_ext.addItem("Formato: todos", None)
        for e in ("mp3", "flac", "wav", "m4a", "ogg"):
            self.f_ext.addItem(e.upper(), e)
        self.f_ystat = QComboBox()
        for label, val in (("Año: todos", None), ("Sin identificar", "unidentified"), ("Revisar", "review"),
                           ("Pendiente de reintento", "retry"), ("Pendiente", "pending"), ("Manual", "manual")):
            self.f_ystat.addItem(label, val)
        self.f_cmode = QComboBox()
        for label, val in (("Comentario: da igual", "any"), ("Con comentario", "with"),
                           ("Sin comentario", "without"), ("Comentario contiene...", "contains")):
            self.f_cmode.addItem(label, val)
        self.f_ctext = QLineEdit()
        self.f_ctext.setPlaceholderText("texto del comentario")
        self.f_ctext.setEnabled(False)
        self.f_missing = QCheckBox("Mostrar no encontrados")
        self.f_missing.setChecked(True)
        self.f_ref = QCheckBox("Solo referencias")
        self.f_locked = QComboBox()
        self.f_locked.addItems(["Completo: todos", "Completo: sí", "Completo: no"])
        self.btn_folder_filter = QToolButton()
        self.btn_folder_filter.setAutoRaise(True)
        self.btn_folder_filter.clicked.connect(self.clear_folder_filter)
        self.btn_folder_filter.hide()
        b_clear = QPushButton("Limpiar filtros")
        b_clear.clicked.connect(self.clear_filters)
        g.addWidget(self.f_text, 0, 0, 1, 3)
        yr = QHBoxLayout()
        yr.addWidget(QLabel("Año"))
        yr.addWidget(self.f_ymin)
        yr.addWidget(QLabel("a"))
        yr.addWidget(self.f_ymax)
        g.addLayout(yr, 0, 3)
        g.addWidget(self.f_type, 0, 4)
        g.addWidget(self.f_listened, 0, 5)
        br = QHBoxLayout()
        br.addWidget(QLabel("BPM"))
        br.addWidget(self.f_bmin)
        br.addWidget(QLabel("a"))
        br.addWidget(self.f_bmax)
        g.addLayout(br, 0, 6)
        g.addWidget(self.f_key, 1, 0)
        g.addWidget(self.f_ext, 1, 1)
        g.addWidget(self.f_ystat, 1, 2)
        g.addWidget(self.f_cmode, 1, 3)
        g.addWidget(self.f_ctext, 1, 4)
        g.addWidget(self.f_missing, 1, 5)
        g.addWidget(self.f_ref, 1, 6)
        g.addWidget(self.f_genre, 0, 7)
        g.addWidget(self.btn_folder_filter, 0, 8)
        g.addWidget(b_clear, 1, 7)
        g.addWidget(self.f_locked, 1, 8)
        self._folder_filter: str | None = None
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(200)
        self._filter_timer.timeout.connect(self.apply_filters)
        for wdg in (self.f_text, self.f_ctext):
            wdg.textChanged.connect(lambda _=None: self._filter_timer.start())
        for wdg in (self.f_ymin, self.f_ymax, self.f_bmin, self.f_bmax):
            wdg.valueChanged.connect(lambda _=None: self._filter_timer.start())
        for wdg in (self.f_type, self.f_listened, self.f_key, self.f_ext, self.f_ystat, self.f_cmode, self.f_genre,
                    self.f_locked):
            wdg.currentIndexChanged.connect(lambda _=None: self._filter_timer.start())
        self.f_cmode.currentIndexChanged.connect(lambda _=None: self.f_ctext.setEnabled(self.f_cmode.currentData() == "contains"))
        self.f_missing.toggled.connect(lambda _=None: self._filter_timer.start())
        self.f_ref.toggled.connect(lambda _=None: self._filter_timer.start())
        return w

    def _fill_genre_filter(self):
        cur = self.f_genre.currentData() if self.f_genre.count() else None
        self.f_genre.blockSignals(True)
        self.f_genre.clear()
        self.f_genre.addItem("Género: todos", None)
        for g in self.cfg.genres:
            self.f_genre.addItem(g, g)
        self.f_genre.addItem("Sin género", "none")
        self.f_genre.addItem("Solo sugeridos sin confirmar", "suggested")
        i = self.f_genre.findData(cur)
        self.f_genre.setCurrentIndex(max(i, 0))
        self.f_genre.blockSignals(False)

    # ------------------------------------------------------------------ filtros
    def apply_filters(self):
        f = Filters(
            text=self.f_text.text().strip(),
            year_min=self.f_ymin.value() if self.f_ymin.value() > 1899 else None,
            year_max=self.f_ymax.value() if self.f_ymax.value() > 1899 else None,
            vtype={1: "melodia", 2: "vocal", 3: "dudoso", 4: "none"}.get(self.f_type.currentIndex()),
            genre=self.f_genre.currentData() if self.f_genre.currentData() != "suggested" else None,
            genre_suggested=self.f_genre.currentData() == "suggested",
            listened={1: True, 2: False}.get(self.f_listened.currentIndex()),
            bpm_min=self.f_bmin.value() or None,
            bpm_max=self.f_bmax.value() or None,
            musical_key=self.f_key.currentData(),
            ext=self.f_ext.currentData(),
            year_status=self.f_ystat.currentData(),
            comment_mode=self.f_cmode.currentData(),
            comment_text=self.f_ctext.text().strip(),
            show_missing=self.f_missing.isChecked(),
            folder=self._folder_filter,
            only_reference=self.f_ref.isChecked(),
            locked={1: True, 2: False}.get(self.f_locked.currentIndex()),
        )
        self.proxy.set_filters(f)
        self._update_counts()

    def clear_filters(self):
        widgets = (self.f_text, self.f_ctext, self.f_ymin, self.f_ymax, self.f_bmin, self.f_bmax,
                   self.f_type, self.f_listened, self.f_key, self.f_ext, self.f_ystat, self.f_cmode,
                   self.f_missing, self.f_ref, self.f_genre, self.f_locked)
        for w in widgets:
            w.blockSignals(True)
        self.f_text.clear()
        self.f_ctext.clear()
        self.f_ymin.setValue(1899)
        self.f_ymax.setValue(1899)
        self.f_bmin.setValue(0)
        self.f_bmax.setValue(0)
        for c in (self.f_type, self.f_listened, self.f_key, self.f_ext, self.f_ystat, self.f_cmode, self.f_genre,
                  self.f_locked):
            c.setCurrentIndex(0)
        self.f_missing.setChecked(True)
        self.f_ref.setChecked(False)
        for w in widgets:
            w.blockSignals(False)
        self.f_ctext.setEnabled(False)
        self.clear_folder_filter()

    def _filter_folder(self, folder: str):
        self._folder_filter = folder
        self.btn_folder_filter.setText(f"📁 {os.path.basename(folder) or folder}  ✕")
        self.btn_folder_filter.setToolTip(f"Viendo solo {folder}\nPulsa para volver a ver todas las carpetas.")
        self.btn_folder_filter.show()
        self.apply_filters()

    def clear_folder_filter(self):
        """Quita solo el filtro de carpeta; los demás filtros se quedan."""
        self._folder_filter = None
        self.btn_folder_filter.hide()
        self.apply_filters()

    def _folder_double_clicked(self, item):
        folder = item.data(Qt.UserRole)          # None en «Todas las carpetas»
        if folder:
            self._filter_folder(folder)
        else:
            self.clear_folder_filter()

    def _show_selected_folder(self):
        it = self.folder_list.currentItem()
        if it is not None:
            self._folder_double_clicked(it)

    def _update_counts(self):
        total = self.model.rowCount()
        shown = self.proxy.rowCount()
        self.lbl_rows.setText(f"{shown} de {total} temas")
        n_locked = sum(1 for r in self.model.rows if r.get("locked"))
        self.lbl_locked.setText(f"🔒 {n_locked} de {total} completos")

    # ------------------------------------------------------------------ tabla
    def _source_row(self, proxy_index: QModelIndex) -> int:
        return self.proxy.mapToSource(proxy_index).row()

    def _track_at(self, proxy_index: QModelIndex) -> dict:
        return self.model.track_at(self._source_row(proxy_index))

    def selected_ids(self) -> list[int]:
        rows = self.table.selectionModel().selectedRows()
        return [self.proxy.data(r, ID_ROLE) for r in rows]

    def _cell_clicked(self, index: QModelIndex):
        key = COLUMNS[index.column()].key
        t = self._track_at(index)
        if key == "play":
            self.play_or_pause(t["id"])
        elif key == "locked":
            ids = self.selected_ids()
            if t["id"] not in ids or len(ids) < 2:
                ids = [t["id"]]
            self.set_locked(ids, not bool(t.get("locked")))
        elif key == "open":
            self.open_folder_of(t["id"])
        elif key == "listened":
            # un clic en la casilla: si hay varias filas seleccionadas, se aplica a todas
            ids = self.selected_ids()
            if t["id"] not in ids or len(ids) < 2:
                ids = [t["id"]]
            new_val = not bool(t["listened"])
            db.set_listened(self.conn, ids, new_val)
            for tid in ids:
                self.model.refresh_track(tid)
                self._listened_changed_by_user(tid, new_val)
        # B1: un clic en Tipo no hace nada; el tipo se corrige en el panel de detalle

    def _cell_double_clicked(self, index: QModelIndex):
        key = COLUMNS[index.column()].key
        if key in ("play", "locked", "listened", "open"):
            return                      # ya lo gestiona el clic simple
        t = self._track_at(index)
        if COLUMNS[index.column()].editable and t.get("locked"):
            self.statusBar().showMessage(LOCKED_MSG, 8000)
            return
        if not COLUMNS[index.column()].editable:
            self.play(t["id"])

    def _row_changed(self, current: QModelIndex, _prev):
        if current.isValid():
            self.detail.show_track(self._track_at(current)["id"])

    def _header_menu(self, pos):
        menu = QMenu(self)
        for i, c in enumerate(COLUMNS):
            a = QAction(c.header if c.key not in ("play", "open") else f"{c.header} ({c.tooltip})", menu)
            a.setCheckable(True)
            a.setChecked(not self.table.isColumnHidden(i))
            a.toggled.connect(lambda checked, i=i: self.table.setColumnHidden(i, not checked))
            menu.addAction(a)
        menu.exec(self.table.horizontalHeader().mapToGlobal(pos))

    def _row_menu(self, pos):
        idx = self.table.indexAt(pos)
        if not idx.isValid():
            return
        ids = self.selected_ids() or [self._track_at(idx)["id"]]
        t = self._track_at(idx)
        m = QMenu(self)
        m.addAction("▶ Reproducir", lambda: self.play(t["id"]))
        m.addAction("📁 Abrir carpeta", lambda: self.open_folder_of(t["id"]))
        m.addSeparator()
        m.addAction(f"Marcar como escuchada ({len(ids)})", lambda: self._set_listened(ids, True))
        m.addAction(f"Marcar como no escuchada ({len(ids)})", lambda: self._set_listened(ids, False))
        m.addSeparator()
        m.addAction(f"🔒 Marcar como completo ({len(ids)})", lambda: self.set_locked(ids, True))
        m.addAction(f"Desmarcar completo ({len(ids)})...", lambda: self.set_locked(ids, False))
        m.addSeparator()
        m.addAction(f"Exportar selección ({len(ids)})...", lambda: self.export_selection(ids))
        m.addSeparator()
        m.addAction("Reanalizar", lambda: self.reanalyze(ids))
        m.addAction(f"Reintentar identificación ({len(ids)})", lambda: self.reidentify(ids))
        n_rev = sum(1 for tid in ids if (db.get_track(self.conn, tid) or {"year_status": None})["year_status"] == "review")
        a = m.addAction(f"✔ Aceptar la mejor candidata de año ({n_rev})", lambda: self.accept_best(ids))
        a.setEnabled(n_rev > 0)
        m.addSeparator()
        m.addAction("Copiar ruta", lambda: QGuiApplication.clipboard().setText(t["path"]))
        m.exec(self.table.viewport().mapToGlobal(pos))

    def accept_best(self, ids):
        ids, skipped_locked = db.split_locked(self.conn, ids)
        rev = [tid for tid in ids if (db.get_track(self.conn, tid) or {"year_status": None})["year_status"] == "review"]
        if len(rev) > 1 and QMessageBox.question(
                self, APP_NAME, f"¿Aceptar la mejor candidata de año en {len(rev)} temas?\n"
                "Quedarán como año manual.") != QMessageBox.Yes:
            return
        done, skipped = review.accept_best(self.conn, rev)
        for tid in rev:
            self._track_changed(tid)
        self.statusBar().showMessage(f"Año aceptado en {done} temas" + (f", {skipped} omitidos" if skipped else "")
                                     + self._skipped_text(skipped_locked), 10000)
        self._update_review_action()

    def open_review(self):
        dlg = ReviewDialog(self.conn, self)
        dlg.changed.connect(self._track_changed)
        dlg.show_requested.connect(self.select_track)
        dlg.finished.connect(lambda _r: self._update_review_action())
        self._review_dialog = dlg
        dlg.show()

    def select_track(self, tid: int) -> bool:
        """Selecciona el tema y lo centra en la vista. Si los filtros lo ocultan, se
        limpian (avisando). Devuelve True si se quitaron filtros."""
        row = self.model.index_by_id.get(tid)
        if row is None:
            return False
        cleared = False
        pidx = self.proxy.mapFromSource(self.model.index(row, COL["artist"]))
        if not pidx.isValid():      # oculto por los filtros: se limpian
            self.clear_filters()
            cleared = True
            pidx = self.proxy.mapFromSource(self.model.index(row, COL["artist"]))
        if pidx.isValid():
            self.table.selectRow(pidx.row())
            self.table.scrollTo(pidx, QAbstractItemView.PositionAtCenter)
            self.table.setFocus()
        self.detail.show_track(tid)
        self.raise_()
        return cleared

    def goto_playing(self, tid: int):
        if self.select_track(tid):
            self.statusBar().showMessage("Los filtros ocultaban el tema que suena: se han quitado", 8000)

    def _update_review_action(self):
        n = self.conn.execute("SELECT COUNT(*) FROM tracks WHERE year_status='review' AND status!='not_found' "
                              "AND COALESCE(year_src,'') NOT IN ('manual','discogs_manual')").fetchone()[0]
        self.act_review.setText(f"Revisar años ({n})...")

    # ------------------------------------------------------------------ C3: filas completas
    @staticmethod
    def _skipped_text(n: int) -> str:
        return f" — {n} completos saltados" if n else ""

    def set_locked(self, ids: list[int], value: bool) -> bool:
        """Marca o desmarca como completo. Desmarcar pide confirmación; marcar, solo si faltan
        año, tipo o género. Devuelve True si se cambió."""
        rows = [db.get_track(self.conn, t) for t in ids]
        rows = [r for r in rows if r is not None and bool(r["locked"]) != value]
        if not rows:
            return False
        if value:
            missing = [(r, db.missing_key_fields(r)) for r in rows]
            missing = [(r, m) for r, m in missing if m]
            if missing:
                lines = [f"• {r['artist'] or ''} — {r['title'] or r['filename']}: falta {', '.join(m)}".replace(
                    "•  — ", "• ") for r, m in missing[:10]]
                if len(missing) > 10:
                    lines.append(f"... y {len(missing) - 10} más")
                if QMessageBox.question(self, APP_NAME, "Faltan datos: ¿marcar como completo igualmente?\n\n"
                                        + "\n".join(lines), QMessageBox.Yes | QMessageBox.No,
                                        QMessageBox.No) != QMessageBox.Yes:
                    return False
        else:
            if QMessageBox.question(
                    self, APP_NAME, f"¿Desbloquear {len(rows)} tema{'s' if len(rows) != 1 else ''}?\n\n"
                    "Volverán a poder editarse, y los procesos automáticos (reanálisis, identificación, "
                    "calibración) podrán cambiar sus datos no manuales.",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return False
        changed = [r["id"] for r in rows]
        db.set_locked(self.conn, changed, value)
        for tid in changed:
            self._track_changed(tid)
        self._update_counts()
        self.calibration.schedule_reload()
        return True

    def _set_listened(self, ids, val):
        db.set_listened(self.conn, ids, val)
        for tid in ids:
            self.model.refresh_track(tid)
            self._listened_changed_by_user(tid, val)

    def _listened_changed_by_user(self, tid, val):
        if val:
            self.player.user_marked(tid)
        else:
            self.player.user_unmarked(tid)

    def _track_changed(self, tid):
        self.model.refresh_track(tid)
        if self.detail.track_id == tid:
            self.detail.show_track(tid)

    def _queue_refresh(self, tid):
        self._pending_refresh.add(tid)

    def _flush_refresh(self):
        if not self._pending_refresh:
            return
        ids, self._pending_refresh = self._pending_refresh, set()
        for tid in ids:
            self.model.refresh_track(tid)
        if self.detail.track_id in ids:
            self.detail.show_track(self.detail.track_id)
        self._update_counts()

    # ------------------------------------------------------------------ acciones por tema
    def play(self, tid: int):
        t = db.get_track(self.conn, tid)
        if t is None:
            return
        name = f"{t['artist'] or ''} — {t['title'] or t['filename']}".strip(" —")
        self.player.play_track(tid, t["path"], name)

    def play_or_pause(self, tid: int):
        """C1: en la fila que suena, un clic alterna pausa y reproducir."""
        if tid == self.player.track_id:
            self.player.toggle()
        else:
            self.play(tid)

    def _player_started(self, tid: int):
        self.model.set_playing(tid)
        self.calibration.set_playing(tid, self.player.is_playing())

    def _player_stopped(self):
        self.model.set_playing(None)
        self.calibration.set_playing(None, False)

    def _player_state(self, playing: bool):
        self.model.set_playing_active(playing)
        self.calibration.set_playing(self.player.track_id, playing)

    def _auto_listened(self, tid: int):
        db.set_listened(self.conn, [tid], True)
        self.model.refresh_track(tid)

    def open_folder_of(self, tid: int):
        t = db.get_track(self.conn, tid)
        if t is None:
            return
        if not platform_utils.open_in_explorer(t["path"]):
            QMessageBox.warning(self, APP_NAME, f"El archivo ya no está en su ruta:\n{t['path']}\n\n"
                                "Sus datos se conservan. Si lo has movido, añade la carpeta nueva y analízala: "
                                "se recupera solo por su huella.")

    def reanalyze(self, ids):
        skipped = library.enqueue_reanalysis(self.conn, ids)
        if skipped:
            self.statusBar().showMessage(f"Reanálisis: {len(ids) - skipped} en cola{self._skipped_text(skipped)}",
                                         10000)
        if len(ids) > skipped:
            self.start_analysis(None)

    def reidentify(self, ids):
        ids, skipped = db.split_locked(self.conn, ids)
        if skipped:
            self.statusBar().showMessage(f"Identificación: {len(ids)} en cola{self._skipped_text(skipped)}", 10000)
        if not ids:
            return
        db.enqueue(self.conn, ids, "identify", force=True, priority=5)
        self.start_identification()

    def retry_identification(self):
        """Todos los 'sin identificar' y 'pendiente de reintento' (los manuales no se tocan)."""
        ids = [r["id"] for r in self.conn.execute(
            "SELECT id FROM tracks WHERE status='ok' AND analyzed=1 AND year_status IN ('unidentified','retry') "
            "AND locked=0 AND COALESCE(year_src,'') NOT IN ('manual','discogs_manual')")]
        skipped = self.conn.execute(
            "SELECT COUNT(*) FROM tracks WHERE status='ok' AND analyzed=1 AND year_status IN ('unidentified','retry') "
            "AND locked=1 AND COALESCE(year_src,'') NOT IN ('manual','discogs_manual')").fetchone()[0]
        self.conn.execute("UPDATE queue SET state='pending', next_try=0, attempts=0 "
                          "WHERE task='identify' AND state IN ('pending','error')")
        self.conn.commit()
        if ids:
            db.enqueue(self.conn, ids, "identify", force=True, priority=3)
        self.statusBar().showMessage(f"Reintentando la identificación de {len(ids)} temas"
                                     + self._skipped_text(skipped), 8000)
        self.start_identification()

    # ------------------------------------------------------------------ carpetas
    def _reload_folders(self):
        self.folder_list.clear()
        all_item = QListWidgetItem(ALL_FOLDERS)
        f = all_item.font()
        f.setBold(True)
        all_item.setFont(f)
        all_item.setToolTip("Doble clic para ver los temas de todas las carpetas")
        self.folder_list.addItem(all_item)
        for f in db.list_folders(self.conn):
            it = QListWidgetItem(f)
            it.setData(Qt.UserRole, f)
            self.folder_list.addItem(it)

    def _selected_folder(self) -> str | None:
        """Carpeta seleccionada en la lista; None si no hay ninguna o es «Todas las carpetas»."""
        it = self.folder_list.currentItem()
        return it.data(Qt.UserRole) if it is not None else None

    def add_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Elegir carpeta de música")
        if not path:
            return
        db.add_folder(self.conn, path)
        self._reload_folders()
        items = self.folder_list.findItems(os.path.normpath(path), Qt.MatchExactly)
        if items:
            self.folder_list.setCurrentItem(items[0])
        if QMessageBox.question(self, APP_NAME, "Carpeta añadida. ¿Analizarla ahora?") == QMessageBox.Yes:
            self.start_scan_and_analysis(os.path.normpath(path))

    def remove_folder(self):
        folder = self._selected_folder()
        if not folder:
            QMessageBox.information(self, APP_NAME, "Selecciona primero una carpeta de la lista.")
            return
        if QMessageBox.question(self, APP_NAME, f"¿Quitar de la lista la carpeta?\n{folder}\n\n"
                                "No se borran sus datos (escuchadas, comentarios, años) ni se toca ningún archivo.") \
                != QMessageBox.Yes:
            return
        db.remove_folder(self.conn, folder)
        if self._folder_filter == folder:
            self.clear_folder_filter()
        self._reload_folders()

    def analyze_selected_folder(self):
        folder = self._selected_folder()
        if not folder:
            QMessageBox.information(self, APP_NAME, "Selecciona primero una carpeta de la lista "
                                    "(o usa «Analizar todo»).")
            return
        self.start_scan_and_analysis(folder)

    # ------------------------------------------------------------------ tareas
    def _busy(self) -> bool:
        return any(w is not None and w.isRunning() for w in (self.scan_worker, self.analysis_worker))

    def start_scan_and_analysis(self, folder: str | None):
        if self._busy():
            QMessageBox.information(self, APP_NAME, "Ya hay un análisis en marcha. Espera a que termine o cancélalo.")
            return
        folders = [folder] if folder else db.list_folders(self.conn)
        if not folders:
            QMessageBox.information(self, APP_NAME, "Añade primero una carpeta de música.")
            return
        missing = [f for f in folders if not os.path.isdir(f)]
        if missing:
            QMessageBox.warning(self, APP_NAME, "Estas carpetas no existen ahora mismo (¿disco desconectado?):\n"
                                + "\n".join(missing))
            folders = [f for f in folders if f not in missing]
            if not folders:
                return
        self._after_scan = (folder,)
        self.scan_worker = ScanWorker(folders, self)
        self.scan_worker.progress.connect(lambda i, p: self.lbl_progress.setText(f"Buscando archivos: {i}\n{os.path.basename(p)}"))
        self.scan_worker.finished_scan.connect(self._scan_done)
        self.progress.setRange(0, 0)
        self.btn_cancel.setEnabled(True)
        self.btn_pause.setEnabled(False)
        self.scan_worker.start()

    def _scan_done(self, stats):
        self.model.reload()
        self.apply_filters()
        msg = f"Escaneo: {stats['new']} nuevos, {stats['moved']} recuperados, {stats['not_found']} no encontrados"
        if stats["error"]:
            msg += f", {stats['error']} con error"
        if stats.get("folder_errors"):
            msg += f", {stats['folder_errors']} carpeta(s) no se pudieron leer (ver el registro)"
        if stats.get("retry"):
            msg += f", {stats['retry']} pendientes de reintento vuelven a buscarse"
        self.statusBar().showMessage(msg, 15000)
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        folder = self._after_scan[0] if self._after_scan else None
        self._after_scan = None
        if self.scan_worker and self.scan_worker._stop.is_set():
            self._tasks_idle("Cancelado")
            return
        self.start_analysis(folder)

    def start_analysis(self, folder: str | None):
        if self.analysis_worker is not None and self.analysis_worker.isRunning():
            return
        if db.count_pending(self.conn, "analyze", folder) == 0:
            self._tasks_idle("Nada pendiente de analizar")
            self.start_identification(folder)
            return
        self.analysis_worker = AnalysisWorker(self.cfg, folder, self)
        self.analysis_worker.progress.connect(self._analysis_progress)
        self.analysis_worker.track_done.connect(self._queue_refresh)
        self.analysis_worker.track_done.connect(self._maybe_reload_calibration)
        self.analysis_worker.finished_analysis.connect(self._analysis_done)
        self.btn_pause.setEnabled(True)
        self.btn_pause.setText("⏸ Pausa")
        self.btn_cancel.setEnabled(True)
        self.lbl_progress.setText("Preparando análisis...")
        self.progress.setRange(0, max(db.count_pending(self.conn, "analyze", folder), 1))
        self.progress.setValue(0)
        self.progress.setTextVisible(True)
        self.analysis_worker.start()
        self.start_identification(folder)

    def _maybe_reload_calibration(self, tid: int):
        if self.tabs.currentWidget() is self.calibration:
            t = db.get_track(self.conn, tid)
            if t is not None and t["is_reference"]:
                self.calibration.schedule_reload()

    def _analysis_progress(self, done, total, path):
        self.progress.setRange(0, max(total, 1))
        self.progress.setValue(done)
        self.lbl_progress.setText(f"Analizando {done} de {total}\n{os.path.basename(path)}")

    def _analysis_done(self, reason):
        errors = self.analysis_worker.runner.errors if self.analysis_worker else 0
        self._flush_refresh()
        text = {"terminado": "Análisis terminado", "cancelado": "Análisis cancelado (lo pendiente se retoma después)",
                "nada": "Nada pendiente de analizar"}.get(reason, reason)
        if errors:
            text += f" — {errors} archivos con error (ver columna Estado)"
        self._tasks_idle(text)

    def _tasks_idle(self, text):
        self.progress.setTextVisible(False)
        self.btn_pause.setEnabled(False)
        self.btn_cancel.setEnabled(bool(self.identify_worker and self.identify_worker.isRunning()))
        self.lbl_progress.setText(text)
        self.statusBar().showMessage(text, 15000)

    def start_identification(self, folder: str | None = None):
        if not self.cfg.online_enabled:
            self.lbl_online.setText("Búsqueda online desactivada en Ajustes")
            return
        if self.identify_worker is not None and self.identify_worker.isRunning():
            return
        self.identify_worker = IdentifyWorker(
            self.cfg, analysis_running=lambda: bool(self.analysis_worker and self.analysis_worker.isRunning()),
            folder=None, parent=self)
        self.identify_worker.track_done.connect(self._queue_refresh)
        self.identify_worker.status.connect(self.lbl_online.setText)
        self.identify_worker.finished_identify.connect(self._identify_done)
        self.btn_cancel.setEnabled(True)
        self.identify_worker.start()

    def _identify_done(self, result):
        self._flush_refresh()
        self._update_review_action()
        self._update_discogs_status()
        n = db.count_pending(self.conn, "identify")
        if result.startswith("error"):
            self.lbl_online.setText("Error en la identificación online (ver informe de errores)")
        elif n:
            self.lbl_online.setText(f"Año online: {n} temas pendientes (se reintentarán más tarde)")
        else:
            self.lbl_online.setText("")
        if not self._busy():
            self.btn_cancel.setEnabled(False)

    def toggle_pause(self):
        w = self.analysis_worker
        if not w or not w.isRunning():
            return
        if w.paused:
            w.resume()
            if self.identify_worker:
                self.identify_worker.resume()
            self.btn_pause.setText("⏸ Pausa")
            self.statusBar().showMessage("Análisis reanudado", 5000)
        else:
            w.pause()
            if self.identify_worker:
                self.identify_worker.pause()
            self.btn_pause.setText("▶ Reanudar")
            self.lbl_progress.setText(self.lbl_progress.text().split("\n")[0] + "\n(en pausa)")

    def cancel_tasks(self):
        if self.scan_worker and self.scan_worker.isRunning():
            self.scan_worker.stop()
        if self.analysis_worker and self.analysis_worker.isRunning():
            self.analysis_worker.cancel()
            self.lbl_progress.setText("Cancelando (terminando los temas en curso)...")
        if self.identify_worker and self.identify_worker.isRunning():
            self.identify_worker.stop()

    def check_updates(self, manual: bool = False):
        from .update_dialog import CheckWorker

        if getattr(self, "_check_worker", None) is not None and self._check_worker.isRunning():
            return
        self._check_worker = w = CheckWorker(self.cfg, manual, self)
        w.found.connect(lambda rel: self._update_found(rel, manual))
        w.failed.connect(lambda msg: QMessageBox.information(
            self, APP_NAME, f"No se pudo comprobar si hay actualizaciones:\n{msg}"))
        if manual:
            self.statusBar().showMessage("Buscando actualizaciones...", 5000)
        w.start()

    def _update_found(self, rel, manual: bool):
        from .update_dialog import UpdateDialog, start_update

        if rel is None:
            if manual:
                QMessageBox.information(self, APP_NAME, f"Tienes la última versión ({__version__}).")
            return
        if UpdateDialog(rel, self).exec():
            start_update(self, rel)

    def _startup(self):
        from .. import updater
        from .update_dialog import show_result_if_any

        updater.cleanup_staging()
        show_result_if_any(self)
        if self.cfg.check_updates:
            QTimer.singleShot(3000, self.check_updates)     # sin bloquear el arranque; máx. 1 vez cada 24 h
        discogs_account.migrate_plaintext(self.cfg)
        if not self.cfg.first_run_done:
            FirstRunDialog(self.cfg, self).exec()
            self.cfg.first_run_done = True
            config_mod.save(self.cfg)
        if not self.cfg.discogs_wizard_shown:
            self.cfg.discogs_wizard_shown = True
            config_mod.save(self.cfg)
            if not discogs_account.get_token():
                self.open_discogs_wizard()
        self._update_discogs_status()
        self.revalidate_discogs()
        pend_a = db.count_pending(self.conn, "analyze")
        if pend_a:
            self.statusBar().showMessage(f"Retomando lo pendiente: {pend_a} temas por analizar", 10000)
            self.start_analysis(None)
        elif db.count_pending(self.conn, "identify"):
            self.start_identification()

    # ------------------------------------------------------------------ Discogs
    def open_discogs_wizard(self):
        dlg = ConnectDiscogsDialog(self.cfg, self)
        dlg.connected.connect(self._discogs_connected)
        dlg.disconnected.connect(self._update_discogs_status)
        dlg.exec()
        self._update_discogs_status()

    def revalidate_discogs(self):
        """En cada arranque, en segundo plano: ¿sigue funcionando el token?"""
        token = discogs_account.get_token()
        if not token:
            return
        self._discogs_check = IdentityWorker(token, self)
        self._discogs_check.done.connect(self._discogs_revalidated)
        self._discogs_check.start()

    def _discogs_revalidated(self, state: str, user: str, _msg: str):
        if state == "ok":
            discogs_account.set_status(self.cfg, discogs_account.STATUS_CONNECTED, user)
        elif state == "invalid":
            discogs_account.set_status(self.cfg, discogs_account.STATUS_INVALID)
        # 'error' (sin conexión): se conserva el token y el estado; se volverá a probar en el próximo arranque
        self._update_discogs_status()

    def _discogs_connected(self, _user: str):
        self._update_discogs_status()
        # los temas sin año o por revisar se vuelven a buscar, ahora también en Discogs
        ids = [r["id"] for r in self.conn.execute(
            "SELECT id FROM tracks WHERE status='ok' AND analyzed=1 AND year_status IN ('unidentified','review') "
            "AND locked=0 AND COALESCE(year_src,'') NOT IN ('manual','discogs_manual')")]
        if ids:
            self.reidentify(ids)

    def _update_discogs_status(self):
        self.lbl_discogs_status.setText(discogs_account.status_text(self.cfg))
        invalid = bool(discogs_account.get_token()) and self.cfg.discogs_status == discogs_account.STATUS_INVALID
        self.discogs_banner.setVisible(invalid)

    # ------------------------------------------------------------------ otros
    def _update_model_banner(self):
        clf = library.load_classifier()
        if clf is None:
            self.lbl_model.setText("<span style='color:#b26a00'>⚠ El detector de melodía/vocal aún no está "
                                   "entrenado: el Tipo queda sin clasificar. Usa la pestaña Calibración.</span>")
        else:
            self.lbl_model.setText(f"<span style='color:#555'>Detector de voz: {clf.description}</span>")

    def open_calibration(self):
        self.tabs.setCurrentWidget(self.calibration)

    def _tab_changed(self, i: int):
        if self.tabs.widget(i) is self.calibration:
            self.calibration.reload()

    def _show_in_library(self, tid: int):
        self.tabs.setCurrentIndex(0)
        self.select_track(tid)

    def open_settings(self):
        dlg = SettingsDialog(self.cfg, self, conn=self.conn)
        dlg.recompute_needed.connect(self._settings_changed)
        dlg.check_updates_requested.connect(lambda: self.check_updates(manual=True))
        if dlg.exec():
            self.player.set_listened_seconds(self.cfg.listened_seconds)
            self._fill_genre_filter()
            self.model.reload()
            self.apply_filters()
            self.calibration.reload()        # C2b: la lista de géneros genera las secciones

    def _settings_changed(self):
        library.recompute_from_analysis(self.conn, self.cfg, library.load_classifier())
        self.model.reload()
        self.apply_filters()
        self._update_model_banner()

    def export_selection(self, ids):
        from .export_dialog import run_export

        run_export(self, self.conn, self.cfg, ids)

    def export_csv(self):
        path, _ = QFileDialog.getSaveFileName(self, "Exportar a CSV", "analizador_makina.csv", "CSV (*.csv)")
        if not path:
            return
        cols = [i for i, c in enumerate(COLUMNS)
                if c.key not in ("play", "open") and not self.table.isColumnHidden(i)]
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as fh:
                w = csv.writer(fh, delimiter=";")
                w.writerow([COLUMNS[i].header for i in cols] + ["Ruta"])
                for r in range(self.proxy.rowCount()):
                    row = []
                    for i in cols:
                        idx = self.proxy.index(r, i)
                        if COLUMNS[i].key == "listened":
                            t = self._track_at(idx)
                            row.append("sí" if t["listened"] else "no")
                        elif COLUMNS[i].key == "bpm":
                            t = self._track_at(idx)
                            row.append("" if t["bpm"] is None else f"{t['bpm']:.1f}".replace(".", ","))
                        else:
                            row.append(self.proxy.data(idx, Qt.DisplayRole) or "")
                    row.append(self._track_at(self.proxy.index(r, 0))["path"])
                    w.writerow(row)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, f"No se pudo guardar el CSV:\n{e}")
            return
        self.statusBar().showMessage(f"Exportados {self.proxy.rowCount()} temas a {path}", 10000)

    def about(self):
        dlg = SettingsDialog(self.cfg, self, conn=self.conn, tab="about")
        dlg.recompute_needed.connect(self._settings_changed)
        dlg.check_updates_requested.connect(lambda: self.check_updates(manual=True))
        dlg.exec()

    def _report_extra(self) -> dict:
        n = self.conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0]
        clf = library.load_classifier()
        return {"Versión": __version__,
                "Temas en biblioteca": n,
                "Pendientes de análisis": db.count_pending(self.conn, "analyze"),
                "Pendientes de año": db.count_pending(self.conn, "identify"),
                "Detector de voz": clf.description if clf else "sin entrenar",
                "Discogs": discogs_account.status_text(self.cfg)}

    def closeEvent(self, ev):
        running = self._busy() or (self.identify_worker and self.identify_worker.isRunning())
        if running:
            self.cancel_tasks()
            for w in (self.scan_worker, self.analysis_worker, self.identify_worker):
                if w is not None:
                    w.wait(15000)
        self.player.stop()
        self.cfg.volume = self.player.volume()
        self.cfg.hidden_columns = [c.key for i, c in enumerate(COLUMNS) if self.table.isColumnHidden(i)]
        self.cfg.column_widths = {c.key: self.table.columnWidth(i) for i, c in enumerate(COLUMNS)
                                  if not self.table.isColumnHidden(i)}
        self.cfg.window_geometry = bytes(self.saveGeometry().toBase64()).decode()
        self.cfg.window_state = bytes(self.saveState().toBase64()).decode()
        config_mod.save(self.cfg)
        super().closeEvent(ev)
