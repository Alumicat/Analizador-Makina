"""Punto de entrada: interfaz gráfica o autocomprobación (--selftest)."""
from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import subprocess
import sys
import tempfile
import traceback


def selftest() -> dict:
    """Comprueba sin ventana: modelo, ffmpeg, fpcalc, base de datos, Qt y un análisis real."""
    from . import __version__, analysis, chromaprint, db, platform_utils

    res: dict = {"version": __version__, "frozen": bool(getattr(sys, "frozen", False)), "checks": {}}
    checks = res["checks"]

    def check(name, fn):
        try:
            checks[name] = {"ok": True, "detail": fn()}
        except Exception as e:  # noqa: BLE001
            checks[name] = {"ok": False, "detail": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()}

    check("modelo_yamnet", analysis.silence_selftest)
    ff = platform_utils.bin_path("ffmpeg")
    check("ffmpeg", lambda: subprocess.run([ff, "-version"], capture_output=True, text=True, check=True,
                                           **platform_utils.subprocess_kwargs()).stdout.splitlines()[0])
    fp = platform_utils.bin_path("fpcalc")
    check("fpcalc", lambda: subprocess.run([fp, "-version"], capture_output=True, text=True, check=True,
                                           **platform_utils.subprocess_kwargs()).stdout.strip())

    tmp = tempfile.mkdtemp(prefix="analizador_selftest_")

    def _db():
        conn = db.connect(os.path.join(tmp, "prueba.sqlite"))
        n = conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0]
        conn.close()
        return f"SQLite OK ({n} temas)"

    check("base_de_datos", _db)

    def _migr():
        from . import migrations

        return migrations.sample_check(tmp)

    check("migracion", _migr)

    def _creds():
        from . import credentials

        name = "autocomprobacion_" + os.urandom(4).hex()
        credentials.set_secret(name, "prueba-ñ")
        try:
            if credentials.get_secret(name) != "prueba-ñ":
                raise RuntimeError("el valor leído no coincide")
        finally:
            credentials.delete_secret(name)
        if credentials.get_secret(name) is not None:
            raise RuntimeError("no se borró")
        return credentials.backend_name() + " OK"

    check("credenciales", _creds)

    def _tags():
        from . import tags

        out = {}
        for ext in ("mp3", "flac", "wav", "m4a", "ogg"):
            f = os.path.join(tmp, f"etiquetas.{ext}")
            extra = ["-c:a", "libvorbis"] if ext == "ogg" else []
            r = subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=440:d=3", "-ac", "2",
                                "-metadata", "artist=Prueba", "-metadata", "title=Tema", "-metadata", "date=1997",
                                *extra, f], capture_output=True, **platform_utils.subprocess_kwargs())
            if r.returncode != 0:
                out[ext] = "no se pudo crear el archivo de prueba"
                continue
            info = tags.read_file_info(f)
            out[ext] = {"año": info["year"], "duracion": round(info["duration"] or 0, 1), "bitrate": info["bitrate"]}
            if info["year"] != 1997 or not info["duration"]:
                raise RuntimeError(f"{ext}: {out[ext]}")
        return out

    check("etiquetas", _tags)

    def _analysis():
        wav = os.path.join(tmp, "prueba.wav")
        subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=20",
                        "-f", "lavfi", "-i", "anoisesrc=d=20:a=0.05", "-filter_complex", "amix=inputs=2", wav],
                       check=True, **platform_utils.subprocess_kwargs())
        r = analysis.analyze_file(0, wav, 20.0, [0.5], 10.0)
        if r.get("error"):
            raise RuntimeError(r["error"])
        if r.get("fp_error"):
            raise RuntimeError("fpcalc: " + r["fp_error"])
        _ = chromaprint.decompress(r["fingerprint"])
        return f"análisis OK en {r['seconds']:.1f} s"

    check("analisis_completo", _analysis)

    def _qt():
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtMultimedia import QMediaFormat
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])
        fmt = QMediaFormat()
        decs = [QMediaFormat.fileFormatName(f) for f in fmt.supportedFileFormats(QMediaFormat.Decode)]
        return {"qt": "OK", "formatos_reproductor": decs, "app": bool(app)}

    check("qt_y_reproductor", _qt)

    def _playback():
        """Informativo: carga y avanza cada formato en QMediaPlayer (sin sonido real)."""
        import time

        from PySide6.QtCore import QUrl
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])
        out = {}
        for ext in ("mp3", "flac", "wav", "m4a", "ogg"):
            f = os.path.join(tmp, f"rep.{ext}")
            extra = ["-c:a", "libvorbis"] if ext == "ogg" else []
            r = subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=440:d=4", "-ac", "2",
                                *extra, f], capture_output=True, **platform_utils.subprocess_kwargs())
            if r.returncode != 0 and ext == "ogg":
                subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=440:d=4", "-ac", "2",
                                "-c:a", "vorbis", "-strict", "-2", f], **platform_utils.subprocess_kwargs())
            p = QMediaPlayer()
            a = QAudioOutput()
            p.setAudioOutput(a)
            errs = []
            p.errorOccurred.connect(lambda e, m, errs=errs: errs.append(m))
            p.setSource(QUrl.fromLocalFile(f))
            p.play()
            t0 = time.time()
            while time.time() - t0 < 1.5:
                app.processEvents()
                time.sleep(0.01)
            out[ext] = {"duracion_ms": p.duration(), "posicion_ms": p.position(), "errores": errs}
            p.stop()
        return out

    if os.environ.get("ANALIZADOR_SELFTEST_QUIET"):
        checks["reproduccion_info"] = {"ok": True, "detail": "omitido (comprobación tras actualizar)",
                                       "informativo": True}
    else:
        try:
            checks["reproduccion_info"] = {"ok": True, "detail": _playback(), "informativo": True}
        except Exception as e:  # noqa: BLE001
            checks["reproduccion_info"] = {"ok": True, "detail": f"no se pudo medir: {e}", "informativo": True}
    res["ok"] = all(c["ok"] for c in checks.values())
    return res


def app_icon_path() -> str | None:
    """B12: icono propio si está en assets/icono.png (si no, el de por defecto)."""
    from . import platform_utils

    p = platform_utils.resource_path("assets", "icono.png")
    return p if os.path.exists(p) else None


def _set_icon(app) -> None:
    p = app_icon_path()
    if p:
        from PySide6.QtGui import QIcon

        app.setWindowIcon(QIcon(p))


def main(argv=None):
    multiprocessing.freeze_support()
    p = argparse.ArgumentParser(prog="AnalizadorMakina")
    p.add_argument("--selftest", action="store_true", help="autocomprobación sin ventana")
    p.add_argument("--selftest-out", default=None, help="archivo JSON con el resultado")
    p.add_argument("--aplicar-actualizacion", action="store_true", help=argparse.SUPPRESS)
    args, _ = p.parse_known_args(argv)

    from . import errorlog

    log = errorlog.setup()
    if args.aplicar_actualizacion:
        from . import updater

        sys.exit(updater.helper_main(sys.argv[1:] if argv is None else argv))
    if args.selftest:
        res = selftest()
        text = json.dumps(res, indent=2, ensure_ascii=False)
        if args.selftest_out:
            with open(args.selftest_out, "w", encoding="utf-8") as fh:
                fh.write(text)
        if sys.stdout is not None:
            try:
                print(text)
            except Exception:  # noqa: BLE001
                pass
        sys.exit(0 if res["ok"] else 1)

    from PySide6.QtWidgets import QApplication, QMessageBox

    from . import APP_NAME, config
    from .gui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("AnalizadorMakina")
    _set_icon(app)
    from .migrations import MigrationError

    try:
        cfg = config.load()
        win = MainWindow(cfg)
        win.show()
    except MigrationError as e:
        log.error("%s", e)
        QMessageBox.critical(None, APP_NAME, str(e))
        sys.exit(1)
    except Exception:  # noqa: BLE001
        log.exception("Error al arrancar")
        QMessageBox.critical(None, APP_NAME, "La aplicación no pudo arrancar. Usa 'Copiar informe de errores' "
                             "o envía el archivo analizador.log de la carpeta de datos.\n\n" + traceback.format_exc())
        sys.exit(1)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
