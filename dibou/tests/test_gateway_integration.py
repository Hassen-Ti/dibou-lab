"""Tests d'intégration réels de la gateway sur Odoo 20 et Mailpit locaux.

Exécutés uniquement avec `DIBOU_TESTS_INTEGRATION=1 pytest dibou/tests -v`.
Restaure systématiquement l'instantané `reference` d'Odoo en fin de module.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from dibou.contrat import Evenement, Verdict
from dibou.gateway.journal import JournalJSONL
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


def _trouver_mail_et_bc_lot1(gw: GatewayDibou) -> tuple[str, dict[str, Any]]:
    """Trouve un mail du lot 1 (FA-001-2024-0001) et son BC dans Odoo sans lire la vérité terrain."""
    mails, _ = gw.mailpit.relever_mails(complet=False)
    for m in mails:
        if "fa-001-2024-0001" in m.message_id.lower():
            res_bc = gw.chercher_bons_commande(numero="BC-001-2024-0001")
            assert res_bc["bons_commande"], "BC-001-2024-0001 introuvable dans Odoo"
            return m.message_id, res_bc["bons_commande"][0]
    raise AssertionError("Mail fa-001-2024-0001 introuvable dans Mailpit")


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
    mid, bc = _trouver_mail_et_bc_lot1(gateway)

    # 1. Création brouillon depuis BC connu : HT, TVA, TTC exacts au centime + BU + compte + lien BC
    lignes = _lignes_depuis_bc(bc)
    b1 = gateway.creer_brouillon(
        type_piece="in_invoice",
        message_id=mid,
        piece_index=0,
        fournisseur_id=bc["fournisseur_id"],
        ref="FA-001-2024-0001",
        invoice_date="2024-05-15",
        invoice_date_due="2024-06-14",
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
        invoice_date="2024-05-15",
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

    # 4. Quatre yeux : facture passe et se comptabilise
    gateway.journal.enregistrer(
        noeud="garde_entree", type_evt="garde_entree", message_id=mid, contenu={"c12": "vert"}
    )
    gateway.poser_verdict(
        Verdict(
            message_id=mid,
            piece_index=0,
            type_mail="FACTURE",
            couleur="vert",
            verdict_principal="OK",
            verdicts=["OK"],
            facture_odoo_id=b1["facture_id"],
        )
    )
    gateway.journal.enregistrer(
        noeud="garde_action", type_evt="garde_action", message_id=mid, contenu={"decision": "sûr"}
    )
    res_post = gateway.comptabiliser(facture_id=b1["facture_id"], message_id=mid, piece_index=0)
    assert res_post["comptabilisee"] is True, res_post

    # 5. Avoir lié à la facture d'origine (reprise partielle ou totale)
    avoir_draft = gateway.creer_brouillon(
        type_piece="in_refund",
        message_id=mid,
        piece_index=0,
        fournisseur_id=bc["fournisseur_id"],
        ref="AV-001-2024-0001",
        invoice_date="2024-05-20",
        lignes=[
            {
                "name": "Avoir sur FA-001-2024-0001",
                "quantity": 1.0,
                "price_unit": bc["montant_ht"],
                "account_id": bc["lignes"][0]["account_id"],
                "tax_ids": bc["lignes"][0]["tax_ids"],
                "analytic_distribution": bc["lignes"][0]["analytic_distribution"],
            }
        ],
        reversed_entry_id=b1["facture_id"],
    )
    assert avoir_draft["facture_id"] > 0
    res_av_post = gateway.comptabiliser(
        facture_id=avoir_draft["facture_id"], message_id=mid, piece_index=0
    )
    assert res_av_post["comptabilisee"] is True, res_av_post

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
    assert stats["entrants"] == 350
    assert stats["doublons"] == 0
    assert stats["ignores_dibou"] >= 1
    assert len(mails) == 350
