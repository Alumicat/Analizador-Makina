import os
import subprocess
import sys

import analizador_makina

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_changelog_has_notes_for_current_version():
    out = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "release_notes.py"),
                          analizador_makina.__version__], capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    assert "Cómo actualizar" in out.stdout and len(out.stdout) > 200


def test_license_is_gpl3():
    with open(os.path.join(ROOT, "LICENSE"), encoding="utf-8") as fh:
        text = fh.read()
    assert "GNU GENERAL PUBLIC LICENSE" in text and "Version 3, 29 June 2007" in text
