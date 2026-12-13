"""La guía para amigos va dentro del zip y no se desfasa respecto a la interfaz."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUIDE_NAME = "Guia para amigos - LEEME.txt"
GUIDE = os.path.join(ROOT, "docs", GUIDE_NAME)


def _src(*parts):
    with open(os.path.join(ROOT, "src", "analizador_makina", *parts), encoding="utf-8") as fh:
        return fh.read()


def _guide_text():
    """Texto de la guía con los saltos de línea del ajuste convertidos en espacios."""
    with open(GUIDE, encoding="utf-8-sig") as fh:
        return " ".join(fh.read().split())


def test_guia_existe_y_la_abre_el_bloc_de_notas():
    raw = open(GUIDE, "rb").read()
    assert raw.startswith(b"\xef\xbb\xbf")            # UTF-8 con BOM: tildes bien en cualquier Bloc de notas
    assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")   # saltos de línea de Windows
    assert GUIDE_NAME.isascii()                        # nombre sin tildes: el zip no lo estropea


def test_el_paquete_incluye_la_guia():
    ps1 = open(os.path.join(ROOT, "scripts", "build_exe.ps1"), encoding="utf-8").read()
    assert f'Copy-Item "docs\\{GUIDE_NAME}" "$App\\"' in ps1


def test_la_guia_usa_los_textos_reales_de_la_app():
    from analizador_makina.gui import export_dialog, main_window

    g = _guide_text()
    assert export_dialog.TAGS_TEXT.split(" (")[0] in g          # casilla de exportar con el nombre actual
    assert main_window.ALL_FOLDERS in g
    menu = _src("gui", "main_window.py")
    for label in ("Exportar a CSV lo que se ve", "Exportar selección (copias con etiquetas)",
                  "Copiar informe de errores", "Abrir carpeta de datos", "Revisar años", "Conectar Discogs",
                  "Reintentar identificación de todos los sin identificar y pendientes", "Limpiar filtros",
                  "Analizar esta carpeta", "Analizar todo", "Ver solo esta carpeta"):
        assert label in menu, label
        assert label in g, label
    assert "Analizador Makina como etiquetas" not in g
    assert "Ordena tu música" in g

