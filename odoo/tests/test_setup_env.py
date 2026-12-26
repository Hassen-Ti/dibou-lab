"""Mot de passe maître : une seule source, `odoo/.env`. Sans Docker ni réseau."""

from __future__ import annotations

import configparser
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import setup_env

ENV = {"ODOO_MASTER_PASSWORD": "maitre-1", "POSTGRES_USER": "odoo", "POSTGRES_PASSWORD": "pg=%1"}


def test_exemples_du_depot_donnent_une_conf_alignee_sur_env() -> None:
    env = setup_env.load_dotenv(setup_env.ENV_EXAMPLE_PATH)
    conf = setup_env.rendre_conf(setup_env.CONF_EXAMPLE_PATH.read_text(encoding="utf-8"), env)
    lu = configparser.RawConfigParser()
    lu.read_string(conf)
    assert lu["options"]["admin_passwd"] == env["ODOO_MASTER_PASSWORD"]
    assert lu["options"]["db_password"] == env["POSTGRES_PASSWORD"]
    assert lu["options"]["db_host"] == "db"
    assert setup_env.ecarts_conf(conf, env) == []


def test_ecart_detecte_sans_afficher_de_mot_de_passe() -> None:
    conf = "[options]\nadmin_passwd = autre\ndb_user = odoo\ndb_password = pg=%1\n"
    assert setup_env.ecarts_conf(conf, ENV) == ["admin_passwd"]
    assert setup_env.ecarts_conf(conf.replace("autre", "$pbkdf2-sha512$x"), ENV) == []


def test_variable_absente_refusee() -> None:
    with pytest.raises(ValueError, match="ODOO_MASTER_PASSWORD"):
        setup_env.rendre_conf("admin_passwd = CHANGE_ME", {})


@pytest.mark.parametrize("maitre,cree", [("maitre-1", True), ("autre", False)])
def test_base_creee_seulement_si_les_mots_de_passe_concordent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    maitre: str,
    cree: bool,
) -> None:
    env, conf = tmp_path / ".env", tmp_path / "odoo.conf"
    env.write_text("\n".join(f"{k}={v}" for k, v in ENV.items()) + "\nODOO_PASSWORD=admin-1\n")
    conf.write_text(f"[options]\nadmin_passwd = {maitre}\ndb_user = odoo\ndb_password = pg=%1\n")
    monkeypatch.setattr(setup_env, "ENV_PATH", env)
    monkeypatch.setattr(setup_env, "CONF_PATH", conf)
    monkeypatch.setattr(setup_env, "run", lambda *a, **k: None)
    monkeypatch.setattr(setup_env, "wait_http", lambda *a, **k: None)
    monkeypatch.setattr(setup_env, "db_exists", lambda *a: False)
    monkeypatch.delenv("ODOO_PASSWORD", raising=False)
    recus: list[str] = []
    monkeypatch.setattr(setup_env, "bootstrap_odoo_database", lambda *a: recus.append(a[-1]))
    assert setup_env.main() == (0 if cree else 1)
    assert recus == (["maitre-1"] if cree else [])
    sortie = "".join(capsys.readouterr())
    assert "maitre-1" not in sortie and "autre" not in sortie
