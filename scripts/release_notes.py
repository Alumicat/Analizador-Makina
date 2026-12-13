"""Imprime las notas de una versión sacadas de CHANGELOG.md (sección '## [X.Y.Z]')."""
import os
import re
import sys


def notes(version: str, text: str) -> str:
    m = re.search(rf"^## \[?{re.escape(version)}\]?[^\n]*\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    if not m or not m.group(1).strip():
        raise SystemExit(f"CHANGELOG.md no tiene notas para la versión {version}")
    body = m.group(1).strip()
    return (body + "\n\n---\nCómo actualizar: si ya tienes la 0.2.0 o posterior, la propia aplicación te "
            "avisará (o usa Ayuda → Buscar actualizaciones). Si no, descarga el .zip, descomprímelo y "
            "ejecuta AnalizadorMakina.exe. Tus datos se conservan.\n")


if __name__ == "__main__":
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "CHANGELOG.md"), encoding="utf-8") as fh:
        sys.stdout.buffer.write(notes(sys.argv[1], fh.read()).encode("utf-8"))
