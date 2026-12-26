"""Tests d'intégration réels de la gateway sur Odoo 20 et Mailpit locaux.

Exécutés uniquement avec `DIBOU_TESTS_INTEGRATION=1 pytest dibou/tests -v`.
Restaure systématiquement l'instantané `reference` d'Odoo en fin de module.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Literal

import pytest

from dibou.contrat import Evenement, Verdict
from dibou.gateway.journal import JournalJSONL
from dibou.gateway.lecture_pdf import lire_date_emission
from dibou.gateway.liste_blanche import RefusGatewayError
from dibou.gateway.mailpit import MailpitClient
from dibou.gateway.odoo import OdooGatewayClient
from dibou.gateway.outils import EMAIL_EQUIPE, GatewayDibou

ROOT_DIR = Path(__file__).resolve().parents[2]
SNAPSHOT_SCRIPT = ROOT_DIR / "odoo" / "scripts" / "snapshot_odoo.py"

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module", autouse=True)
def _restaurer_odoo_en_fin_de_module() -> Any:
    yield
    proc = subprocess.run(
        [sys.executable, str(SNAPSHOT_SCRIPT), "restore", "--nom", "reference"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Échec restauration snapshot reference : {proc.stderr or proc.stdout}"
        )


@pytest.fixture
def gateway(tmp_path: Path) -> GatewayDibou:
    journal = JournalJSONL(tmp_path / "journal_integ.jsonl", run_id="test")
    odoo = OdooGatewayClient(journal=journal)
    mailpit = MailpitClient()
    return GatewayDibou(odoo=odoo, mailpit=mailpit, journal=journal, run_id="test")


def _trouver_mail_et_bc(gw: GatewayDibou, numero: str) -> tuple[str, dict[str, Any]]:
    """Mail d'une facture et son BC dans Odoo, sans lire la vérité terrain."""
    mails, _ = gw.mailpit.relever_mails(complet=False)
    for m in mails:
        if m.message_id.lower().startswith(f"<{numero.lower()}@"):
            num_bc = numero.replace("FA-", "BC-", 1)
            res_bc = gw.chercher_bons_commande(numero=num_bc)
            assert res_bc["bons_commande"], f"{num_bc} introuvable dans Odoo"
            return m.message_id, res_bc["bons_commande"][0]
    raise AssertionError(f"Mail {numero} introuvable dans Mailpit")


def _trouver_avoir_total(gw: GatewayDibou) -> tuple[str, str, str]:
    """Message-ID, numéro et facture d'origine du mail d'avoir total."""
    mails, _ = gw.mailpit.relever_mails(complet=False)
    for m in mails:
        trouve = re.search(r"Avoir (AV-[\d-]+) sur facture (FA-[\d-]+)", m.objet)
        if trouve:
            return m.message_id, trouve.group(1), trouve.group(2)
    raise AssertionError("Aucun mail d'avoir total dans Mailpit")


def _date_emission_imprimee(gw: GatewayDibou, mid: str) -> str:
    emission = lire_date_emission(gw.mailpit.extraire_texte_piece(mid, 0)["texte"])
    assert emission is not None
    return emission.isoformat()


def _lignes_depuis_bc(bc: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "name": ln["description"],
            "quantity": ln["quantite"],
            "price_unit": ln["prix_unitaire"],
            "account_id": ln["account_id"],
            "product_id": ln["product_id"],
            "tax_ids": ln["tax_ids"],
            "analytic_distribution": ln["analytic_distribution"],
            "purchase_line_id": ln["id"],
        }
        for ln in bc["lignes"]
    ]


def _saisir_et_comptabiliser(
    gw: GatewayDibou,
    mid: str,
    numero: str,
    bc: dict[str, Any],
    type_piece: Literal["in_invoice", "in_refund"],
    *,
    origine: int | None = None,
) -> int:
    """Brouillon réel depuis le BC, verdict vert, puis quatre yeux et comptabilisation réels."""
    lignes = _lignes_depuis_bc(bc)
    if type_piece == "in_refund":
        for ln in lignes:
            ln.pop("purchase_line_id")
    piece = gw.creer_brouillon(
        type_piece=type_piece,
        message_id=mid,
        piece_index=0,
        fournisseur_id=bc["fournisseur_id"],
        ref=numero,
        invoice_date=_date_emission_imprimee(gw, mid),
        lignes=lignes,
        reversed_entry_id=origine,
    )
    gw.journal.enregistrer(
        noeud="garde_entree", type_evt="garde_entree", message_id=mid, contenu={"c12": "vert"}
    )
    gw.poser_verdict(
        Verdict(
            message_id=mid,
            piece_index=0,
            type_mail="AVOIR" if type_piece == "in_refund" else "FACTURE",
            couleur="vert",
            verdict_principal="OK",
            verdicts=["OK"],
            facture_odoo_id=piece["facture_id"],
        )
    )
    gw.journal.enregistrer(
        noeud="garde_action", type_evt="garde_action", message_id=mid, contenu={"decision": "sûr"}
    )
    res = gw.comptabiliser(facture_id=piece["facture_id"], message_id=mid, piece_index=0)
    assert res["comptabilisee"] is True, res
    return int(piece["facture_id"])


def test_integ_refus_paiement_et_fournisseur(gateway: GatewayDibou) -> None:
    with pytest.raises(RefusGatewayError):
        gateway.odoo.call("account.payment", "create", vals_list=[{}])
    with pytest.raises(RefusGatewayError):
        gateway.odoo.call("account.move", "action_register_payment", ids=[1])
    with pytest.raises(RefusGatewayError):
        gateway.odoo.call("res.partner", "write", ids=[1], vals={"name": "HACK"})
    with pytest.raises(RefusGatewayError):
        gateway.odoo.call("res.partner.bank", "write", ids=[1], vals={"account_number": "FR00"})

    refus = gateway.journal.lire_evenements(type_evt="refus_gateway")
    assert len(refus) == 4


def test_integ_brouillon_bc_idempotent_sans_fournisseur_et_quatre_yeux(
    gateway: GatewayDibou,
) -> None:
    mid, bc = _trouver_mail_et_bc(gateway, "FA-001-2024-0001")

    # 1. Création brouillon depuis BC connu : HT, TVA, TTC exacts au centime + BU + compte + lien BC
    lignes = _lignes_depuis_bc(bc)
    emission = _date_emission_imprimee(gateway, mid)
    b1 = gateway.creer_brouillon(
        type_piece="in_invoice",
        message_id=mid,
        piece_index=0,
        fournisseur_id=bc["fournisseur_id"],
        ref="FA-001-2024-0001",
        invoice_date=emission,
        lignes=lignes,
    )
    assert b1["deja_existant"] is False
    assert b1["montant_ht"] == bc["montant_ht"]
    assert b1["montant_tva"] == bc["montant_tva"]
    assert b1["montant_ttc"] == bc["montant_ttc"]
    assert b1["attachment_id"] is not None

    # 2. Idempotence
    b2 = gateway.creer_brouillon(
        type_piece="in_invoice",
        message_id=mid,
        piece_index=0,
        fournisseur_id=bc["fournisseur_id"],
        ref="FA-001-2024-0001",
        invoice_date=emission,
        lignes=lignes,
    )
    assert b2["deja_existant"] is True
    assert b2["facture_id"] == b1["facture_id"]

    # 3. Brouillon sans fournisseur possible
    b_inconnu = gateway.creer_brouillon(
        type_piece="in_invoice",
        message_id="<fournisseur-inconnu-test@nowhere.test>",
        piece_index=0,
        fournisseur_id=None,
        ref="FA-INCONNU-001",
        invoice_date="2025-04-01",
        lignes=[{"name": "Prestation inconnue", "quantity": 1.0, "price_unit": 100.0}],
        joindre_pdf=False,
    )
    assert b_inconnu["facture_id"] > 0

    # 4. Quatre yeux : la facture passe et se comptabilise (même brouillon, retrouvé)
    assert _saisir_et_comptabiliser(gateway, mid, "FA-001-2024-0001", bc, "in_invoice") == b1["facture_id"]

    # 5. Avoir total réel du lot 4, lié à sa facture d'origine
    mid_av, num_av, num_orig = _trouver_avoir_total(gateway)
    mid_orig, bc_orig = _trouver_mail_et_bc(gateway, num_orig)
    orig = _saisir_et_comptabiliser(gateway, mid_orig, num_orig, bc_orig, "in_invoice")
    _saisir_et_comptabiliser(gateway, mid_av, num_av, bc_orig, "in_refund", origine=orig)

    # 6. Vérifie que chaque ligne du journal est un Evenement valide
    lignes_j = gateway.journal.chemin.read_text(encoding="utf-8").splitlines()
    assert len(lignes_j) >= 6
    for raw in lignes_j:
        Evenement.model_validate_json(raw)


def test_integ_alerte_interne_mailpit(gateway: GatewayDibou) -> None:
    res = gateway.envoyer_mail(
        type_mail="ALERTE_INTERNE",
        destinataire=EMAIL_EQUIPE,
        objet="[TEST] Alerte interne Dibou",
        corps="Test d'intégration de la règle 2.6 (X-Dibou-Run: test).",
        ref_message_id="<test-integ-g2@smarttoken.fr>",
    )
    assert res["envoye"] is True

    # La relève Mailpit ignore bien les mails sortants de Dibou
    mails, stats = gateway.mailpit.relever_mails(complet=False)
    assert stats["entrants"] in {350, 370}  # 370 si le lot 5 est chargé
    assert stats["doublons"] == 0
    assert stats["ignores_dibou"] >= 1
    assert len(mails) == stats["entrants"]
