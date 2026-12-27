"""Garde-fous de la base jetable : aucun ne demande Docker."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from dibou.gateway.odoo import load_env
from dibou.tests import base_jetable


@pytest.fixture
def docker_interdit(monkeypatch: pytest.MonkeyPatch) -> None:
    def _interdit(*_: Any, **__: Any) -> None:
        raise AssertionError("docker ne devait pas être appelé")

    monkeypatch.setattr(base_jetable.subprocess, "run", _interdit)
    monkeypatch.setattr(base_jetable, "DEFAULT_ENV_PATH", Path("absent.env"))
    monkeypatch.setenv("ODOO_URL", "http://127.0.0.1:8069")
    monkeypatch.setenv("MAILPIT_API_URL", "http://localhost:8025")


@pytest.mark.parametrize("nom", ["smart_token", "postgres", "", "smart_token_tests_", "smart_token_tests_1;x"])
def test_supprimer_base_refuse_une_vraie_base(docker_interdit: None, nom: str) -> None:
    with pytest.raises(ValueError, match="Suppression refusée"):
        base_jetable.supprimer_base(nom)


@pytest.mark.parametrize("variable", ["ODOO_URL", "MAILPIT_API_URL"])
def test_hote_distant_refuse_avant_tout_appel(
    docker_interdit: None, monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    monkeypatch.setenv(variable, "https://compta.exemple.fr")
    with pytest.raises(pytest.fail.Exception, match=f"{variable} vise compta.exemple.fr"):
        base_jetable.verifier_environnement()


def test_prerequis_manquants_disent_quoi_faire(
    docker_interdit: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    dump = tmp_path / "reference.dump"
    monkeypatch.setattr(base_jetable, "DUMP_REFERENCE", dump)
    with pytest.raises(pytest.fail.Exception, match="snapshot_odoo.py save --nom reference"):
        base_jetable.verifier_environnement()
    dump.touch()
    monkeypatch.setattr(base_jetable, "_docker", lambda *_, **__: "false")
    with pytest.raises(pytest.fail.Exception, match="docker compose up -d"):
        base_jetable.verifier_environnement()


def test_balayage_epargne_une_session_en_cours(monkeypatch: pytest.MonkeyPatch) -> None:
    supprimees: list[str] = []
    monkeypatch.setattr(base_jetable, "supprimer_base", supprimees.append)
    monkeypatch.setattr(base_jetable.time, "time", lambda: 10_000.0)
    bases = ["smart_token", "smart_token_tests_9000"]
    monkeypatch.setattr(base_jetable, "sql", lambda *_: "\n".join(bases))
    base_jetable.balayer_bases_abandonnees()
    assert supprimees == ["smart_token_tests_9000"]
    bases[1] = "smart_token_tests_9900"
    with pytest.raises(pytest.fail.Exception, match="une autre session"):
        base_jetable.balayer_bases_abandonnees()
    assert supprimees == ["smart_token_tests_9000"]


def test_cle_openai_reste_vide_apres_chargement_du_env(tmp_path: Path) -> None:
    fichier = tmp_path / "factice.env"
    fichier.write_text("OPENAI_API_KEY=cle-factice\n", encoding="utf-8")
    load_env(fichier)
    assert not os.environ.get("OPENAI_API_KEY")
