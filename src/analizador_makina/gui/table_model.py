"""Modelo de la tabla principal y filtro por proxy (fluido con miles de filas).

Todas las filas se cargan en memoria (5.000 temas son unos pocos MB). El filtro
y el orden trabajan sobre esa lista, sin consultar la base de datos.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtGui import QBrush, QColor, QFont

from .. import db
from ..musical_key import camelot_name, parse_key
from .delegates import LOCKED_ROLE, PLAY_STATE_ROLE

SORT_ROLE = Qt.UserRole + 1
ID_ROLE = Qt.UserRole + 2


@dataclass(frozen=True)
class Column:
    key: str
    header: str
    width: int
    editable: bool = False
    tooltip: str = ""


COLUMNS = [
    Column("play", "", 38, tooltip="Reproducir; en la fila que suena, pausa / continuar"),
    Column("open", "📁", 30, tooltip="Abrir la carpeta en el Explorador"),
    Column("listened", "Escuchada", 78),
    Column("locked", "Completo", 80, tooltip="Fila completa: bloqueada, nada la modifica (ni tú ni los procesos\n"
                                              "automáticos). Para editarla, desmárcala (pide confirmación)."),
    Column("artist", "Artista", 180, True),
    Column("title", "Título", 220, True),
    Column("year", "Año", 55, True),
    Column("vtype", "Tipo", 70, tooltip="Melodía, Vocal o Dudoso. Se corrige en el panel de detalle"),
    Column("vocal_prob", "Prob. vocal", 70, tooltip="Probabilidad de vocal según el detector"),
    Column("genre", "Género", 100, True, tooltip="Doble clic para elegir. En cursiva y gris: sugerido"),
    Column("bpm", "BPM", 55, True),
    Column("musical_key", "Tono", 55, True),
    Column("duration", "Duración", 65),
    Column("ext", "Formato", 60),
    Column("bitrate", "Bitrate", 60),
    Column("comment", "Comentario", 200, True),
    Column("year_origin", "Origen del año", 110),
    Column("folder", "Carpeta", 260),
    Column("status", "Estado", 90),
]
COL = {c.key: i for i, c in enumerate(COLUMNS)}

STATUS_LABELS = {"ok": "", "not_found": "No encontrado", "error": "Error"}
TYPE_LABELS = {"melodia": "Melodía", "vocal": "Vocal", "dudoso": "Dudoso", None: "", "": ""}
PLAYING_BG = QColor("#ffe7a3")
LISTENED_BG = QColor("#2e9e44")
LOCKED_BG = QColor("#eef1f6")      # fila completa: tono sutil que no dificulta la lectura
LOCKED_MSG = "Este tema está marcado como completo: desmárcalo en la columna «Completo» para editarlo."


def fmt_duration(sec) -> str:
    if not sec:
        return ""
    sec = int(round(sec))
    return f"{sec // 60}:{sec % 60:02d}"


def year_origin(r: dict) -> str:
    src = r.get("year_src")
    if src in ("manual", "discogs_manual"):
        return "Manual"
    if r.get("year") and src in ("tag", "online"):
        label = db.SOURCE_LABELS[src]
        return label + (" ⚠" if r.get("year_warning") else "")
    st = r.get("year_status") or "pending"
    return db.YEAR_STATUS_LABELS.get(st, st) or ("Online" if r.get("year") else "")


def _check_value(value) -> int:
    """Qt.CheckState o entero -> entero (0, 1, 2)."""
    if hasattr(value, "value"):
        return int(value.value)
    try:
        return int(value)
    except (TypeError, ValueError):
        return 2 if value else 0


class TrackTableModel(QAbstractTableModel):
    def __init__(self, conn, parent=None):
        super().__init__(parent)
        self.conn = conn
        self.rows: list[dict] = []
        self.index_by_id: dict[int, int] = {}
        self.on_error = None  # callback(msg) para avisos de validación
        self.on_changed = None  # callback(track_id)
        self.playing_id: int | None = None
        self.playing_active = False     # suena (True) o está en pausa (False)

    def set_playing_active(self, active: bool):
        self.playing_active = bool(active)
        i = self.index_by_id.get(self.playing_id)
        if i is not None:
            self.dataChanged.emit(self.index(i, 0), self.index(i, 0))

    def set_playing(self, track_id: int | None):
        old, self.playing_id = self.playing_id, track_id
        if track_id is None:
            self.playing_active = False
        for tid in (old, track_id):
            i = self.index_by_id.get(tid)
            if i is not None:
                self.dataChanged.emit(self.index(i, 0), self.index(i, len(COLUMNS) - 1))

    # -- carga
    def reload(self):
        self.beginResetModel()
        self.rows = [dict(r) for r in self.conn.execute("SELECT * FROM tracks ORDER BY id")]
        self.index_by_id = {r["id"]: i for i, r in enumerate(self.rows)}
        self.endResetModel()

    def refresh_track(self, track_id: int):
        row = db.get_track(self.conn, track_id)
        i = self.index_by_id.get(track_id)
        if row is None:
            return
        if i is None:
            self.beginInsertRows(QModelIndex(), len(self.rows), len(self.rows))
            self.rows.append(dict(row))
            self.index_by_id[track_id] = len(self.rows) - 1
            self.endInsertRows()
            return
        self.rows[i] = dict(row)
        self.dataChanged.emit(self.index(i, 0), self.index(i, len(COLUMNS) - 1))

    def track_at(self, row: int) -> dict:
        return self.rows[row]

    # -- Qt
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation != Qt.Horizontal:
            return None
        c = COLUMNS[section]
        if role == Qt.DisplayRole:
            return c.header
        if role == Qt.ToolTipRole:
            return c.tooltip or c.header
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.NoItemFlags
        f = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        c = COLUMNS[index.column()]
        if c.editable and not self.rows[index.row()].get("locked"):
            f |= Qt.ItemIsEditable
        # "Escuchada" no es ItemIsUserCheckable: el clic lo gestiona la ventana
        # (para poder marcar varias filas seleccionadas de una vez)
        return f

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r = self.rows[index.row()]
        key = COLUMNS[index.column()].key
        if role == ID_ROLE:
            return r["id"]
        if role == Qt.DisplayRole:
            return self._display(r, key)
        if role == Qt.EditRole:
            if key == "bpm":
                return "" if r["bpm"] is None else f"{r['bpm']:.2f}"
            if key == "year":
                return "" if r["year"] is None else str(r["year"])
            return r.get(key) or ""
        if role == Qt.CheckStateRole and key == "listened":
            return Qt.Checked if r["listened"] else Qt.Unchecked
        playing = r["id"] == self.playing_id
        if role == PLAY_STATE_ROLE:
            return "pause" if (playing and self.playing_active) else "play"
        if role == LOCKED_ROLE:
            return bool(r.get("locked"))
        if role == Qt.BackgroundRole:
            if key == "listened" and r["listened"]:
                return QBrush(LISTENED_BG)
            if playing:
                return QBrush(PLAYING_BG)
            if r.get("locked"):
                return QBrush(LOCKED_BG)
            return None
        if role == SORT_ROLE:
            return self._sort_key(r, key)
        if role == Qt.ToolTipRole:
            return self._tooltip(r, key)
        if role == Qt.ForegroundRole:
            if r["status"] == "not_found":
                return QBrush(QColor("#999999"))
            if r["status"] == "error":
                return QBrush(QColor("#b00020"))
            if playing:
                return QBrush(QColor("#000000"))
            if key == "year_origin" and r.get("year_status") in ("review", "unidentified", "retry") and r.get("year_src") not in ("manual", "discogs_manual"):
                return QBrush(QColor("#b26a00"))
            if key == "vtype" and r.get("vtype") == "dudoso":
                return QBrush(QColor("#b26a00"))
            if key == "genre" and r.get("genre_src") in db.SUGGESTED_SOURCES:
                return QBrush(QColor("#777777"))
        if role == Qt.FontRole:
            f = QFont()
            changed = False
            if playing:
                f.setBold(True)
                changed = True
            if key in ("artist", "title", "year", "vtype", "bpm", "musical_key", "genre") \
                    and r.get(f"{key}_src") in ("manual", "discogs_manual"):
                f.setBold(True)
                changed = True
            if key == "genre" and r.get("genre_src") in db.SUGGESTED_SOURCES:
                f.setItalic(True)
                changed = True
            if changed:
                return f
        if role == Qt.TextAlignmentRole and key in ("play", "open", "year", "bpm", "musical_key", "duration",
                                                    "bitrate", "ext", "vocal_prob"):
            return int(Qt.AlignCenter)
        return None

    def _display(self, r, key):
        if key == "play":
            return ""          # icono vectorial (PlayDelegate)
        if key == "open":
            return "📁"
        if key in ("listened", "locked"):
            return ""
        if key == "year":
            return "" if r["year"] is None else str(r["year"])
        if key == "vtype":
            return TYPE_LABELS.get(r["vtype"], "")
        if key == "vocal_prob":
            return "" if r.get("vocal_prob") is None else f"{r['vocal_prob'] * 100:.0f} %"
        if key == "genre":
            return r.get("genre") or ""
        if key == "bpm":
            return "" if r["bpm"] is None else str(int(round(r["bpm"])))
        if key == "duration":
            return fmt_duration(r["duration"])
        if key == "ext":
            return (r["ext"] or "").upper()
        if key == "bitrate":
            return "" if not r["bitrate"] else f"{r['bitrate']}"
        if key == "year_origin":
            return year_origin(r)
        if key == "status":
            return STATUS_LABELS.get(r["status"], r["status"])
        return r.get(key) or ""

    def _sort_key(self, r, key):
        if key in ("year", "bpm", "duration", "bitrate", "listened", "vocal_prob", "locked"):
            v = r.get(key)
            return float(v) if v is not None else -1.0
        if key == "musical_key":
            k = r.get("musical_key") or ""
            return (int(k[:-1]) * 2 + (k[-1] == "B")) if k[:-1].isdigit() else 999
        if key == "vtype":
            return r.get("vtype") or "~"
        return self._display(r, key).lower()

    def _tooltip(self, r, key):
        if key == "year_origin" and r.get("ident_error"):
            return r["ident_error"]
        if key in ("artist", "title", "year", "vtype", "bpm", "musical_key", "genre"):
            src = db.SOURCE_LABELS.get(r.get(f"{key}_src"), "")
            extra = ""
            if key == "musical_key" and r.get("musical_key"):
                extra = camelot_name(r["musical_key"]) + "\n"
            if key == "bpm" and r.get("bpm"):
                extra = f"{r['bpm']:.2f} BPM\n"
            if key == "vtype" and r.get("vocal_prob") is not None:
                extra = f"Probabilidad de vocal: {r['vocal_prob'] * 100:.0f} %\n"
            if key == "genre" and r.get("genre_src") in db.SUGGESTED_SOURCES:
                extra = "Sugerido: confírmalo en el panel de detalle o elige otro\n"
            if key == "year" and r.get("year_warning"):
                extra = r["year_warning"] + "\n"
            return f"{extra}Origen: {src}" if src else (extra.strip() or None)
        if key == "status" and r.get("error"):
            return r["error"]
        if key == "locked":
            return ("🔒 Completo: fila bloqueada. Desmárcala para editar." if r.get("locked")
                    else "Marcar como completo (bloquea la fila)")
        if key == "play":
            return ("Pausa" if (r["id"] == self.playing_id and self.playing_active) else "Reproducir") + \
                f"\n{r.get('path')}"
        if key in ("folder", "open"):
            return r.get("path")
        if key == "comment" and r.get("comment"):
            return r["comment"]
        return None

    def setData(self, index, value, role=Qt.EditRole):
        if not index.isValid():
            return False
        r = self.rows[index.row()]
        key = COLUMNS[index.column()].key
        tid = r["id"]
        if role == Qt.CheckStateRole and key == "listened":
            checked = _check_value(value) == 2
            db.set_listened(self.conn, [tid], bool(checked))
            self.refresh_track(tid)
            if self.on_changed:
                self.on_changed(tid)
            return True
        if role != Qt.EditRole:
            return False
        if r.get("locked"):
            if self.on_error:
                self.on_error(LOCKED_MSG)
            return False
        text = (value or "").strip() if isinstance(value, str) else value
        try:
            if key in ("artist", "title"):
                db.set_field(self.conn, tid, key, text or None, "manual")
            elif key == "year":
                if text in ("", None):
                    db.set_field(self.conn, tid, "year", None, "manual")
                else:
                    y = int(text)
                    if not 1900 <= y <= 2100:
                        raise ValueError("El año debe estar entre 1900 y 2100")
                    db.set_field(self.conn, tid, "year", y, "manual")
            elif key == "bpm":
                if text in ("", None):
                    db.set_field(self.conn, tid, "bpm", None, "manual")
                else:
                    b = float(str(text).replace(",", "."))
                    if not 40 <= b <= 400:
                        raise ValueError("El BPM debe estar entre 40 y 400")
                    db.set_field(self.conn, tid, "bpm", round(b, 2), "manual")
            elif key == "musical_key":
                if text in ("", None):
                    db.set_field(self.conn, tid, "musical_key", None, "manual")
                else:
                    k = parse_key(text)
                    if not k:
                        raise ValueError("Tono no reconocido. Ejemplos: 8A, Am, La menor, F#m")
                    db.set_field(self.conn, tid, "musical_key", k, "manual")
            elif key == "comment":
                db.set_comment(self.conn, tid, text or "")
            elif key == "genre":
                db.set_field(self.conn, tid, "genre", text or None, "manual")
            else:
                return False
        except ValueError as e:
            if self.on_error:
                msg = str(e)
                if "invalid literal" in msg or "could not convert" in msg:
                    msg = "Valor no válido"
                self.on_error(msg)
            return False
        self.refresh_track(tid)
        if self.on_changed:
            self.on_changed(tid)
        return True


@dataclass
class Filters:
    text: str = ""
    year_min: int | None = None
    year_max: int | None = None
    vtype: str | None = None          # 'melodia' | 'vocal' | 'dudoso' | 'none'
    genre: str | None = None          # nombre | 'none'
    genre_suggested: bool = False     # solo los sugeridos sin confirmar
    listened: bool | None = None
    bpm_min: float | None = None
    bpm_max: float | None = None
    musical_key: str | None = None
    ext: str | None = None
    year_status: str | None = None    # 'unidentified' | 'review' | 'pending' | 'retry' | 'manual'
    comment_mode: str = "any"         # any | with | without | contains
    comment_text: str = ""
    show_missing: bool = True
    folder: str | None = None
    only_reference: bool = False
    locked: bool | None = None        # Completo: sí / no / todos


class TrackFilterProxy(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.filters = Filters()
        self.setSortRole(SORT_ROLE)
        self.setDynamicSortFilter(False)

    def set_filters(self, f: Filters):
        if hasattr(self, "beginFilterChange"):  # Qt >= 6.9
            self.beginFilterChange()
            self.filters = f
            self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
        else:
            self.filters = f
            self.invalidateFilter()

    def filterAcceptsRow(self, source_row, source_parent):
        r = self.sourceModel().rows[source_row]
        f = self.filters
        if f.text:
            hay = " ".join(str(r.get(k) or "") for k in ("artist", "title", "comment", "filename")).lower()
            if not all(word in hay for word in f.text.lower().split()):
                return False
        if f.year_min is not None and (r["year"] is None or r["year"] < f.year_min):
            return False
        if f.year_max is not None and (r["year"] is None or r["year"] > f.year_max):
            return False
        if f.vtype:
            if f.vtype == "none":
                if r["vtype"]:
                    return False
            elif r["vtype"] != f.vtype:
                return False
        if f.genre:
            if f.genre == "none":
                if r.get("genre"):
                    return False
            elif (r.get("genre") or "").lower() != f.genre.lower():
                return False
        if f.genre_suggested and r.get("genre_src") not in db.SUGGESTED_SOURCES:
            return False
        if f.listened is not None and bool(r["listened"]) != f.listened:
            return False
        if f.bpm_min is not None and (r["bpm"] is None or r["bpm"] < f.bpm_min - 0.5):
            return False
        if f.bpm_max is not None and (r["bpm"] is None or r["bpm"] > f.bpm_max + 0.5):
            return False
        if f.musical_key and r["musical_key"] != f.musical_key:
            return False
        if f.ext and (r["ext"] or "").lower() != f.ext.lower():
            return False
        if f.year_status:
            if f.year_status == "manual":
                if r["year_src"] not in ("manual", "discogs_manual"):
                    return False
            elif r["year_status"] != f.year_status or r["year_src"] in ("manual", "discogs_manual"):
                return False
        c = (r.get("comment") or "").strip()
        if f.comment_mode == "with" and not c:
            return False
        if f.comment_mode == "without" and c:
            return False
        if f.comment_mode == "contains" and f.comment_text.lower() not in c.lower():
            return False
        if not f.show_missing and r["status"] == "not_found":
            return False
        if f.folder:
            folder = r["folder"] or ""
            if not (folder == f.folder or folder.startswith(f.folder.rstrip("\\/") + os.sep)):
                return False
        if f.only_reference and not r["is_reference"]:
            return False
        if f.locked is not None and bool(r.get("locked")) != f.locked:
            return False
        return True
