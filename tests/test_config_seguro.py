"""Los ajustes del usuario (p. ej. su lista de géneros) no se pierden si config.json falla."""
import json
import os

from analizador_makina import config


def _write(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def test_save_keeps_backup_and_damaged_file_recovers_from_it():
    cfg = config.Config()
    cfg.genres = ["Makina", "Base pito"]
    config.save(cfg)
    config.save(cfg)                                    # la segunda guarda deja copia de la primera
    path = config.config_path()
    assert json.load(open(path + ".bak", encoding="utf-8"))["genres"] == ["Makina", "Base pito"]
    _write(path, '{"genres": ["Mak')                    # a medio escribir / dañado
    got = config.load()
    assert got.genres == ["Makina", "Base pito"]
    damaged = [f for f in os.listdir(os.path.dirname(path)) if f.startswith("config.json.dañado")]
    assert damaged                                      # el dañado se conserva para mirarlo


def test_damaged_without_backup_is_kept_not_overwritten_silently(caplog):
    path = config.config_path()
    _write(path, "no es json")
    got = config.load()
    assert got.genres == config.Config().genres
    assert any(f.startswith("config.json.dañado") for f in os.listdir(os.path.dirname(path)))
    assert "config.json" in caplog.text


def test_save_retries_when_windows_blocks_the_file(monkeypatch):
    real, calls = os.replace, []

    def flaky(src, dst):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError("bloqueado por otro programa")
        real(src, dst)

    monkeypatch.setattr(config.os, "replace", flaky)
    monkeypatch.setattr(config, "_sleep", lambda s: None)
    cfg = config.Config()
    cfg.genres = ["Base rayada"]
    config.save(cfg)
    assert config.load().genres == ["Base rayada"]
