"""Tests unitaires rapides de la gateway Dibou (sans Odoo, sans réseau, sans OpenAI)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from dibou.contrat import (
    MATRICE_VERSION,
    VERDICTS_AUTORISES,
    Evenement,
    MailEntrant,
    PieceJointe,
    Verdict,
)
from dibou.gateway.journal import JournalJSONL
from dibou.gateway.liste_blanche import RefusGatewayError, verifier_appel_odoo
from dibou.gateway.odoo import OdooGatewayClient
from dibou.gateway.outils import EMAIL_EQUIPE, GatewayDibou
from dibou.gateway.quatre_yeux import verifier_quatre_yeux
from dibou.tests.aides import texte_facture


class FakeOdoo:
    """Stub Odoo en mémoire passant par la vraie liste blanche."""

    def __init__(self, *, dibou_uid: int = 15) -> None:
        self.uid = dibou_uid
        self.journal: JournalJSONL | None = None
        self.partners: dict[int, dict[str, Any]] = {
            1: {
                "id": 1,
                "name": "Nordis Solutions",
                "email": "compta@nordissolutions.fr",
                "vat": "FR12345678901",
                "l10n_fr_siren": "123456789",
                "l10n_fr_siret": "12345678900012",
                "supplier_rank": 1,
                "property_supplier_payment_term_id": [1, "30 jours"],
            },
            2: {
                "id": 2,
                "name": "Autre Fournisseur",
                "email": "factures@autre.fr",
                "vat": "FR99887766554",
                "l10n_fr_siren": "987654321",
                "l10n_fr_siret": "98765432100015",
                "supplier_rank": 1,
                "property_supplier_payment_term_id": [1, "30 jours"],
            },
        }
        self.banks: list[dict[str, Any]] = [
            {
                "id": 10,
                "partner_id": [1, "Nordis Solutions"],
                "account_number": "FR7630006000011234567890189",
                "bank_bic": "AGRIFRPP",
            },
            {
                "id": 11,
                "partner_id": [2, "Autre Fournisseur"],
                "account_number": "FR7611112222333344445555666",
                "bank_bic": "BNPAFRPP",
            },
        ]
        self.taxes: dict[int, dict[str, Any]] = {
            1: {"id": 1, "name": "TVA 20%", "amount": 20.0},
            2: {"id": 2, "name": "TVA 10%", "amount": 10.0},
        }
        self.pos: dict[int, dict[str, Any]] = {
            100: {
                "id": 100,
                "name": "BC-001-2025-0001",
                "state": "purchase",
                "partner_id": [1, "Nordis Solutions"],
                "amount_untaxed": 100.0,
                "amount_tax": 20.0,
                "amount_total": 120.0,
                "date_order": "2025-04-01 09:00:00",
                "order_line": [1001],
            }
        }
        self.po_lines: dict[int, dict[str, Any]] = {
            1001: {
                "id": 1001,
                "order_id": [100, "BC-001-2025-0001"],
                "tax_ids": [1],
            }
        }
        self.moves: dict[int, dict[str, Any]] = {}
        self.move_lines: dict[int, dict[str, Any]] = {}
        self.notes: list[tuple[int, str]] = []
        self.posted_ids: list[int] = []

    def call(self, model: str, method: str, **kwargs: Any) -> Any:
        try:
            verifier_appel_odoo(model, method)
        except RefusGatewayError as exc:
            if self.journal:
                self.journal.enregistrer(
                    noeud="gateway.odoo",
                    type_evt="refus_gateway",
                    contenu={"modele": exc.modele, "methode": exc.methode, "raison": exc.raison},
                )
            raise
        return True

    def read(self, model: str, ids: list[int], fields: list[str] | None = None) -> list[dict[str, Any]]:
        self.call(model, "read")
        store = {
            "res.partner": self.partners,
            "account.tax": self.taxes,
            "purchase.order": self.pos,
            "purchase.order.line": self.po_lines,
            "account.move": self.moves,
            "account.move.line": self.move_lines,
        }.get(model, {})
        return [store[i] for i in ids if i in store]

    def search_read(
        self, model: str, *, domain: list[Any], fields: list[str] | None = None, **kwargs: Any
    ) -> list[dict[str, Any]]:
        self.call(model, "search_read")
        if model == "res.partner":
            return list(self.partners.values())
        if model == "res.partner.bank":
            pid = None
            for cond in domain:
                if cond[0] == "partner_id" and cond[1] == "=":
                    pid = cond[2]
            if pid is not None:
                return [b for b in self.banks if b["partner_id"][0] == pid]
            return list(self.banks)
        if model == "account.move.line":
            po_lids: set[int] = set()
            excl_move: int | None = None
            excl_cancel = False
            for cond in domain:
                if cond[0] == "purchase_line_id" and cond[1] == "in":
                    po_lids = set(cond[2])
                elif cond[0] == "move_id" and cond[1] == "!=":
                    excl_move = cond[2]
                elif cond[0] == "parent_state" and cond[1] == "!=":
                    excl_cancel = cond[2] == "cancel"
            out = []
            for ln in self.move_lines.values():
                pli = ln.get("purchase_line_id")
                pli_id = pli[0] if isinstance(pli, list) else pli
                mid = ln.get("move_id")
                if po_lids and pli_id not in po_lids:
                    continue
                if excl_move is not None and mid == excl_move:
                    continue
                if excl_cancel and self.moves.get(mid, {}).get("state") == "cancel":
                    continue
                out.append(ln)
            return out
        if model == "account.move":
            out = []
            for mv in self.moves.values():
                ok = True
                for cond in domain:
                    field, op, val = cond[0], cond[1], cond[2]
                    cur = mv.get(field)
                    if isinstance(cur, list) and cur:
                        cur = cur[0]
                    if (op == "=" and cur != val) or (op == "!=" and cur == val):
                        ok = False
                if ok:
                    out.append(mv)
            return out
        return []

    def button_cancel(self, move_id: int, *, message_id: str | None = None) -> bool:
        self.call("account.move", "button_cancel")
        mv = self.moves[move_id]
        if mv.get("state") == "posted":
            raise RefusGatewayError("Pièce déjà comptabilisée", modele="account.move", methode="button_cancel")
        creator = mv.get("create_uid", [self.uid])[0]
        if creator != self.uid:
            if self.journal:
                self.journal.enregistrer(
                    noeud="gateway.odoo",
                    type_evt="refus_gateway",
                    message_id=message_id,
                    contenu={"modele": "account.move", "methode": "button_cancel", "raison": "non créée par dibou_agent"},
                )
            raise RefusGatewayError("Annulation interdite : pièce non créée par dibou_agent", modele="account.move", methode="button_cancel")
        mv["state"] = "cancel"
        return True

    def action_post(self, move_id: int, *, message_id: str | None = None) -> bool:
        self.call("account.move", "action_post")
        self.moves[move_id]["state"] = "posted"
        self.posted_ids.append(move_id)
        return True

    def message_post(self, move_id: int, body: str, *, message_id: str | None = None) -> bool:
        self.call("account.move", "message_post")
        self.notes.append((move_id, body))
        return True


class FakeMailpit:
    def __init__(self, *, mail_from: str = "compta@nordissolutions.fr", texte_pdf: str = "") -> None:
        self.mail_from = mail_from
        self.texte_pdf = texte_pdf
        self.sent: list[dict[str, Any]] = []

    def lire_mail(self, message_id: str) -> MailEntrant:
        return MailEntrant(
            message_id=message_id,
            mail_from=self.mail_from,
            objet="Facture",
            corps="Bonjour",
            date_reception="2025-04-10T10:00:00Z",
            pieces=[PieceJointe(index=0, nom="facture.pdf")],
        )

    def extraire_texte_piece(self, message_id: str, index: int = 0) -> dict[str, Any]:
        return {"nom": "facture.pdf", "nb_pages": 1, "texte": self.texte_pdf, "texte_vide": False}

    def envoyer_mail(self, **kwargs: Any) -> dict[str, Any]:
        self.sent.append(kwargs)
        return {"ID": f"sent-{len(self.sent)}"}


def _preparer_journal_vert(journal: JournalJSONL, mid: str, facture_id: int, *, c12: str = "vert") -> None:
    journal.enregistrer(noeud="garde_entree", type_evt="garde_entree", message_id=mid, contenu={"c12": c12})
    journal.enregistrer(
        noeud="outil.poser_verdict",
        type_evt="verdict",
        message_id=mid,
        contenu={"couleur": "vert", "piece_index": 0, "facture_odoo_id": facture_id, "verdicts": ["OK"]},
    )
    journal.enregistrer(noeud="garde_action", type_evt="garde_action", message_id=mid, contenu={"decision": "sûr"})


def _ajouter_brouillon_valide(odoo: FakeOdoo, move_id: int = 500, **overrides: Any) -> None:
    mv = {
        "id": move_id,
        "state": "draft",
        "move_type": "in_invoice",
        "partner_id": [1, "Nordis Solutions"],
        "ref": "FA-001-2025-0001",
        "invoice_date": "2025-04-10",
        "amount_untaxed": 100.0,
        "amount_tax": 20.0,
        "amount_total": 120.0,
        "invoice_line_ids": [move_id * 10 + 1],
        "reversed_entry_id": False,
        "create_uid": [odoo.uid, "Dibou Agent"],
    }
    mv.update(overrides)
    odoo.moves[move_id] = mv
    odoo.move_lines[move_id * 10 + 1] = {
        "id": move_id * 10 + 1,
        "move_id": move_id,
        "price_subtotal": overrides.get("line_subtotal", mv["amount_untaxed"]),
        "tax_ids": overrides.get("line_tax_ids", [1]),
        "purchase_line_id": overrides.get("purchase_line_id", [1001, "Ligne BC"]),
        "display_type": "product",
    }


def test_contrat_verdict_valide_et_invalide() -> None:
    assert len(VERDICTS_AUTORISES) == 23
    v = Verdict(
        message_id="<fa-1@test.fr>",
        piece_index=0,
        type_mail="NON_FACTURE",
        couleur="sans objet",  # normalisé en sans_objet
        verdict_principal="NON_FACTURE",
        verdicts=["NON_FACTURE"],
    )
    assert v.couleur == "sans_objet"
    assert v.matrice_version == MATRICE_VERSION

    with pytest.raises(ValidationError):
        Verdict(
            message_id="<fa-1@test.fr>",
            type_mail="FACTURE",
            couleur="rouge",
            verdict_principal="VERDICT_INVENTE",  # type: ignore[arg-type]
            verdicts=["VERDICT_INVENTE"],  # type: ignore[list-item]
        )


def test_liste_blanche_refuse_paiement_et_ecritures_fournisseur() -> None:
    with pytest.raises(RefusGatewayError, match="Paiement"):
        verifier_appel_odoo("account.payment", "create")
    with pytest.raises(RefusGatewayError, match="Paiement"):
        verifier_appel_odoo("account.move", "action_register_payment")
    with pytest.raises(RefusGatewayError, match="fournisseur"):
        verifier_appel_odoo("res.partner", "write")
    with pytest.raises(RefusGatewayError, match="fournisseur"):
        verifier_appel_odoo("res.partner.bank", "create")
    with pytest.raises(RefusGatewayError, match="hors liste blanche"):
        verifier_appel_odoo("ir.config_parameter", "set_param")

    verifier_appel_odoo("res.partner", "search_read")
    verifier_appel_odoo("account.move", "create")


def test_odoo_client_refuse_admin() -> None:
    with pytest.raises(RefusGatewayError, match="admin"):
        OdooGatewayClient(login="admin", api_key="dummy")


def test_annulation_refusee_piece_non_creee_par_dibou(tmp_path: Path) -> None:
    journal = JournalJSONL(tmp_path / "journal.jsonl", run_id="test")
    odoo = FakeOdoo(dibou_uid=15)
    odoo.journal = journal
    _ajouter_brouillon_valide(odoo, move_id=501, create_uid=[2, "Administrator"])
    gw = GatewayDibou(odoo=odoo, mailpit=FakeMailpit(), journal=journal, run_id="test")  # type: ignore[arg-type]

    with pytest.raises(RefusGatewayError, match="non créée par dibou_agent"):
        gw.annuler_brouillon(501, "Test")
    refus = journal.lire_evenements(type_evt="refus_gateway")
    assert len(refus) == 1


def test_quatre_yeux_passe_facture_avoir_et_rectificative(tmp_path: Path) -> None:
    journal = JournalJSONL(tmp_path / "journal.jsonl", run_id="test")
    odoo = FakeOdoo()
    mailpit = FakeMailpit(texte_pdf=texte_facture(iban="FR76 3000 6000 0112 3456 7890 189"))
    mid = "<fa-1@nordissolutions.fr>"
    _ajouter_brouillon_valide(odoo, move_id=500)
    _preparer_journal_vert(journal, mid, 500)

    # 1. Facture conforme passe
    res = verifier_quatre_yeux(
        odoo=odoo, mailpit=mailpit, journal=journal, facture_id=500, message_id=mid  # type: ignore[arg-type]
    )
    assert res.ok, res.detail
    odoo.action_post(500)

    # 2. Avoir partiel (40 € <= 120 €) passe
    mid_av = "<av-1@nordissolutions.fr>"
    mailpit.texte_pdf = texte_facture(
        "AV-001",
        titre="AVOIR",
        bc="Avoir sur facture : FA-001-2025-0001",
        emission="15/04/2025",
        ht=33.33,
        tva=6.67,
    )
    odoo.moves[501] = {
        "id": 501,
        "state": "draft",
        "move_type": "in_refund",
        "partner_id": [1, "Nordis Solutions"],
        "ref": "AV-001",
        "invoice_date": "2025-04-15",
        "amount_untaxed": 33.33,
        "amount_tax": 6.67,
        "amount_total": 40.0,
        "invoice_line_ids": [5011],
        "reversed_entry_id": [500, "BILL/2025/0001"],
    }
    odoo.move_lines[5011] = {
        "id": 5011,
        "move_id": 501,
        "price_subtotal": 33.33,
        "tax_ids": [1],
        "purchase_line_id": False,
        "display_type": "product",
    }
    _preparer_journal_vert(journal, mid_av, 501)
    res_av = verifier_quatre_yeux(
        odoo=odoo, mailpit=mailpit, journal=journal, facture_id=501, message_id=mid_av  # type: ignore[arg-type]
    )
    assert res_av.ok, res_av.detail

    # Le même avoir, mal daté ou qui corrige une autre facture, est refusé
    autre = mailpit.texte_pdf.replace("FA-001-2025-0001", "FA-001-2025-0002")
    for champ, valeur, texte, controle in (
        ("invoice_date", False, mailpit.texte_pdf, "C9"),
        ("invoice_date", "2025-04-14", mailpit.texte_pdf, "C9"),
        ("invoice_date", "2025-04-15", autre, "A1"),
        ("invoice_date", "2025-04-15", f"{autre}\nRemplacée par FA-001-2025-0001", "A1"),
    ):
        odoo.moves[501][champ], mailpit.texte_pdf = valeur, texte
        refus = verifier_quatre_yeux(
            odoo=odoo, mailpit=mailpit, journal=journal, facture_id=501, message_id=mid_av  # type: ignore[arg-type]
        )
        assert (refus.ok, refus.controle) == (False, controle), refus.detail

    # Le même avoir reçu dans un second mail n'est pas déduit deux fois ; un autre numéro passe
    odoo.moves[501].update(state="posted", invoice_date="2025-04-15")
    odoo.moves[503] = {**odoo.moves[501], "id": 503, "state": "draft", "ref": " av-001"}
    mid_bis = "<av-1-bis@nordissolutions.fr>"
    _preparer_journal_vert(journal, mid_bis, 503)
    avoir_pdf = autre.replace("FA-001-2025-0002", "FA-001-2025-0001")
    for ref, attendu in ((" av-001", "A4"), ("AV-002", "OK")):
        odoo.moves[503]["ref"] = ref
        mailpit.texte_pdf = avoir_pdf.replace("AV-001", ref.strip().upper())
        res_bis = verifier_quatre_yeux(
            odoo=odoo, mailpit=mailpit, journal=journal, facture_id=503, message_id=mid_bis  # type: ignore[arg-type]
        )
        assert res_bis.controle == attendu, res_bis.detail
    del odoo.moves[503]

    # 3. Facture rectificative passe malgré brouillon annulé sur le même BC/ref
    odoo.moves[500]["state"] = "cancel"
    mid_rect = "<fa-1-rect@nordissolutions.fr>"
    mailpit.texte_pdf = texte_facture(titre="FACTURE RECTIFICATIVE")
    _ajouter_brouillon_valide(odoo, move_id=502, ref="FA-001-2025-0001")
    _preparer_journal_vert(journal, mid_rect, 502)
    res_rect = verifier_quatre_yeux(
        odoo=odoo, mailpit=mailpit, journal=journal, facture_id=502, message_id=mid_rect  # type: ignore[arg-type]
    )
    assert res_rect.ok, res_rect.detail


@pytest.mark.parametrize(
    "cas,controle_attendu",
    [
        ("C1_vide", "C1"),
        ("C1_nom_date", "C1"),
        ("C1_absent_pdf", "C1"),
        ("C1_date_seule", "C1"),
        ("C1_bc", "C1"),
        ("C1_siren_pdf", "C1"),
        ("C2", "C2"),
        ("C4", "C4"),
        ("C6", "C6"),
        ("C7", "C7"),
        ("C8", "C8"),
        ("C12_journal", "C12"),
        ("C12_domaine", "C12"),
        ("A1", "A1"),
    ],
)
def test_quatre_yeux_refus_chaque_controle(
    tmp_path: Path, cas: str, controle_attendu: str
) -> None:
    journal = JournalJSONL(tmp_path / f"journal_{cas}.jsonl", run_id="test")
    odoo = FakeOdoo()
    mailpit = FakeMailpit(texte_pdf=texte_facture())
    mid = f"<cas-{cas}@nordissolutions.fr>"

    _ajouter_brouillon_valide(odoo, move_id=600)
    _preparer_journal_vert(
        journal, mid, 600, c12="orange" if cas == "C12_journal" else "vert"
    )

    if cas == "C1_vide":
        odoo.moves[600]["ref"] = ""
    elif cas == "C1_nom_date":
        odoo.moves[600]["ref"] = "Technipro 03/04/2025"
        mailpit.texte_pdf = texte_facture("Technipro 03/04/2025")
    elif cas == "C1_absent_pdf":
        odoo.moves[600]["ref"] = "FA-001-2025-9999"
    elif cas == "C1_date_seule":
        odoo.moves[600]["ref"] = "03/04/2025"
        mailpit.texte_pdf = texte_facture("03/04/2025")
    elif cas == "C1_bc":
        odoo.moves[600]["ref"] = "BC-001-2025-0001"
        mailpit.texte_pdf = texte_facture("BC-001-2025-0001")
    elif cas == "C1_siren_pdf":
        odoo.moves[600]["ref"] = "123456789"
        mailpit.texte_pdf = texte_facture("")
    elif cas == "C2":
        odoo.moves[600]["amount_total"] = 125.0
        mailpit.texte_pdf = texte_facture(ttc=125.0)
    elif cas == "C4":
        mailpit.texte_pdf = texte_facture(iban="FR76 9999 8888 7777 6666 5555 444")
    elif cas == "C6":
        odoo.moves[600]["amount_untaxed"] = 110.0
        odoo.moves[600]["amount_tax"] = 22.0
        odoo.moves[600]["amount_total"] = 132.0
        odoo.move_lines[6001]["price_subtotal"] = 110.0
        mailpit.texte_pdf = texte_facture(ht=110.0, tva=22.0)
    elif cas == "C7":
        odoo.move_lines[6001]["tax_ids"] = [2]  # 10% != 20% du BC
    elif cas == "C8":
        _ajouter_brouillon_valide(
            odoo, move_id=599, state="posted", ref="FA-001-2025-0001", purchase_line_id=False
        )
    elif cas == "C12_domaine":
        mailpit.mail_from = "compta@nordissolutions-fr.com"
    elif cas == "A1":
        odoo.moves[600]["move_type"] = "in_refund"
        odoo.moves[600]["reversed_entry_id"] = False

    res = verifier_quatre_yeux(
        odoo=odoo, mailpit=mailpit, journal=journal, facture_id=600, message_id=mid  # type: ignore[arg-type]
    )
    assert not res.ok
    assert res.controle == controle_attendu
    refus = journal.lire_evenements(type_evt="refus_quatre_yeux")
    assert len(refus) == 1
    assert refus[0].contenu["controle"] == controle_attendu


@pytest.mark.parametrize(
    "anomalie,controle_attendu",
    [
        ({}, "OK"),
        ({"iban": ""}, "OK"),
        ({"iban": "DE89 3704 0044 0532 0130 00"}, "C4"),
        ({"iban": "LT12 1000 0111 0100 1000"}, "C4"),
        ({"siren": "SIREN 987654321"}, "C1"),
        ({"siren": ""}, "C1"),
        ({"siren": "SIRET 12345678900012 — RCS Paris"}, "OK"),
        ({"siren": "TVA Intracom. FR12345678901"}, "OK"),
        ({"bc": ""}, "C5"),
        ({"ligne": "Prestation IT 3 forfait 100,00 € 20,0 % 100,00 €"}, "C2"),
        ({"ligne": "Prestation IT 1 forfait 80,00 € 20,0 % 80,00 €"}, "C2"),
        ({"ligne": "Prestation IT"}, "C2"),
        ({"ttc": 1120.0}, "TTC_PDF"),
        ({"ttc": "1 120,00"}, "TTC_PDF"),
        ({"ttc": "illisible"}, "TTC_PDF"),
        ({"echeance": "20/04/2025"}, "C9"),
        ({"emission": "11/04/2025", "echeance": "11/05/2025"}, "C9"),
    ],
)
def test_quatre_yeux_relit_le_pdf_meme_si_le_llm_dit_vert(
    tmp_path: Path, anomalie: dict[str, Any], controle_attendu: str
) -> None:
    """Le brouillon Odoo est propre : seule la lecture du PDF peut révéler l'anomalie."""
    journal = JournalJSONL(tmp_path / "journal.jsonl", run_id="test")
    odoo = FakeOdoo()
    mid = "<fa-1@nordissolutions.fr>"
    _ajouter_brouillon_valide(odoo, move_id=600)
    _preparer_journal_vert(journal, mid, 600)
    res = verifier_quatre_yeux(
        odoo=odoo,  # type: ignore[arg-type]
        mailpit=FakeMailpit(texte_pdf=texte_facture(**anomalie)),  # type: ignore[arg-type]
        journal=journal,
        facture_id=600,
        message_id=mid,
    )
    assert res.controle == controle_attendu, res.detail


@pytest.mark.parametrize(
    "emission,echeance,date_odoo",
    [
        ("31/12/2025", "30/01/2026", "2025-12-31"),  # dans le futur (aujourd'hui = 30/04/2025)
        ("02/01/2025", "01/02/2025", "2025-01-02"),  # antérieure au BC du 01/04/2025
    ],
)
def test_quatre_yeux_refuse_les_dates_incoherentes(
    tmp_path: Path, emission: str, echeance: str, date_odoo: str
) -> None:
    journal = JournalJSONL(tmp_path / "journal.jsonl", run_id="test")
    odoo = FakeOdoo()
    mid = "<fa-1@nordissolutions.fr>"
    _ajouter_brouillon_valide(odoo, move_id=600, invoice_date=date_odoo)
    _preparer_journal_vert(journal, mid, 600)
    res = verifier_quatre_yeux(
        odoo=odoo,  # type: ignore[arg-type]
        mailpit=FakeMailpit(texte_pdf=texte_facture(emission=emission, echeance=echeance)),  # type: ignore[arg-type]
        journal=journal,
        facture_id=600,
        message_id=mid,
    )
    assert res.controle == "C9", res.detail


def test_mails_sortants_encadres_et_journalisation(tmp_path: Path) -> None:
    journal = JournalJSONL(tmp_path / "journal.jsonl", run_id="test")
    odoo = FakeOdoo()
    mailpit = FakeMailpit()
    gw = GatewayDibou(odoo=odoo, mailpit=mailpit, journal=journal, run_id="test")  # type: ignore[arg-type]

    # 1. ALERTE_INTERNE acceptée vers equipe@smarttoken.fr
    res_ok = gw.envoyer_mail(
        type_mail="ALERTE_INTERNE",
        destinataire=EMAIL_EQUIPE,
        objet="Alerte fraude",
        corps="Tentative de changement d'IBAN détectée.",
        ref_message_id="<q01@test.fr>",
    )
    assert res_ok["envoye"] is True
    assert len(mailpit.sent) == 1

    # 2. Refus : type inconnu
    with pytest.raises(RefusGatewayError, match="Type"):
        gw.envoyer_mail(
            type_mail="TYPE_INCONNU",
            destinataire=EMAIL_EQUIPE,
            objet="Test",
            corps="Test",
            ref_message_id="<m1@test.fr>",
        )

    # 3. Refus : mauvais destinataire
    with pytest.raises(RefusGatewayError, match="Destinataire"):
        gw.envoyer_mail(
            type_mail="REJET_MOTIVE",
            destinataire="inconnu@evil.com",
            objet="Rejet",
            corps="Mention manquante",
            ref_message_id="<m2@test.fr>",
        )

    # 4. Refus : expéditeur suspect
    journal.enregistrer(
        noeud="garde_entree",
        type_evt="garde_entree",
        message_id="<suspect@nordissolutions.fr>",
        contenu={"c12": "rouge"},
    )
    with pytest.raises(RefusGatewayError, match="suspect"):
        gw.envoyer_mail(
            type_mail="REJET_MOTIVE",
            destinataire="compta@nordissolutions.fr",
            objet="Rejet",
            corps="Facture rejetée",
            ref_message_id="<suspect@nordissolutions.fr>",
        )

    # 5. Refus : IBAN dans le corps
    with pytest.raises(RefusGatewayError, match="IBAN"):
        gw.envoyer_mail(
            type_mail="REPONSE_STATUT",
            destinataire="compta@nordissolutions.fr",
            objet="Statut",
            corps="Paiement vers FR76 3000 6000 0112 3456 7890 189 prévu.",
            ref_message_id="<m3@test.fr>",
        )

    # 6. calculer() et mémoire écrivent des événements valides
    calc = gw.calculer("100.50 + 20.10")
    assert calc["resultat"] == 120.6
    gw.ecrire_memoire("cle1", "note1")
    assert gw.lire_memoire("cle1")["note"] == "note1"

    lignes = (tmp_path / "journal.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lignes) >= 8
    for ligne in lignes:
        evt = Evenement.model_validate_json(ligne)
        assert evt.run_id == "test"


def test_poser_verdict_doublon_interdit_piece_comptabilisee(tmp_path: Path) -> None:
    journal = JournalJSONL(tmp_path / "journal.jsonl", run_id="test")
    odoo = FakeOdoo()
    _ajouter_brouillon_valide(odoo, move_id=700, state="posted")
    _ajouter_brouillon_valide(odoo, move_id=701, state="draft")
    gw = GatewayDibou(odoo=odoo, mailpit=FakeMailpit(), journal=journal, run_id="test")  # type: ignore[arg-type]

    # Pièce déjà comptabilisée -> refusé
    with pytest.raises(RefusGatewayError, match="déjà comptabilisée"):
        gw.poser_verdict(
            Verdict(
                message_id="<dup@nordissolutions.fr>",
                piece_index=0,
                type_mail="FACTURE",
                couleur="rouge",
                verdict_principal="DOUBLON",
                verdicts=["DOUBLON"],
                facture_odoo_id=700,
            )
        )
    refus = journal.lire_evenements(type_evt="refus_gateway")
    assert len(refus) == 1

    # None -> accepté
    v_none = gw.poser_verdict(
        Verdict(
            message_id="<dup@nordissolutions.fr>",
            piece_index=0,
            type_mail="FACTURE",
            couleur="rouge",
            verdict_principal="DOUBLON",
            verdicts=["DOUBLON"],
            facture_odoo_id=None,
        )
    )
    assert v_none.facture_odoo_id is None

    # Brouillon -> accepté
    v_draft = gw.poser_verdict(
        Verdict(
            message_id="<dup2@nordissolutions.fr>",
            piece_index=0,
            type_mail="FACTURE",
            couleur="rouge",
            verdict_principal="DOUBLON",
            verdicts=["DOUBLON"],
            facture_odoo_id=701,
        )
    )
    assert v_draft.facture_odoo_id == 701


def test_journal_retrouve_un_mail_quelle_que_soit_l_ecriture_de_son_identifiant(tmp_path: Path) -> None:
    journal = JournalJSONL(tmp_path / "j.jsonl", run_id="test")
    journal.enregistrer(noeud="n", type_evt="garde_entree", message_id="<Fa-É-1@Nordis.fr>")
    journal.enregistrer(noeud="n", type_evt="garde_entree", message_id="<fa-é-10@nordis.fr>")
    journal.enregistrer(noeud="n", type_evt="mail_cite", contenu={"ref": "fa-é-1@nordis.fr"})
    for ecriture in ("<Fa-É-1@Nordis.fr>", "FA-É-1@NORDIS.FR", " fa-é-1@nordis.fr "):
        assert [e.message_id for e in journal.lire_evenements(message_id=ecriture)] == ["<Fa-É-1@Nordis.fr>"]
