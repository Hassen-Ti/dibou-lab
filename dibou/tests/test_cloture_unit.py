"""Tests unitaires de la clôture et de la proposition de règlement (Goal 4)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from dibou.cloture.__main__ import _LLMSimuleCloture, executer_cloture
from dibou.cloture.etats import generer_etats_cloture
from dibou.cloture.note import rediger_note_cloture, verifier_chiffres_note
from dibou.cloture.paiement import ENTETE_PROPOSITION, generer_proposition_reglement
from dibou.gateway.journal import JournalJSONL
from dibou.gateway.liste_blanche import RefusGatewayError, verifier_appel_odoo

TRANCHES = ("non_echu", "j1_30", "j31_60", "plus_60")


class FakeOdooCloture:
    """Stub Odoo lecture seule espionnant tous les appels faits par `dibou/cloture/`."""

    def __init__(self) -> None:
        self.appels: list[tuple[str, str]] = []
        self.moves: list[dict[str, Any]] = [
            # 1. Facture verte comptabilisée avec escompte, échéance <= J+30 -> INCLUSE
            {
                "id": 1,
                "name": "BILL/1",
                "move_type": "in_invoice",
                "state": "posted",
                "partner_id": [1, "Nordis Solutions"],
                "ref": "FA-OK-ESC",
                "invoice_date": "2025-04-20",
                "invoice_date_due": "2025-05-20",
                "amount_total": 200.0,
                "amount_residual": 150.0,
                "payment_state": "not_paid",
                "reversed_entry_id": False,
            },
            # 2. Facture marquée acquittée -> EXCLUE
            {
                "id": 2,
                "name": "BILL/2",
                "move_type": "in_invoice",
                "state": "posted",
                "partner_id": [1, "Nordis Solutions"],
                "ref": "FA-ACQUIT",
                "invoice_date": "2025-04-10",
                "invoice_date_due": "2025-04-15",
                "amount_total": 100.0,
                "amount_residual": 100.0,
                "payment_state": "not_paid",
                "reversed_entry_id": False,
            },
            # 3. Facture orange (brouillon) -> EXCLUE
            {
                "id": 3,
                "name": "BILL/3",
                "move_type": "in_invoice",
                "state": "draft",
                "partner_id": [1, "Nordis Solutions"],
                "ref": "FA-ORANGE",
                "invoice_date": "2025-04-12",
                "invoice_date_due": "2025-05-12",
                "amount_total": 150.0,
                "amount_residual": 150.0,
                "payment_state": "not_paid",
                "reversed_entry_id": False,
            },
            # 4. Facture à échéance trop lointaine (> 2025-05-30) -> EXCLUE
            {
                "id": 4,
                "name": "BILL/4",
                "move_type": "in_invoice",
                "state": "posted",
                "partner_id": [2, "GreenPack"],
                "ref": "FA-LOIN",
                "invoice_date": "2025-04-25",
                "invoice_date_due": "2025-06-25",
                "amount_total": 300.0,
                "amount_residual": 300.0,
                "payment_state": "not_paid",
                "reversed_entry_id": False,
            },
            # 5. Facture échue 1-30j -> INCLUSE + tranche 1-30j
            {
                "id": 5,
                "name": "BILL/5",
                "move_type": "in_invoice",
                "state": "posted",
                "partner_id": [2, "GreenPack"],
                "ref": "FA-RETARD-15",
                "invoice_date": "2025-03-16",
                "invoice_date_due": "2025-04-15",
                "amount_total": 120.0,
                "amount_residual": 120.0,
                "payment_state": "not_paid",
                "reversed_entry_id": False,
            },
            # 6. Facture échue 31-60j
            {
                "id": 6,
                "name": "BILL/6",
                "move_type": "in_invoice",
                "state": "posted",
                "partner_id": [2, "GreenPack"],
                "ref": "FA-RETARD-45",
                "invoice_date": "2025-02-14",
                "invoice_date_due": "2025-03-16",
                "amount_total": 80.0,
                "amount_residual": 80.0,
                "payment_state": "not_paid",
                "reversed_entry_id": False,
            },
            # 7. Facture échue > 60j
            {
                "id": 7,
                "name": "BILL/7",
                "move_type": "in_invoice",
                "state": "posted",
                "partner_id": [2, "GreenPack"],
                "ref": "FA-RETARD-75",
                "invoice_date": "2025-01-15",
                "invoice_date_due": "2025-02-14",
                "amount_total": 90.0,
                "amount_residual": 90.0,
                "payment_state": "not_paid",
                "reversed_entry_id": False,
            },
            # 8. Avoir comptabilisé imputé -> déduit du fournisseur
            {
                "id": 8,
                "name": "RBILL/8",
                "move_type": "in_refund",
                "state": "posted",
                "partner_id": [1, "Nordis Solutions"],
                "ref": "AV-IMPUTE",
                "invoice_date": "2025-04-22",
                "invoice_date_due": "2025-04-22",
                "amount_total": 50.0,
                "amount_residual": 0.0,
                "payment_state": "not_paid",
                "reversed_entry_id": [1, "BILL/1"],
            },
        ]
        self.banks = [
            {"partner_id": [1, "Nordis Solutions"], "account_number": "FR7630006000011234567890189"},
            {"partner_id": [2, "GreenPack"], "account_number": "FR7611112222333344445555666"},
        ]
        self.pos = [
            {
                "id": 10,
                "name": "BC-FACTURE",
                "state": "purchase",
                "partner_id": [1, "Nordis Solutions"],
                "date_order": "2025-04-01",
                "amount_untaxed": 100.0,
                "order_line": [101],
            },
            {
                "id": 11,
                "name": "BC-FNP-IT",
                "state": "purchase",
                "partner_id": [1, "Nordis Solutions"],
                "date_order": "2025-04-15",
                "amount_untaxed": 250.0,
                "order_line": [111],
            },
            {
                "id": 12,
                "name": "BC-FNP-LOG",
                "state": "purchase",
                "partner_id": [2, "GreenPack"],
                "date_order": "2025-04-20",
                "amount_untaxed": 175.0,
                "order_line": [121],
            },
        ]
        self.po_lines = {
            101: {"id": 101, "order_id": [10, "BC-FACTURE"], "price_subtotal": 100.0, "analytic_distribution": {"1": 100}},
            111: {"id": 111, "order_id": [11, "BC-FNP-IT"], "price_subtotal": 250.0, "analytic_distribution": {"1": 100}},
            121: {"id": 121, "order_id": [12, "BC-FNP-LOG"], "price_subtotal": 175.0, "analytic_distribution": {"2": 100}},
        }
        self.analytics = [{"id": 1, "name": "IT"}, {"id": 2, "name": "LOGISTIQUE"}]

    def search_read(self, model: str, *, domain: list[Any], **kwargs: Any) -> list[dict[str, Any]]:
        self.appels.append((model, "search_read"))
        verifier_appel_odoo(model, "search_read")
        if model == "account.move":
            out = list(self.moves)
            for c in domain:
                if c[0] == "state" and c[1] == "=":
                    out = [m for m in out if m["state"] == c[2]]
                elif c[0] == "move_type" and c[1] == "=":
                    out = [m for m in out if m["move_type"] == c[2]]
            return out
        if model == "res.partner.bank":
            return list(self.banks)
        if model == "purchase.order":
            return list(self.pos)
        if model == "account.move.line":
            return [{"purchase_line_id": [101, "BC-FACTURE"]}]
        if model == "account.analytic.account":
            return list(self.analytics)
        return []

    def read(self, model: str, ids: list[int], **kwargs: Any) -> list[dict[str, Any]]:
        self.appels.append((model, "read"))
        verifier_appel_odoo(model, "read")
        if model == "purchase.order.line":
            return [self.po_lines[i] for i in ids if i in self.po_lines]
        return []


def _journal_avec_verdicts(tmp_path: Path) -> JournalJSONL:
    journal = JournalJSONL(tmp_path / "evenements.jsonl", run_id="test_cloture")
    journal.enregistrer(
        noeud="outil.poser_verdict",
        type_evt="verdict",
        message_id="<m1@test.fr>",
        contenu={
            "facture_odoo_id": 1,
            "couleur": "vert",
            "verdicts": ["OK"],
            "champs_extraits": {"escompte": "Escompte 2% sous 10 jours", "acquittee": False},
        },
    )
    journal.enregistrer(
        noeud="outil.poser_verdict",
        type_evt="verdict",
        message_id="<m2@test.fr>",
        contenu={
            "facture_odoo_id": 2,
            "couleur": "vert",
            "verdicts": ["OK"],
            "champs_extraits": {"acquittee": True},
        },
    )
    journal.enregistrer(
        noeud="outil.poser_verdict",
        type_evt="verdict",
        message_id="<m3@test.fr>",
        contenu={
            "facture_odoo_id": 3,
            "couleur": "orange",
            "verdicts": ["ECART_MONTANT"],
            "champs_extraits": {},
        },
    )
    return journal


def test_proposition_reglement_inclusions_exclusions_et_escompte(tmp_path: Path) -> None:
    odoo = FakeOdooCloture()
    journal = _journal_avec_verdicts(tmp_path)
    dossier = tmp_path / "cloture"

    prop = generer_proposition_reglement(
        odoo=odoo,  # type: ignore[arg-type]
        journal=journal,
        dossier_cloture=dossier,
        date_du_jour="2025-04-30",
    )
    par_ref = {ln["facture"]: ln for ln in prop["lignes"]}

    assert par_ref["FA-OK-ESC"]["statut"] == "INCLUSE"
    assert par_ref["FA-OK-ESC"]["escompte_date_limite"] == "2025-04-30"
    assert par_ref["FA-OK-ESC"]["escompte_economie"] == 3.0  # 2 % du reste dû (150), l'avoir étant déjà lettré

    assert par_ref["FA-ACQUIT"]["statut"] == "EXCLUE"
    assert "acquittée" in par_ref["FA-ACQUIT"]["motif"].lower()

    assert par_ref["FA-ORANGE"]["statut"] == "EXCLUE"
    assert "orange" in par_ref["FA-ORANGE"]["motif"].lower()

    assert par_ref["FA-LOIN"]["statut"] == "EXCLUE"
    assert "2025-05-30" in par_ref["FA-LOIN"]["motif"]

    assert par_ref["AV-IMPUTE"]["statut"] == "INCLUSE"
    assert par_ref["AV-IMPUTE"]["montant"] == 0.0  # déjà retiré du reste dû de FA-OK-ESC

    # Net incluses : 150 (reste dû de FA-OK-ESC) + 120 + 80 + 90 = 440.0
    assert prop["total_a_payer_eur"] == 440.0
    assert ENTETE_PROPOSITION in (dossier / "proposition_reglement.csv").read_text(encoding="utf-8")
    assert ENTETE_PROPOSITION in (dossier / "proposition_reglement.md").read_text(encoding="utf-8")


def test_balance_agee_fnp_et_delai_moyen(tmp_path: Path) -> None:
    odoo = FakeOdooCloture()
    journal = _journal_avec_verdicts(tmp_path)
    dossier = tmp_path / "cloture"

    etats = generer_etats_cloture(
        odoo=odoo,  # type: ignore[arg-type]
        journal=journal,
        dossier_cloture=dossier,
        date_cloture="2025-04-30",
    )
    bal = etats["balance_agee_totaux"]
    # Non échu : FA-OK-ESC (200 - avoir lettré de 50) + FA-LOIN (300) = 450
    assert bal["non_echu"] == 450.0
    # 1-30j : FA-ACQUIT (100) + FA-RETARD-15 (120) = 220
    assert bal["j1_30"] == 220.0
    # 31-60j : FA-RETARD-45 (80)
    assert bal["j31_60"] == 80.0
    # > 60j : FA-RETARD-75 (90)
    assert bal["plus_60"] == 90.0

    # FNP : BC-FNP-IT (250) + BC-FNP-LOG (175) = 425 (BC-FACTURE exclu)
    assert etats["nb_fnp"] == 2
    assert etats["total_fnp_ht"] == 425.0
    assert etats["fnp_par_bu"] == {"IT": 250.0, "LOGISTIQUE": 175.0}
    assert etats["delai_paiement_moyen_jours"] > 0


def _piece(ident: int, total: float, reste: float, **champs: Any) -> dict[str, Any]:
    return {
        "id": ident,
        "name": f"BILL/{ident}",
        "move_type": "in_invoice",
        "state": "posted",
        "partner_id": [2, "GreenPack"],
        "ref": f"P-{ident}",
        "invoice_date": "2025-04-10",
        "invoice_date_due": "2025-05-10",
        "amount_total": total,
        "amount_residual": reste,
        "payment_state": "not_paid" if reste else "paid",
        "reversed_entry_id": False,
        **champs,
    }


def _avoir(ident: int, total: float, reste: float) -> dict[str, Any]:
    return _piece(ident, total, reste, move_type="in_refund", reversed_entry_id=[1, "BILL/1"])


@pytest.mark.parametrize(
    "moves,balance,a_payer",
    [
        ([_piece(1, 400.0, 150.0, payment_state="partial")], 150.0, 150.0),
        ([_piece(1, 400.0, 0.0), _avoir(2, 100.0, 0.0)], 0.0, 0.0),
        ([_piece(1, 400.0, 0.0, payment_state="reversed"), _avoir(2, 400.0, 0.0)], 0.0, 0.0),
        ([_piece(1, 400.0, 300.0, invoice_date_due="2025-07-10"), _avoir(2, 100.0, 0.0)], 300.0, 0.0),
        ([_piece(1, 300.0, 300.0), _avoir(2, 50.0, 50.0)], 250.0, 250.0),
    ],
    ids=["reglee_en_partie", "soldee_avec_avoir", "avoir_total", "avoir_sur_facture_lointaine", "avoir_ouvert"],
)
def test_balance_et_reglement_partent_du_reste_du(
    tmp_path: Path, moves: list[dict[str, Any]], balance: float, a_payer: float
) -> None:
    odoo = FakeOdooCloture()
    odoo.moves = moves
    commun: dict[str, Any] = {
        "odoo": odoo,
        "journal": JournalJSONL(tmp_path / "evenements.jsonl", run_id="test"),
        "dossier_cloture": tmp_path / "cloture",
    }
    assert sum(generer_etats_cloture(**commun)["balance_agee_totaux"][t] for t in TRANCHES) == balance
    proposition = generer_proposition_reglement(**commun)
    assert proposition["total_a_payer_eur"] == a_payer
    factures = [ln for ln in proposition["lignes"] if ln["type"] == "FACTURE" and ln["statut"] == "INCLUSE"]
    assert all(ln["montant"] > 0 for ln in factures)


@pytest.mark.parametrize(
    "texte,inventes",
    [("Solde -123,45 €", []), ("Solde -987.00 €", ["987.00"]), ("BC-005-2024-0005 à J-30", [])],
)
def test_montant_negatif_controle_comme_les_autres(texte: str, inventes: list[str]) -> None:
    assert verifier_chiffres_note(texte, {"total": -123.45}) == inventes


def test_controle_chiffre_invente_et_zero_paiement(tmp_path: Path) -> None:
    odoo = FakeOdooCloture()
    journal = _journal_avec_verdicts(tmp_path)
    dossier_run = tmp_path / "run_sim"
    dossier_run.mkdir()

    # 1. Exécution complète avec LLM simulé honnête -> 0 chiffre inventé
    res = executer_cloture(
        dossier_run=dossier_run,
        odoo=odoo,
        llm=_LLMSimuleCloture(),
        date_cloture="2025-04-30",
    )
    assert res["note"]["chiffres_inventes"] == []
    assert ENTETE_PROPOSITION in Path(res["note"]["note_path"]).read_text(encoding="utf-8")

    # 2. Aucun appel d'écriture ni account.payment fait par dibou/cloture/
    for modele, methode in odoo.appels:
        assert modele != "account.payment"
        assert methode in {"search_read", "read"}
    with pytest.raises(RefusGatewayError, match="Paiement"):
        verifier_appel_odoo("account.payment", "create")

    # 3. LLM qui invente un chiffre (ex. 9876.54) -> détecté et signalé
    class _LLMHallucinateur:
        def invoke(self, messages: Any) -> AIMessage:
            return AIMessage(content="Le total estimé est de 9876,54 € pour 42 fournisseurs.")

    res_hallu = rediger_note_cloture(
        proposition=res["proposition"],
        etats=res["etats"],
        dossier_cloture=dossier_run / "cloture",
        journal=journal,
        llm=_LLMHallucinateur(),
    )
    assert "9876,54" in res_hallu["chiffres_inventes"]
    assert "42" in res_hallu["chiffres_inventes"]
    assert verifier_chiffres_note("Total 440,00 € au 30/04/2025.", {"total": 440.0}) == []


def test_cloture_enregistre_cout_separe_dans_depenses(tmp_path: Path) -> None:
    from dibou.runs import RegistreDepenses

    runs_dir = tmp_path / "runs"
    dossier_run = runs_dir / "r_clo"
    dossier_cloture = dossier_run / "cloture"
    dossier_cloture.mkdir(parents=True)
    journal = JournalJSONL(dossier_run / "evenements.jsonl", run_id="r_clo")
    reg = RegistreDepenses(runs_dir)
    reg.enregistrer_cout("r_clo", 0.05)

    class _LLMUsage:
        def invoke(self, messages: Any) -> AIMessage:
            return AIMessage(
                content=f"{ENTETE_PROPOSITION}\n\nTotal 440,00 €.",
                usage_metadata={"input_tokens": 1000, "output_tokens": 200, "total_tokens": 1200},
            )

    prop = {
        "date_reference": "2025-04-30",
        "horizon": "2025-05-30",
        "nb_incluses": 1,
        "nb_exclues": 0,
        "total_a_payer_eur": 440.0,
        "total_escompte_eur": 0.0,
    }
    etats = {"date_cloture": "2025-04-30", "nb_factures_comptabilisees": 1}
    tarif = {"input_per_1m": 1.0, "cached_input_per_1m": 0.0, "output_per_1m": 5.0}
    res = rediger_note_cloture(
        proposition=prop,
        etats=etats,
        dossier_cloture=dossier_cloture,
        journal=journal,
        llm=_LLMUsage(),
        registre_depenses=reg,
        tarif=tarif,
    )
    assert res["cout_usd"] == 0.002
    assert reg.depense_run_usd("r_clo") == 0.05
    assert reg.depense_cloture_usd("r_clo") == 0.002
    assert reg.total_usd() == 0.052
