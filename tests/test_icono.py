"""B12: el icono propio va en la app, en el .exe y en la ventana."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ICON = os.path.join(ROOT, "src", "analizador_makina", "assets", "icon.png")


def test_icono_propio_incluido_y_usable(qapp, tmp_path):
    import importlib.util

    from PySide6.QtGui import QImage

    from analizador_makina import app

    img = QImage(ICON)
    assert not img.isNull() and img.width() == img.height() >= 256
    assert img.hasAlphaChannel() and img.pixelColor(0, 0).alpha() == 0     # esquinas transparentes
    assert app.app_icon_path() == ICON or os.path.samefile(app.app_icon_path(), ICON)
    spec = importlib.util.spec_from_file_location("make_icon", os.path.join(ROOT, "scripts", "make_icon.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.png_to_ico(ICON, str(tmp_path / "icon.ico"))[-1] == 256
    ps1 = open(os.path.join(ROOT, "scripts", "build_exe.ps1"), encoding="utf-8").read()
    assert "assets\\icon.png" in ps1 and "build\\icon.ico" in ps1
    spec_txt = open(os.path.join(ROOT, "scripts", "AnalizadorMakina.spec"), encoding="utf-8").read()
    assert '"icon.ico"' in spec_txt
