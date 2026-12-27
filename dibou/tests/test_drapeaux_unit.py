"""Mode green/blue et arrêt d'urgence : valeur absente ou invalide = comportement sûr."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from dibou import drapeaux
from dibou import run as run_cli
from dibou.agent.graphe import construire_graphe
from dibou.agent.prompts import construire_prompt_systeme
from dibou.contrat import MailEntrant, PieceJointe
from dibou.drapeaux import ArretUrgenceError
from dibou.gateway.journal import JournalJSONL
from dibou.gateway.liste_blanche import RefusGatewayError
from dibou.gateway.odoo import OdooGatewayClient
from dibou.tests.aides import texte_facture
from dibou.tests.test_agent_unit import ScriptedLLM, _env_test


@pytest.mark.parametrize(
    "valeur,attendu",
    [(None, "green"), ("", "green"), ("Bleu", "green"), ("1", "green"), ("green", "green"), ("blue", "blue")],
)
def test_mode_green_par_defaut(
    monkeypatch: pytest.MonkeyPatch, valeur: str | None, attendu: str
) -> None:
    if valeur is None:
        monkeypatch.delenv("DIBOU_MODE", raising=False)
    else:
        monkeypatch.setenv("DIBOU_MODE", valeur)
    assert drapeaux.mode_dibou() == attendu
    assert f"Mode d'exécution : {attendu} (" in construire_prompt_systeme()


@pytest.mark.parametrize("valeur,arret", [("0", False), ("", False), ("1", True), ("oui", True)])
def test_arret_urgence_depuis_environnement_ou_fichier(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, valeur: str, arret: bool
) -> None:
    fichier = tmp_path / ".env"
    monkeypatch.setattr(drapeaux, "CHEMIN_ENV", fichier)
    fichier.write_text(f"DIBOU_KILL_SWITCH={valeur}\n", encoding="utf-8")
    assert drapeaux.arret_urgence() is arret
    assert drapeaux.mode_dibou() == ("green" if arret else "blue")
    fichier.unlink()
    monkeypatch.setenv("DIBOU_KILL_SWITCH", valeur)
    assert drapeaux.arret_urgence() is arret


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[OdooGatewayClient, list[str]]:
    """Vrai client Odoo, dont seul l'appel HTTP est remplacé."""
    odoo = OdooGatewayClient(
        api_key="test", journal=JournalJSONL(tmp_path / "journal.jsonl", run_id="test")
    )
    appels: list[str] = []

    def _faux_post(model: str, method: str, payload: dict[str, Any]) -> Any:
        appels.append(f"{model}.{method}")
        return []

    monkeypatch.setattr(odoo, "_raw_post", _faux_post)
    return odoo, appels


def test_arret_urgence_leve_en_plein_run_bloque_toute_ecriture(
    client: tuple[OdooGatewayClient, list[str]], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    odoo, appels = client
    odoo.message_post(1, "avant")
    fichier = tmp_path / ".env"
    fichier.write_text("DIBOU_KILL_SWITCH=1\n", encoding="utf-8")
    monkeypatch.setattr(drapeaux, "CHEMIN_ENV", fichier)
    appels.clear()
    for ecriture in (
        lambda: odoo.create("account.move", {}),
        lambda: odoo.write("account.move", [1], {}),
        lambda: odoo.create("ir.attachment", {}),
        lambda: odoo.button_cancel(1),
        lambda: odoo.message_post(1, "x"),
        lambda: odoo.action_post(1),
    ):
        with pytest.raises(ArretUrgenceError):
            ecriture()
    assert appels == []
    odoo.search_read("account.move", domain=[])  # la lecture reste possible
    assert appels == ["account.move.search_read"]


def test_arret_urgence_traverse_la_note_de_refus_des_quatre_yeux(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mid, _, gw, odoo, memoire, _ = _mail_vert(tmp_path)

    def _arret(*_: Any, **__: Any) -> int:
        raise ArretUrgenceError("test")

    monkeypatch.setenv("DIBOU_MODE", "blue")
    monkeypatch.setattr(odoo, "message_post", _arret)
    try:
        with pytest.raises(ArretUrgenceError):
            gw.comptabiliser(facture_id=999999, message_id=mid)
    finally:
        memoire.close()


def test_client_refuse_action_post_en_green(
    client: tuple[OdooGatewayClient, list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    odoo, appels = client
    monkeypatch.setenv("DIBOU_MODE", "green")
    with pytest.raises(RefusGatewayError, match="green"):
        odoo.action_post(1)
    assert appels == []
    monkeypatch.setenv("DIBOU_MODE", "blue")
    odoo.action_post(1)
    assert appels == ["account.move.action_post"]


def _mail_vert(tmp_path: Path) -> tuple[str, Any, Any, Any, Any, ScriptedLLM]:
    mid = "<fa-verte@nordissolutions.fr>"
    mail = MailEntrant(
        message_id=mid,
        mail_from="compta@nordissolutions.fr",
        objet="Facture FA-001",
        corps="Ci-joint.",
        date_reception="2025-04-10T10:00:00Z",
        pieces=[PieceJointe(index=0, nom="FA-001.pdf")],
    )
    dossier, gw, odoo, _, memoire = _env_test(
        tmp_path, {mid: (mail, [("FA-001.pdf", texte_facture("FA-001"), b"%PDF")])}
    )
    ligne = {"name": "Prestation IT", "quantity": 1.0, "price_unit": 100.0, "tax_ids": [1], "purchase_line_id": 101}
    brouillon = {
        "type_piece": "in_invoice",
        "message_id": mid,
        "piece_index": 0,
        "fournisseur_id": 1,
        "ref": "FA-001",
        "invoice_date": "2025-04-10",
        "lignes": [ligne],
    }
    verdict = {
        "message_id": mid,
        "piece_index": 0,
        "type_mail": "FACTURE",
        "couleur": "vert",
        "verdict_principal": "OK",
        "verdicts": ["OK"],
        "facture_odoo_id": odoo.next_id,
    }
    llm = ScriptedLLM(
        [
            AIMessage(content="Brouillon.", tool_calls=[{"id": "a", "name": "creer_brouillon", "args": brouillon}]),
            AIMessage(content="Verdict.", tool_calls=[{"id": "b", "name": "poser_verdict", "args": {"verdict": verdict}}]),
            AIMessage(content="Fini."),
        ]
    )
    return mid, dossier, gw, odoo, memoire, llm


@pytest.mark.parametrize("mode,etat", [("green", "draft"), ("blue", "posted")])
def test_graphe_ne_comptabilise_qu_en_blue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, etat: str
) -> None:
    monkeypatch.setenv("DIBOU_MODE", mode)
    mid, dossier, gw, odoo, memoire, llm = _mail_vert(tmp_path)
    move_id = odoo.next_id
    try:
        res = construire_graphe(gateway=gw, llm=llm, dossier_run=dossier, prompt_systeme="Test").invoke(
            {"message_id": mid}
        )
    finally:
        memoire.close()
    assert odoo.moves[move_id]["state"] == etat
    assert res["verdicts"][0]["couleur"] == "vert"
    assert res["verdicts"][0]["comptabilisee"] is (mode == "blue")
    # Attendre l'équipe n'est pas une anomalie : aucune alerte.
    assert not dossier.alertes_jsonl.exists() or not dossier.alertes_jsonl.read_text(encoding="utf-8")


def test_arret_urgence_traverse_le_graphe_sans_conclure_le_mail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mid, dossier, gw, odoo, memoire, llm = _mail_vert(tmp_path)

    def _refuser(*_: Any, **__: Any) -> int:
        raise ArretUrgenceError("test")

    monkeypatch.setattr(odoo, "create", _refuser)
    try:
        with pytest.raises(ArretUrgenceError):
            construire_graphe(gateway=gw, llm=llm, dossier_run=dossier, prompt_systeme="Test").invoke(
                {"message_id": mid}
            )
    finally:
        memoire.close()
    assert mid not in dossier.mails_conclus()  # repris par `--mode continuer`


def test_aucun_run_lance_si_arret_urgence(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(run_cli, "load_env", lambda **_: {})
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setenv("DIBOU_KILL_SWITCH", "1")
    monkeypatch.setattr(sys, "argv", ["dibou.run", "--reset-odoo"])
    monkeypatch.setattr(run_cli.subprocess, "run", lambda *a, **k: pytest.fail("Odoo touché"))
    assert run_cli.main() == 1
    assert "KILL_SWITCH" in capsys.readouterr().err
