"""Kohdetiedosto ja admin-salasana (työjono #3). Ajo: .venv/bin/pytest -q"""
import importlib
import json
import sys
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))


@pytest.fixture
def app_env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "data").mkdir(parents=True)
    (home / "logs").mkdir()
    (home / "targets.json").write_text(json.dumps({"targets": ["As Oy Testi", "As Oy Testi", " Koy Toinen "]}))
    env = {
        "FEEDBACK_HOME": str(home), "PUBLIC_BASE_URL": "http://localhost", "SESSION_SECRET": "x" * 32,
        "SMTP_HOST": "localhost", "SMTP_USER": "u", "SMTP_PASSWORD": "p", "SMTP_FROM": "a@example.com",
        "ADMIN_PASSWORD": "alkuperainen-salasana",
    }
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("FEEDBACK_TARGETS_FILE", raising=False)
    for mod in ("config", "auth", "db"):
        sys.modules.pop(mod, None)
    config = importlib.import_module("config")
    config.get_settings.cache_clear()
    db = importlib.import_module("db")
    db.init_db()
    return home, config, db


def test_targets_from_file(app_env):
    _, config, _ = app_env
    assert config.TARGETS == ["As Oy Testi", "Koy Toinen"]


def test_targets_missing_file_is_empty(app_env, tmp_path):
    _, config, _ = app_env
    assert config.load_targets(tmp_path / "puuttuu.json") == []


def test_targets_plain_list_and_broken(app_env, tmp_path):
    _, config, _ = app_env
    lista = tmp_path / "l.json"; lista.write_text('["A", "B"]')
    rikki = tmp_path / "r.json"; rikki.write_text("{ei json")
    assert config.load_targets(lista) == ["A", "B"]
    assert config.load_targets(rikki) == []


def test_config_has_no_real_targets():
    src = (APP / "config.py").read_text(encoding="utf-8")
    assert "TARGETS = [" not in src
    assert "TARGETS = load_targets()" in src


def test_invitation_target_validated(app_env):
    _, _, db = app_env
    db.create_invitation("a@example.com", "tok1", target="As Oy Testi")
    with pytest.raises(ValueError):
        db.create_invitation("b@example.com", "tok2", target="Ei listalla")


def test_admin_password_hash_only(app_env, monkeypatch):
    _, config, db = app_env
    assert db.verify_admin_password("alkuperainen-salasana")
    db.set_admin_password("uusi-pitka-salasana")
    assert db.verify_admin_password("uusi-pitka-salasana")
    # Vanha .env-salasana ei enää kelpaa (aiemmin kelpasi selväkielivertailulla)
    assert not db.verify_admin_password("alkuperainen-salasana")
    # Eikä .env:n muuttaminen avaa pääsyä
    monkeypatch.setenv("ADMIN_PASSWORD", "env-vaihdettu")
    config.get_settings.cache_clear()
    assert not db.verify_admin_password("env-vaihdettu")
    assert not db.verify_admin_password("")


def test_no_admin_password_env_ok(app_env, monkeypatch, tmp_path):
    """Ilman ADMIN_PASSWORDia käynnistys onnistuu, mutta kirjautuminen ei."""
    home = tmp_path / "home2"; (home / "data").mkdir(parents=True); (home / "logs").mkdir()
    monkeypatch.setenv("FEEDBACK_HOME", str(home))
    monkeypatch.delenv("ADMIN_PASSWORD")
    for mod in ("config", "auth", "db"):
        sys.modules.pop(mod, None)
    config = importlib.import_module("config"); config.get_settings.cache_clear()
    db = importlib.import_module("db"); db.init_db()
    assert not db.verify_admin_password("mitä tahansa")
