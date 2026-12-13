# -*- mode: python ; coding: utf-8 -*-
# PyInstaller en modo carpeta (sin instalador). Se ejecuta desde la raíz del repositorio:
#   pyinstaller --noconfirm scripts/AnalizadorMakina.spec
import os

ROOT = os.path.abspath(os.getcwd())
SRC = os.path.join(ROOT, "src")
# B12: icono del .exe (lo genera build_exe.ps1 si existe src/analizador_makina/assets/icono.png)
ICON = os.path.join(ROOT, "build", "icono.ico")

block_cipher = None
excludes = [
    "tkinter", "matplotlib", "IPython", "pytest",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.QtQuick", "PySide6.QtQml",
    "PySide6.QtQuick3D", "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtPdf",
    "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtPositioning", "PySide6.QtLocation",
    "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtWebSockets", "PySide6.QtDesigner",
]

a = Analysis(
    [os.path.join(ROOT, "scripts", "launcher.py")],
    pathex=[SRC],
    binaries=[],
    datas=[(os.path.join(SRC, "analizador_makina", "models"), os.path.join("analizador_makina", "models")),
           (os.path.join(SRC, "analizador_makina", "assets"), os.path.join("analizador_makina", "assets"))],
    hiddenimports=["analizador_makina._build_info", "PySide6.QtMultimedia",
                   # solo los usa Exportar selección (importación diferida)
                   "mutagen", "mutagen.id3", "mutagen.flac", "mutagen.oggvorbis", "mutagen.oggopus",
                   "mutagen.mp4"],
    hookspath=[],
    runtime_hooks=[],
    excludes=excludes,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="AnalizadorMakina",
    debug=False,
    strip=False,
    upx=False,
    console=False,
    icon=ICON if os.path.exists(ICON) else None,
)
coll = COLLECT(exe, a.binaries, a.zipfiles, a.datas, strip=False, upx=False, name="AnalizadorMakina")
