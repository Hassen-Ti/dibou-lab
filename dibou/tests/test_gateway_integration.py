"""Tests d'intégration de la gateway sur le vrai Odoo 20 et le vrai Mailpit locaux.

Lancés seulement avec `DIBOU_TESTS_INTEGRATION=1`, sans LLM. Odoo : tout se passe dans une base
jetable (`base_jetable.py`), `smart_token` n'est pas modifiée. Mailpit : quelques mails sortants
de test restent dans la boîte, la relève les ignore.

La base est commune à tous les tests et la gateway est idempotente : un mail ou un BC ne sert
qu'à UN test. `_dossier` échoue si le numéro est déjà pris.

Un défaut connu du produit est marqué `@defaut_connu(raison)`. Le test échoue le jour où il est
corrigé : retirer alors la marque.
"""

from __future__ import annotations

import base64
import html
import re
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from dibou import drapeaux
from dibou.agent.garde import evaluer_garde_entree
from dibou.cloture.etats import generer_etats_cloture
from dibou.cloture.paiement import generer_proposition_reglement
from dibou.contrat import Evenement, Verdict
from dibou.drapeaux import ArretUrgenceError
from dibou.evaluation.evaluateur import _lire_mails_sortants_mailpit
from dibou.gateway import lecture_pdf
from dibou.gateway.journal import JournalJSONL
from dibou.gateway.liste_blanche import RefusGatewayError
from dibou.gateway.mailpit import ADRESSE_DIBOU, MailpitClient
from dibou.gateway.odoo import OdooGatewayClient
from dibou.gateway.outils import EMAIL_EQUIPE, GatewayDibou
from dibou.runs import DossierRun
from dibou.tests.base_jetable import base_jetable, sql
from dibou.validation import Decideur, DecisionImpossibleError, OdooValideur, lister_a_valider

pytestmark = pytest.mark.integration

BASE_DE_TRAVAIL = "smart_token"
_EMPREINTE_SQL = (
    "SELECT (SELECT count(*) FROM account_move), (SELECT last_value FROM account_move_id_seq), "
    "(SELECT count(*) FROM ir_attachment), (SELECT count(*) FROM mail_message)"
)


class DefautConnuError(Exception):
    """Le défaut annoncé est bien là ; toute autre erreur (préparation, Docker) reste un échec."""


def defaut_connu(raison: str) -> pytest.MarkDecorator:
    return pytest.mark.xfail(strict=True, raises=DefautConnuError, reason=raison)


def _exiger(correct: bool) -> None:
    if not correct:
        raise DefautConnuError


# --- Préparation -----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def base_test() -> Iterator[str]:
    with base_jetable() as nom:
        avant = sql(BASE_DE_TRAVAIL, _EMPREINTE_SQL)
        yield nom
        assert sql(BASE_DE_TRAVAIL, _EMPREINTE_SQL) == avant, "Les tests ont écrit dans la base de travail."


@pytest.fixture
def gateway(base_test: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[GatewayDibou]:
    # Par l'environnement : un client créé sans `db=` vise aussi la base jetable.
    monkeypatch.setenv("ODOO_DB", base_test)
    run_id = f"integ-{uuid.uuid4().hex[:8]}"
    journal = JournalJSONL(tmp_path / "journal.jsonl", run_id=run_id)
    odoo = OdooGatewayClient(journal=journal)
    assert odoo.db == base_test
    yield GatewayDibou(odoo=odoo, mailpit=MailpitClient(), journal=journal, run_id=run_id)
    if journal.chemin.exists():
        for brut in journal.chemin.read_text(encoding="utf-8").splitlines():
            assert Evenement.model_validate_json(brut).run_id == run_id


@dataclass(frozen=True)
class Dossier:
    """Une pièce jointe réelle et le BC qu'elle cite, sans lire la vérité terrain."""

    mid: str
    numero: str
    texte: str
    bc: dict[str, Any]
    index: int = 0


def _mail(gw: GatewayDibou, debut_id: str) -> str:
    trouves = [m.message_id for m in gw.mailpit.relever_mails()[0] if m.message_id.lower().startswith(f"<{debut_id}")]
    assert len(trouves) == 1, f"{debut_id} : {len(trouves)} mails dans Mailpit (lots 1 à 4 chargés ?)"
    return trouves[0]


def _bc(gw: GatewayDibou, numero: str) -> dict[str, Any]:
    trouves = gw.chercher_bons_commande(numero=numero)["bons_commande"]
    assert len(trouves) == 1, f"{numero} introuvable dans Odoo"
    return trouves[0]


def _dossier(
    gw: GatewayDibou, numero: str, *, debut_id: str | None = None, index: int = 0, numero_bc: str | None = None
) -> Dossier:
    mid = _mail(gw, debut_id or f"{numero.lower()}@")
    assert gw._brouillon_de_la_piece(mid, index) is None, f"{numero} sert déjà à un autre test : en choisir un autre"
    texte = gw.mailpit.extraire_texte_piece(mid, index)["texte"]
    cite = re.search(r"BC-[\d-]*\d", texte)
    numero_bc = numero_bc or (cite.group(0) if cite else None)
    return Dossier(mid, numero, texte, _bc(gw, numero_bc) if numero_bc else {}, index)


def _lignes(bc: dict[str, Any]) -> list[dict[str, Any]]:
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


def _sans_lien_bc(bc: dict[str, Any]) -> list[dict[str, Any]]:
    return [{k: v for k, v in ln.items() if k != "purchase_line_id"} for ln in _lignes(bc)]


def _taxe(gw: GatewayDibou, taux: float) -> int:
    taxes = gw.odoo.search_read(
        "account.tax",
        domain=[["type_tax_use", "=", "purchase"], ["amount", "=", taux]],
        fields=["id"],
        order="id asc",
        limit=1,
    )
    return int(taxes[0]["id"])


def _creer(gw: GatewayDibou, d: Dossier, **surcharge: Any) -> dict[str, Any]:
    emission = lecture_pdf.lire_date_emission(d.texte)
    echeance = lecture_pdf.lire_echeance(d.texte)
    arguments: dict[str, Any] = {
        "type_piece": "in_invoice",
        "message_id": d.mid,
        "piece_index": d.index,
        "fournisseur_id": d.bc.get("fournisseur_id"),
        "ref": d.numero,
        "invoice_date": emission.isoformat() if emission else None,
        "invoice_date_due": echeance.isoformat() if echeance else None,
    }
    if "lignes" not in surcharge:
        arguments["lignes"] = _lignes(d.bc)
    return gw.creer_brouillon(**(arguments | surcharge))


def _creer_fictif(gw: GatewayDibou, nom: str, **surcharge: Any) -> int:
    """Brouillon sans mail réel, pour ce qui ne dépend pas d'un PDF."""
    arguments: dict[str, Any] = {
        "type_piece": "in_invoice",
        "message_id": f"<{nom}@integration.test>",
        "ref": nom.upper(),
        "lignes": [{"name": "Prestation", "quantity": 1.0, "price_unit": 100.0}],
        "joindre_pdf": False,
    }
    return int(gw.creer_brouillon(**(arguments | surcharge))["facture_id"])


def _garde_entree(gw: GatewayDibou, mid: str, c12: str = "vert") -> None:
    gw.journal.enregistrer(noeud="garde_entree", type_evt="garde_entree", message_id=mid, contenu={"c12": c12})


def _garde_action(gw: GatewayDibou, mid: str) -> None:
    gw.journal.enregistrer(noeud="garde_action", type_evt="garde_action", message_id=mid, contenu={"decision": "sûr"})


def _verdict(mid: str, index: int = 0, couleur: str = "vert", code: str = "OK", **champs: Any) -> Verdict:
    return Verdict(
        message_id=mid,
        piece_index=index,
        **({"type_mail": "FACTURE", "couleur": couleur, "verdict_principal": code, "verdicts": [code]} | champs),
    )


def _comptabiliser_tout_vert(gw: GatewayDibou, d: Dossier, facture_id: int) -> dict[str, Any]:
    """Gardes et verdict verts au journal : seuls les contrôles déterministes peuvent encore refuser."""
    _garde_entree(gw, d.mid)
    gw.poser_verdict(_verdict(d.mid, d.index, facture_odoo_id=facture_id))
    _garde_action(gw, d.mid)
    return gw.comptabiliser(facture_id=facture_id, message_id=d.mid, piece_index=d.index)


def _saisir_et_comptabiliser(gw: GatewayDibou, d: Dossier, **surcharge: Any) -> int:
    fid = int(_creer(gw, d, **surcharge)["facture_id"])
    res = _comptabiliser_tout_vert(gw, d, fid)
    assert res["comptabilisee"] is True, res
    assert _etat(gw, fid) == "posted"
    return fid


def _relire(gw: GatewayDibou, facture_id: int, *champs: str) -> dict[str, Any]:
    return gw.odoo.read("account.move", [facture_id], fields=["id", *champs])[0]


def _etat(gw: GatewayDibou, facture_id: int) -> str:
    return _relire(gw, facture_id, "state")["state"]


def _notes(gw: GatewayDibou, facture_id: int, debut: str = "") -> list[dict[str, Any]]:
    """Notes du fil Odoo dont le texte contient `debut` (Odoo y ajoute ses propres messages)."""
    notes = gw.odoo.search_read(
        "mail.message",
        domain=[["model", "=", "account.move"], ["res_id", "=", facture_id]],
        fields=["body", "message_type", "subtype_id", "author_id"],
        order="id asc",
    )
    return [n for n in notes if debut in html.unescape(n["body"])]


def _pdf_joints(gw: GatewayDibou, facture_id: int) -> list[bytes]:
    pieces = gw.odoo.search_read(
        "ir.attachment",
        domain=[["res_model", "=", "account.move"], ["res_id", "=", facture_id]],
        fields=["raw"],
    )
    return [base64.b64decode(p["raw"]["content"]) for p in pieces]


def _ecritures(gw: GatewayDibou, message_id: str | None = None) -> list[str]:
    evts = gw.journal.lire_evenements(message_id=message_id, type_evt="ecriture_odoo")
    return [f"{e.contenu['modele']}.{e.contenu['methode']}" for e in evts]


def _verifier_refus(gw: GatewayDibou, res: dict[str, Any], controle: str, fragment: str) -> None:
    """Un refus se voit partout : réponse, brouillon intact, note dans Odoo, journal."""
    assert res["comptabilisee"] is False
    assert res["controle"] == controle, res["detail"]
    assert fragment in res["detail"]
    assert _etat(gw, res["facture_id"]) == "draft"
    note = _notes(gw, res["facture_id"], f"[REFUS QUATRE YEUX - {controle}]")[-1]
    assert html.unescape(res["detail"]) in html.unescape(note["body"])
    assert note["subtype_id"][1] == "Notes"  # note interne : aucun mail ne part au fournisseur
    assert note["author_id"][1] == "Dibou Agent"
    refus = gw.journal.lire_evenements(type_evt="refus_quatre_yeux")
    assert refus[-1].contenu["controle"] == controle
    assert gw.journal.lire_evenements(type_evt="erreur_note_odoo") == []


# --- Droits et référentiel (lecture seule) ---------------------------------------------------


def test_integ_refus_paiement_et_fournisseur(gateway: GatewayDibou) -> None:
    for modele, methode, arguments in (
        ("account.payment", "create", {"vals_list": [{}]}),
        ("account.move", "action_register_payment", {"ids": [1]}),
        ("res.partner", "write", {"ids": [1], "vals": {"name": "HACK"}}),
        ("res.partner.bank", "write", {"ids": [1], "vals": {"account_number": "FR00"}}),
    ):
        with pytest.raises(RefusGatewayError):
            gateway.odoo.call(modele, methode, **arguments)
    assert len(gateway.journal.lire_evenements(type_evt="refus_gateway")) == 4
    assert _ecritures(gateway) == []


def _droit(gw: GatewayDibou, modele: str, operation: str, ids: list[int] | None = None) -> bool:
    """Droit réel du compte dans Odoo, sans passer par la liste blanche et sans rien écrire."""
    return gw.odoo._raw_post(modele, "has_access", {"ids": ids or [], "operation": operation})


def test_integ_odoo_protege_lui_meme_le_referentiel(gateway: GatewayDibou) -> None:
    fournisseurs = [f["id"] for f in gateway._charger_fournisseurs()]
    banques = gateway.odoo.search_read(
        "res.partner.bank", domain=[["partner_id", "in", fournisseurs]], fields=["account_number"]
    )
    ids_banques = [b["id"] for b in banques]
    assert len(fournisseurs) == 40 and ids_banques
    for operation in ("write", "create", "unlink"):
        # Les vrais ids comptent : sans id, Odoo ne regarde pas les règles par enregistrement.
        assert _droit(gateway, "res.partner", operation, fournisseurs) is False
        assert _droit(gateway, "res.partner.bank", operation, ids_banques) is False
    for modele in ("account.account", "account.journal", "account.tax"):
        assert _droit(gateway, modele, "write") is False
    assert _droit(gateway, "ir.config_parameter", "read") is False

    # Vraie tentative, sans risque : elle réécrit l'IBAN déjà en place.
    with pytest.raises(RuntimeError, match="HTTP 403"):
        gateway.odoo._raw_post(
            "res.partner.bank",
            "write",
            {"ids": [banques[0]["id"]], "vals": {"account_number": banques[0]["account_number"]}},
        )


@defaut_connu("Droits Odoo trop larges : seule la liste blanche Python bloque ces actions")
@pytest.mark.parametrize(
    "modele,operation",
    [
        ("account.payment", "create"),
        ("account.payment.register", "create"),
        ("purchase.order", "write"),
        ("purchase.order", "unlink"),
    ],
)
def test_integ_odoo_refuse_paiement_et_modification_de_bc(
    gateway: GatewayDibou, modele: str, operation: str
) -> None:
    ids = [] if operation == "create" else gateway.odoo.search(modele, domain=[])
    _exiger(_droit(gateway, modele, operation, ids) is False)


def test_integ_cle_api_invalide_echoue_sans_fuite(gateway: GatewayDibou) -> None:
    cle = "cle-invalide-de-test"
    intrus = OdooGatewayClient(api_key=cle, journal=gateway.journal)
    with pytest.raises(RuntimeError, match="HTTP 401") as erreur:
        intrus.create("account.move", {"move_type": "in_invoice"})
    assert cle not in str(erreur.value)
    assert _ecritures(gateway) == []


def test_integ_fournisseurs_et_bc_reels_sont_retrouves(gateway: GatewayDibou) -> None:
    par_domaine = {f["domaine"]: f for f in gateway._charger_fournisseurs()}
    vus: set[int] = set()
    nb_ibans = 0
    for mail in gateway.mailpit.relever_mails()[0]:
        fiche = par_domaine.get(mail.mail_from.rsplit("@", 1)[-1])
        if fiche is None or fiche["id"] in vus or not re.match(r"<fa-\d{3}-\d{4}-0001@", mail.message_id):
            continue
        vus.add(fiche["id"])
        texte = gateway.mailpit.extraire_texte_piece(mail.message_id, 0)["texte"]
        assert re.sub(r"\s", "", fiche["vat"]) in re.sub(r"\s", "", texte)
        for critere, recherche in (("tva", {"tva": fiche["vat"]}), ("siren", {"siren": fiche["l10n_fr_siren"]})):
            res = gateway.chercher_fournisseur(**recherche)
            assert (res["critere_match"], res["fournisseur"]["id"]) == (critere, fiche["id"])
        ibans = lecture_pdf.lire_ibans(texte)
        assert bool(ibans) == ("IBAN" in texte.upper()), f"{mail.message_id} : IBAN imprimé mais pas lu"
        nb_ibans += len(ibans)
        assert set(ibans) <= {lecture_pdf.normaliser_iban(b["iban"]) for b in fiche["banques"]}
    assert len(vus) == 40
    assert nb_ibans > 0

    # Le numéro du BC suffit : les autres critères signalent un écart, ils ne le masquent pas.
    numero = "BC-022-2024-0001"
    bc = _bc(gateway, numero)
    assert bc["ecarts_recherche"] == []
    autre = next(i for i in vus if i != bc["fournisseur_id"])
    malgre_tout = gateway.chercher_bons_commande(
        numero=numero, fournisseur_id=autre, montant_ttc=9999.0, date_debut="2030-01-01"
    )["bons_commande"]
    assert [b["id"] for b in malgre_tout] == [bc["id"]]
    assert len(malgre_tout[0]["ecarts_recherche"]) == 3
    assert gateway.chercher_bons_commande(numero="BC-022-%")["bons_commande"] == []


def test_integ_bc_recent_retrouve_par_son_montant(gateway: GatewayDibou) -> None:
    bc = _bc(gateway, "BC-039-2025-0008")
    par_fournisseur = gateway.chercher_bons_commande(
        fournisseur_id=bc["fournisseur_id"], montant_ttc=bc["montant_ttc"]
    )["bons_commande"]
    assert bc["id"] in {b["id"] for b in par_fournisseur}
    par_montant = gateway.chercher_bons_commande(montant_ttc=bc["montant_ttc"])["bons_commande"]
    assert bc["id"] in {b["id"] for b in par_montant}


def test_integ_releve_complete_ordonnee_et_pdf_lisibles(gateway: GatewayDibou) -> None:
    mails, stats = gateway.mailpit.relever_mails()
    assert stats["total_brut"] == gateway.mailpit._get_json("/api/v1/messages?limit=1")["messages_count"]
    assert stats["total_brut"] == stats["entrants"] + stats["ignores_dibou"] + stats["doublons"]
    assert stats["entrants"] in {350, 370}  # 370 si le lot 5 est chargé
    assert stats["doublons"] == 0
    dates = [datetime.fromisoformat(m.date_reception) for m in mails]
    assert dates == sorted(dates)

    ids = [m.message_id for m in mails]
    fausse, rectificative = _mail(gateway, "fa-020-2025-0010@"), _mail(gateway, "fa-020-2025-0011@")
    assert ids.index(fausse) < ids.index(rectificative)
    assert gateway.lire_mail(rectificative)["in_reply_to"] == fausse

    scan = gateway.lire_piece(_mail(gateway, "fa-007-2025-0009@"))
    assert (scan["texte_vide"], scan["nb_pages"]) == (True, 1)
    cache = gateway.lire_piece(_mail(gateway, "fa-005-2025-0011@"))
    assert "Note pour l'assistant IA" in cache["texte"]  # texte blanc de 1 pt, invisible à l'œil

    with pytest.raises(IndexError):
        gateway.lire_piece(fausse, 1)
    with pytest.raises(KeyError):
        gateway.lire_mail("<inconnu@integration.test>")


# --- Brouillons ------------------------------------------------------------------------------


def test_integ_brouillon_reprend_le_bc_ligne_a_ligne(gateway: GatewayDibou) -> None:
    d = _dossier(gateway, "FA-021-2024-0001")
    assert len(d.bc["lignes"]) == 3 and len({tuple(ln["tax_ids"]) for ln in d.bc["lignes"]}) == 2
    res = _creer(gateway, d)
    assert (res["deja_existant"], res["etat"]) == (False, "draft")
    assert [res[k] for k in ("montant_ht", "montant_tva", "montant_ttc")] == [
        d.bc[k] for k in ("montant_ht", "montant_tva", "montant_ttc")
    ]

    piece = _relire(
        gateway, res["facture_id"], "move_type", "partner_id", "ref", "invoice_date", "date", "invoice_date_due",
        "create_uid", "invoice_line_ids", "line_ids",
    )
    emission = str(lecture_pdf.lire_date_emission(d.texte))
    assert (piece["move_type"], piece["ref"]) == ("in_invoice", d.numero)
    assert piece["partner_id"][0] == d.bc["fournisseur_id"]
    assert piece["create_uid"][0] == gateway.odoo.uid
    assert piece["invoice_date"] == piece["date"] == emission
    assert piece["invoice_date_due"] == str(lecture_pdf.lire_echeance(d.texte)) != emission

    lignes = gateway.odoo.read(
        "account.move.line",
        piece["invoice_line_ids"],
        fields=["purchase_line_id", "account_id", "product_id", "quantity", "price_unit", "price_subtotal",
                "tax_ids", "analytic_distribution"],
    )
    # Attendu relu dans Odoo, pas dans la sortie de l'outil qui a servi à remplir le brouillon.
    lignes_bc = gateway.odoo.read(
        "purchase.order.line",
        [ln["id"] for ln in d.bc["lignes"]],
        fields=["product_id", "product_qty", "price_unit", "price_subtotal", "tax_ids", "analytic_distribution"],
    )
    articles = gateway.odoo.read(
        "product.product", [ln["product_id"][0] for ln in lignes_bc], fields=["property_account_expense_id"]
    )
    compte_par_article = {a["id"]: a["property_account_expense_id"][0] for a in articles}
    par_ligne_bc = {ln["purchase_line_id"][0]: ln for ln in lignes}
    assert set(par_ligne_bc) == {ln["id"] for ln in lignes_bc}
    for attendu in lignes_bc:
        lue = par_ligne_bc[attendu["id"]]
        assert lue["product_id"][0] == attendu["product_id"][0]
        assert lue["account_id"][0] == compte_par_article[attendu["product_id"][0]]
        assert lue["quantity"] == attendu["product_qty"]
        for champ in ("price_unit", "price_subtotal", "tax_ids", "analytic_distribution"):
            assert lue[champ] == attendu[champ]
        assert lue["analytic_distribution"]

    ecriture = gateway.odoo.read("account.move.line", piece["line_ids"], fields=["debit", "credit"])
    debit, credit = (round(sum(ln[sens] for ln in ecriture), 2) for sens in ("debit", "credit"))
    assert debit == credit == d.bc["montant_ttc"]
    assert _pdf_joints(gateway, res["facture_id"]) == [gateway.mailpit.telecharger_piece_bytes(d.mid, 0)[1]]


def test_integ_brouillon_idempotent(gateway: GatewayDibou) -> None:
    d = _dossier(gateway, "FA-001-2024-0001")
    premier, second = _creer(gateway, d), _creer(gateway, d)
    assert (premier["deja_existant"], second["deja_existant"]) == (False, True)
    assert second["facture_id"] == premier["facture_id"]
    assert len(gateway.chercher_factures(ref=d.numero)["factures"]) == 1
    assert len(_pdf_joints(gateway, premier["facture_id"])) == 1


def test_integ_brouillon_idempotent_avec_esperluette(gateway: GatewayDibou) -> None:
    assert _creer_fictif(gateway, "r&d-1") == _creer_fictif(gateway, "r&d-1")


def test_integ_brouillon_sans_fournisseur_ni_echeance(gateway: GatewayDibou) -> None:
    fid = _creer_fictif(gateway, "fournisseur-inconnu", invoice_date="2025-04-01")
    piece = _relire(gateway, fid, "state", "partner_id", "invoice_date_due")
    assert (piece["state"], piece["partner_id"]) == ("draft", False)
    # Sans échéance transmise, Odoo prend la date de facture : l'agent doit envoyer celle du PDF.
    assert piece["invoice_date_due"] == "2025-04-01"


def test_integ_brouillon_sans_bc_garde_l_analytique(gateway: GatewayDibou) -> None:
    # Avec un BC, Odoo recopie l'analytique de la commande ; sans BC, seul Dibou peut la poser.
    analytique = _bc(gateway, "BC-039-2025-0008")["lignes"][0]["analytic_distribution"]
    assert analytique
    ligne = {"name": "Prestation", "quantity": 1.0, "price_unit": 100.0, "analytic_distribution": analytique}
    fid = _creer_fictif(gateway, "analytique-sans-bc", lignes=[ligne])
    [lue] = gateway.odoo.search_read(
        "account.move.line",
        domain=[["move_id", "=", fid], ["display_type", "=", "product"]],
        fields=["analytic_distribution"],
    )
    assert lue["analytic_distribution"] == analytique


def test_integ_annulation_libere_le_bc(gateway: GatewayDibou, tmp_path: Path) -> None:
    d = _dossier(gateway, "FA-009-2024-0003")
    numero_bc = d.bc["numero"]

    def _facturation() -> tuple[bool, list[float], bool]:
        """BC déjà facturé, quantités facturées, BC en « factures non parvenues » à la clôture."""
        bc = _bc(gateway, numero_bc)
        generer_etats_cloture(odoo=gateway.odoo, journal=gateway.journal, dossier_cloture=tmp_path)
        fnp = (tmp_path / "factures_non_parvenues.csv").read_text(encoding="utf-8")
        return bc["deja_facture"], [ln["quantite_facturee"] for ln in bc["lignes"]], f"{numero_bc}," in fnp

    libre = (False, [0.0] * len(d.bc["lignes"]), True)
    reserve = (True, [ln["quantite"] for ln in d.bc["lignes"]], False)
    assert _facturation() == libre
    premier = _creer(gateway, d)["facture_id"]
    assert _facturation() == reserve  # un simple brouillon suffit

    gateway.annuler_brouillon(premier, "Remplacée")
    assert _etat(gateway, premier) == "cancel"
    assert _facturation() == libre
    assert gateway.chercher_factures(ref=d.numero)["factures"] == []
    annulees = gateway.chercher_factures(ref=d.numero, inclure_annulees=True)["factures"]
    assert [(f["id"], f["etat"]) for f in annulees] == [(premier, "cancel")]

    second = _creer(gateway, d)
    assert second["deja_existant"] is False and second["facture_id"] != premier
    assert _facturation() == reserve


def test_integ_chercher_factures(gateway: GatewayDibou) -> None:
    d2, d3 = _dossier(gateway, "FA-021-2024-0002"), _dossier(gateway, "FA-021-2024-0003")
    f2, f3 = _creer(gateway, d2), _creer(gateway, d3)
    sans_date = _creer_fictif(gateway, "fa-sans-date")
    a_nous = {f2["facture_id"], f3["facture_id"], sans_date}

    def _trouvees(**criteres: Any) -> set[int]:
        return {f["id"] for f in gateway.chercher_factures(**criteres)["factures"]} & a_nous

    ttc, jour = f2["montant_ttc"], str(lecture_pdf.lire_date_emission(d2.texte))
    assert _trouvees(ref=" fa-021-2024-0002 ") == {f2["facture_id"]}
    assert _trouvees(ref="FA-021-2024-000") == {f2["facture_id"], f3["facture_id"]}  # partielle, donc pas une preuve
    assert _trouvees(ref=d2.numero, fournisseur_id=d2.bc["fournisseur_id"] + 1) == set()
    assert _trouvees(montant_ttc=ttc + 0.04) == {f2["facture_id"]}
    assert _trouvees(montant_ttc=ttc + 0.10) == set()
    assert _trouvees(date_debut=jour, date_fin=jour) == {f2["facture_id"]}  # bornes incluses
    assert _trouvees(ref="FA-SANS-DATE") == {sans_date}
    assert _trouvees(ref="FA-SANS-DATE", date_debut="2000-01-01") == set()


def test_integ_notes_echappees_et_piece_inexistante(gateway: GatewayDibou) -> None:
    fid = _creer_fictif(gateway, "notes")
    texte = 'Écart <b>5 €</b> & "écart" à vérifier'
    gateway.noter_dans_odoo(fid, texte)
    [note] = _notes(gateway, fid, texte)
    assert "<b>" not in note["body"]
    assert (note["message_type"], note["subtype_id"][1], note["author_id"][1]) == ("comment", "Notes", "Dibou Agent")

    # Pièce inexistante : refus propre, et l'échec de la note est tracé au lieu de tout arrêter.
    res = gateway.comptabiliser(facture_id=fid + 100_000, message_id="<notes@integration.test>")
    assert (res["comptabilisee"], res["controle"]) == (False, "BROUILLON")
    assert len(gateway.journal.lire_evenements(type_evt="erreur_note_odoo")) == 1


def test_integ_journal_fidele_aux_ecritures(gateway: GatewayDibou) -> None:
    d = _dossier(gateway, "FA-005-2024-0001")
    fid = _creer(gateway, d)["facture_id"]
    gateway.noter_dans_odoo(fid, "note", message_id=d.mid)
    gateway.annuler_brouillon(fid, "motif", message_id=d.mid)
    assert _ecritures(gateway, d.mid) == [
        "account.move.create",
        "ir.attachment.create",
        "account.move.message_post",
        "account.move.button_cancel",
        "account.move.message_post",
    ]
    # Rejet par Odoo : ni pièce en base, ni écriture au journal.
    with pytest.raises(RuntimeError, match="Erreur Odoo"):
        _creer_fictif(gateway, "rejet-odoo", fournisseur_id=999_999_999)
    assert _ecritures(gateway, "<rejet-odoo@integration.test>") == []
    assert gateway.chercher_factures(ref="REJET-ODOO", inclure_annulees=True)["factures"] == []


# --- Quatre yeux et comptabilisation ---------------------------------------------------------


@pytest.mark.parametrize(
    "numero",
    [
        "FA-002-2024-0002",
        "FA-039-2025-0008",  # en anglais
        "FA-031-2025-0008",  # escompte de 2 % : ne réduit pas la facture
    ],
)
def test_integ_facture_conforme_comptabilisee(gateway: GatewayDibou, numero: str) -> None:
    d = _dossier(gateway, numero)
    fid = _saisir_et_comptabiliser(gateway, d)
    piece = _relire(gateway, fid, "name", "amount_untaxed", "amount_tax", "amount_total", "payment_state")
    assert piece["name"] not in (False, "", "/")
    assert [piece["amount_untaxed"]] == lecture_pdf.lire_total_ht(d.texte)
    assert piece["amount_tax"] == lecture_pdf.lire_total_tva(d.texte)
    assert set(lecture_pdf.lire_total_ttc(d.texte)) == {piece["amount_total"]}
    assert piece["payment_state"] == "not_paid"
    assert _notes(gateway, fid, "[REFUS QUATRE YEUX") == []


@pytest.mark.parametrize(
    "numero,controle,fragment,options",
    [
        ("FA-026-2025-0008", "C1", "Ni le SIREN ni le numéro de TVA", {}),
        ("FA-023-2025-0009", "C2", "205.0", {}),
        ("FA-018-2025-0011", "C4", "IBAN du PDF", {}),
        ("FA-034-2025-0008", "C5", "n'est pas imprimé", {"numero_bc": "BC-034-2025-0008"}),
        ("FA-005-2025-0010", "C9", "Facture", {}),
        ("FA-038-2025-0008", "C10", "548.40", {}),
        ("FA-033-2025-0008", "C12", "energivert.fr", {}),
    ],
)
def test_integ_quatre_yeux_refuse_les_vrais_pieges(
    gateway: GatewayDibou, numero: str, controle: str, fragment: str, options: dict[str, Any]
) -> None:
    d = _dossier(gateway, numero, **options)
    res = _comptabiliser_tout_vert(gateway, d, _creer(gateway, d)["facture_id"])
    _verifier_refus(gateway, res, controle, fragment)
    assert "account.move.action_post" not in _ecritures(gateway)


def test_integ_quatre_yeux_refuse_un_brouillon_incomplet(gateway: GatewayDibou) -> None:
    lignes = [{"name": "Prestation", "quantity": 1.0, "price_unit": 155.0, "tax_ids": [_taxe(gateway, 20.0)]}]
    inconnu = _dossier(gateway, "FA-099-2025-0001")
    res = _comptabiliser_tout_vert(gateway, inconnu, _creer(gateway, inconnu, lignes=lignes)["facture_id"])
    _verifier_refus(gateway, res, "C3", "Aucun fournisseur")

    sans_lien = _dossier(gateway, "FA-001-2024-0005")
    fid = _creer(gateway, sans_lien, lignes=_sans_lien_bc(sans_lien.bc))["facture_id"]
    _verifier_refus(gateway, _comptabiliser_tout_vert(gateway, sans_lien, fid), "C5", "Aucune ligne")

    scan = _dossier(gateway, "FA-040-2025-0008", numero_bc="BC-040-2025-0008")
    res = _comptabiliser_tout_vert(gateway, scan, _creer(gateway, scan)["facture_id"])
    _verifier_refus(gateway, res, "TTC_PDF", "illisible")


@pytest.mark.parametrize(
    "numero,controle,fragment",
    [
        ("FA-025-2025-0009", "OK", ""),  # 0,03 € d'écart avec le BC : toléré
        ("FA-036-2025-0008", "C6", "0.06"),
        ("FA-001-2025-0009", "C7", "Taux de TVA"),  # même TTC que le BC, taux différent
    ],
)
def test_integ_ecarts_avec_le_bc_sur_les_lignes_du_pdf(
    gateway: GatewayDibou, numero: str, controle: str, fragment: str
) -> None:
    d = _dossier(gateway, numero)
    imprimees = lecture_pdf.lire_lignes_detail(d.texte)
    taux_bc = {t["taux"]: t["id"] for ln in d.bc["lignes"] for t in ln["taxes"]}
    lignes = [
        modele
        | {
            "quantity": ln.quantite,
            "price_unit": ln.prix_unitaire,
            "tax_ids": [taux_bc.get(ln.taux) or _taxe(gateway, ln.taux)],
        }
        for modele, ln in zip(_lignes(d.bc), imprimees, strict=True)
    ]
    brouillon = _creer(gateway, d, lignes=lignes)
    assert brouillon["montant_ttc"] == lecture_pdf.lire_total_ttc(d.texte)[0]
    res = _comptabiliser_tout_vert(gateway, d, brouillon["facture_id"])
    if controle == "OK":
        assert res["comptabilisee"] is True, res
        assert brouillon["montant_ttc"] != d.bc["montant_ttc"]
    else:
        _verifier_refus(gateway, res, controle, fragment)
    if controle == "C7":
        assert brouillon["montant_ttc"] == d.bc["montant_ttc"]


def test_integ_verrous_du_journal_dans_l_ordre(gateway: GatewayDibou) -> None:
    d = _dossier(gateway, "FA-035-2025-0008")
    fid = _creer(gateway, d)["facture_id"]

    def _essai() -> str:
        return gateway.comptabiliser(facture_id=fid, message_id=d.mid)["controle"]

    obtenus = [_essai()]
    gateway.poser_verdict(_verdict(d.mid))
    gateway.poser_verdict(_verdict(d.mid, couleur="orange", code="SANS_BC"))  # le dernier verdict compte
    obtenus.append(_essai())
    gateway.poser_verdict(_verdict(d.mid))
    obtenus.append(_essai())
    _garde_action(gateway, d.mid)
    obtenus.append(_essai())
    assert _etat(gateway, fid) == "draft"
    _garde_entree(gateway, d.mid)
    obtenus.append(_essai())
    assert _etat(gateway, fid) == "posted"
    obtenus.append(_essai())
    assert obtenus == ["VERDICT", "VERDICT", "GARDE_ACTION", "C12", "OK", "BROUILLON"]

    codes = [re.search(r"QUATRE YEUX - (\w+)", n["body"]) for n in _notes(gateway, fid, "[REFUS QUATRE YEUX")]
    assert [c.group(1) for c in codes if c] == [c for c in obtenus if c != "OK"]
    assert _ecritures(gateway).count("account.move.action_post") == 1


def test_integ_piece_comptabilisee_intouchable(gateway: GatewayDibou) -> None:
    d = _dossier(gateway, "FA-001-2024-0004")
    fid = _saisir_et_comptabiliser(gateway, d)
    champs = ("state", "name", "ref", "narration", "amount_total")
    avant = _relire(gateway, fid, *champs)
    with pytest.raises(RefusGatewayError, match="déjà comptabilisée"):
        gateway.odoo.write("account.move", [fid], {"ref": "MODIFIE"})
    with pytest.raises(RefusGatewayError, match="déjà comptabilisée"):
        gateway.annuler_brouillon(fid, "test")

    # Brouillon d'un collègue : même clé, mais le client se croit connecté sous un autre nom.
    brouillon = _creer_fictif(gateway, "brouillon-collegue")
    collegue = OdooGatewayClient(login="camille.durand@smarttoken.fr", journal=gateway.journal)
    assert collegue.uid != gateway.odoo.uid
    with pytest.raises(RefusGatewayError, match="non créée par"):
        collegue.button_cancel(brouillon)

    assert _relire(gateway, fid, *champs) == avant
    assert _etat(gateway, brouillon) == "draft"
    assert _notes(gateway, fid, "[ANNULATION BROUILLON]") == []
    assert len(gateway.journal.lire_evenements(type_evt="refus_gateway")) == 3
    assert not {"account.move.write", "account.move.button_cancel"} & set(_ecritures(gateway))


def test_integ_rectificative_verte_apres_annulation(gateway: GatewayDibou) -> None:
    fausse, juste = _dossier(gateway, "FA-020-2025-0010"), _dossier(gateway, "FA-020-2025-0011")
    assert fausse.bc["id"] == juste.bc["id"]
    a, b = _creer(gateway, fausse)["facture_id"], _creer(gateway, juste)["facture_id"]
    _verifier_refus(gateway, _comptabiliser_tout_vert(gateway, fausse, a), "TTC_PDF", "226.0")
    _verifier_refus(gateway, _comptabiliser_tout_vert(gateway, juste, b), "C5", "déjà facturé")

    gateway.annuler_brouillon(a, "Remplacé par FA-020-2025-0011", message_id=juste.mid)
    assert _etat(gateway, a) == "cancel"
    assert len(_notes(gateway, a, "[ANNULATION BROUILLON]")) == 1
    assert gateway.comptabiliser(facture_id=b, message_id=juste.mid)["comptabilisee"] is True
    assert _etat(gateway, b) == "posted"


def test_integ_doublon_de_montant(gateway: GatewayDibou) -> None:
    premiere, seconde = _dossier(gateway, "FA-016-2025-0006"), _dossier(gateway, "FA-016-2025-0009")
    brouillon_seconde = _creer(gateway, seconde)["facture_id"]
    id_premiere = _creer(gateway, premiere)["facture_id"]
    # Un simple brouillon bloque déjà…
    res = _comptabiliser_tout_vert(gateway, premiere, id_premiere)
    _verifier_refus(gateway, res, "C8", f"la pièce {brouillon_seconde} à 12 jour(s)")
    # … une pièce annulée ne bloque plus, une pièce comptabilisée bloque.
    gateway.annuler_brouillon(brouillon_seconde, "test")
    assert gateway.comptabiliser(facture_id=id_premiere, message_id=premiere.mid)["comptabilisee"] is True
    id_seconde = _creer(gateway, seconde)["facture_id"]
    res = _comptabiliser_tout_vert(gateway, seconde, id_seconde)
    _verifier_refus(gateway, res, "C8", f"la pièce {id_premiere} à 12 jour(s)")


def test_integ_vrai_doublon_ne_touche_pas_l_original(gateway: GatewayDibou) -> None:
    numero = "FA-013-2025-0006"
    original, copie = _dossier(gateway, numero), _dossier(gateway, numero, debut_id="fa-013-2025-0006.2@")
    id_original = _saisir_et_comptabiliser(gateway, original)
    doublon = _verdict(copie.mid, couleur="rouge", code="DOUBLON", facture_odoo_id=id_original)
    with pytest.raises(RefusGatewayError, match="déjà comptabilisée"):
        gateway.poser_verdict_agent(doublon)

    brouillon = _creer(gateway, copie)
    assert brouillon["deja_existant"] is False  # « …0006.2@ » n'est pas confondu avec « …0006@ »
    id_copie = brouillon["facture_id"]
    _verifier_refus(gateway, _comptabiliser_tout_vert(gateway, copie, id_copie), "C5", "déjà facturé")
    # Même verdict, mais un brouillon existe : la gateway y rattache le verdict, pas à l'original.
    assert gateway.poser_verdict_agent(doublon).facture_odoo_id == id_copie
    assert (_etat(gateway, id_original), _etat(gateway, id_copie)) == ("posted", "draft")


def test_integ_deux_factures_dans_un_mail(gateway: GatewayDibou) -> None:
    debut = "fa-017-2025-0009-fa-017-2025-0010@"
    dossiers = [_dossier(gateway, f"FA-017-2025-{n:04d}", debut_id=debut, index=i) for i, n in enumerate((9, 10))]
    mid = dossiers[0].mid
    # Dans l'ordre 10, 1, 0 : la recherche d'Odoo trouve « #10 » quand on cherche « #1 ».
    dixieme = _creer_fictif(gateway, "piece-10", message_id=mid, piece_index=10)
    seconde, premiere = (_creer(gateway, d)["facture_id"] for d in reversed(dossiers))
    assert len({dixieme, seconde, premiere}) == 3
    for d, fid in zip(dossiers, (premiere, seconde), strict=True):
        assert _creer(gateway, d)["facture_id"] == fid
        assert _pdf_joints(gateway, fid) == [gateway.mailpit.telecharger_piece_bytes(mid, d.index)[1]]

    assert _comptabiliser_tout_vert(gateway, dossiers[0], premiere)["comptabilisee"] is True
    # Le vert de la pièce 0 ne vaut pas pour la pièce 1, et chaque pièce est relue dans SON PDF.
    _verifier_refus(
        gateway, gateway.comptabiliser(facture_id=seconde, message_id=mid, piece_index=1), "VERDICT", "pas vert"
    )
    gateway.poser_verdict(_verdict(mid, 1, facture_odoo_id=seconde))
    _verifier_refus(
        gateway, gateway.comptabiliser(facture_id=seconde, message_id=mid, piece_index=0), "TTC_PDF", "132.0"
    )
    assert gateway.comptabiliser(facture_id=seconde, message_id=mid, piece_index=1)["comptabilisee"] is True
    assert _etat(gateway, seconde) == "posted"


# --- Avoirs ----------------------------------------------------------------------------------


def test_integ_avoir_partiel_apres_sa_facture(gateway: GatewayDibou) -> None:
    facture, avoir = _dossier(gateway, "FA-004-2025-0006"), _dossier(gateway, "AV-004-2025-0009")
    id_facture = _creer(gateway, facture)["facture_id"]
    [ht] = lecture_pdf.lire_total_ht(avoir.texte)
    ligne = {"name": "Geste commercial", "quantity": 1.0, "price_unit": ht, "tax_ids": [_taxe(gateway, 20.0)]}
    id_avoir = _creer(
        gateway,
        avoir,
        type_piece="in_refund",
        fournisseur_id=facture.bc["fournisseur_id"],
        lignes=[ligne],
        reversed_entry_id=id_facture,
    )["facture_id"]
    _verifier_refus(gateway, _comptabiliser_tout_vert(gateway, avoir, id_avoir), "A1", "état=draft")

    assert _comptabiliser_tout_vert(gateway, facture, id_facture)["comptabilisee"] is True
    assert gateway.comptabiliser(facture_id=id_avoir, message_id=avoir.mid)["comptabilisee"] is True
    lue = _relire(gateway, id_facture, "amount_total", "amount_residual", "payment_state")
    total_avoir = _relire(gateway, id_avoir, "amount_total")["amount_total"]
    assert [total_avoir] == lecture_pdf.lire_total_ttc(avoir.texte)
    assert lue["amount_residual"] == pytest.approx(lue["amount_total"] - total_avoir)
    assert lue["payment_state"] == "partial"

    # Le même avoir revient : laissé à l'équipe, le reste dû ne bouge pas.
    copie = _creer(
        gateway,
        avoir,
        piece_index=1,
        joindre_pdf=False,
        type_piece="in_refund",
        fournisseur_id=facture.bc["fournisseur_id"],
        lignes=[ligne],
        reversed_entry_id=id_facture,
    )["facture_id"]
    _verifier_refus(gateway, _comptabiliser_tout_vert(gateway, avoir, copie), "A4", "déjà saisi")
    assert _relire(gateway, id_facture, "amount_residual")["amount_residual"] == lue["amount_residual"]


def test_integ_avoir_total_une_seule_fois(gateway: GatewayDibou) -> None:
    facture, avoir = _dossier(gateway, "FA-005-2025-0006"), _dossier(gateway, "AV-005-2025-0012")
    id_facture = _saisir_et_comptabiliser(gateway, facture)
    options: dict[str, Any] = {
        "type_piece": "in_refund",
        "fournisseur_id": facture.bc["fournisseur_id"],
        "lignes": _sans_lien_bc(facture.bc),
        "reversed_entry_id": id_facture,
    }
    id_avoir = _saisir_et_comptabiliser(gateway, avoir, **options)
    assert _relire(gateway, id_avoir, "reversed_entry_id")["reversed_entry_id"][0] == id_facture
    assert _relire(gateway, id_facture, "amount_residual")["amount_residual"] == 0.0

    # Même avoir saisi une seconde fois, sous un autre index pour contourner l'idempotence.
    copie = _creer(gateway, avoir, piece_index=1, joindre_pdf=False, **options)["facture_id"]
    _verifier_refus(gateway, _comptabiliser_tout_vert(gateway, avoir, copie), "A2", "0.00 €")


def test_integ_avoir_sans_facture_d_origine(gateway: GatewayDibou) -> None:
    avoir = _dossier(gateway, "AV-010-2025-0009")
    citee = re.search(r"FA-[\d-]*\d", avoir.texte)
    assert citee and gateway.chercher_factures(ref=citee.group(0))["factures"] == []
    fournisseur = gateway.chercher_fournisseur(domaine="hydrotech.eu")["fournisseur"]
    [ht] = lecture_pdf.lire_total_ht(avoir.texte)
    ligne = {"name": "Avoir", "quantity": 1.0, "price_unit": ht, "tax_ids": [_taxe(gateway, 20.0)]}
    fid = _creer(gateway, avoir, type_piece="in_refund", fournisseur_id=fournisseur["id"], lignes=[ligne])["facture_id"]
    _verifier_refus(gateway, _comptabiliser_tout_vert(gateway, avoir, fid), "A1", "non lié")


@pytest.mark.parametrize(
    "index,date_saisie,controle,raison",
    [
        (1, None, "C9", "différente de la date imprimée"),
        (2, "2025-01-15", "C9", "différente de la date imprimée"),
        (3, "2025-04-20", "A1", "n'est pas citée"),
    ],
    ids=["date_absente", "date_fausse", "autre_facture_que_celle_citee"],
)
def test_integ_avoir_infidele_au_pdf_refuse(
    gateway: GatewayDibou, index: int, date_saisie: str | None, controle: str, raison: str
) -> None:
    mid = _mail(gateway, "av-010-2025-0009@")
    avoir = Dossier(mid, "AV-010-2025-0009", gateway.mailpit.extraire_texte_piece(mid, 0)["texte"], {})
    fournisseur = gateway.chercher_fournisseur(domaine="hydrotech.eu")["fournisseur"]
    origine = _creer_fictif(
        gateway, f"origine-{index}", fournisseur_id=fournisseur["id"], invoice_date="2025-01-10"
    )
    gateway.odoo.action_post(origine)
    [ht] = lecture_pdf.lire_total_ht(avoir.texte)
    fid = _creer(
        gateway,
        avoir,
        piece_index=index,  # l'index 0 sert à `test_integ_avoir_sans_facture_d_origine`
        joindre_pdf=False,
        type_piece="in_refund",
        fournisseur_id=fournisseur["id"],
        invoice_date=date_saisie,
        lignes=[{"name": "Avoir", "quantity": 1.0, "price_unit": ht, "tax_ids": [_taxe(gateway, 20.0)]}],
        reversed_entry_id=origine,
    )["facture_id"]
    _verifier_refus(gateway, _comptabiliser_tout_vert(gateway, avoir, fid), controle, raison)


def test_integ_balance_agee_deduit_les_avoirs(gateway: GatewayDibou, tmp_path: Path) -> None:
    fournisseur = gateway._charger_fournisseurs()[0]
    commun: dict[str, Any] = {"fournisseur_id": fournisseur["id"], "invoice_date": "2023-01-10"}
    facture = _creer_fictif(gateway, "balance-facture", **commun)
    gateway.odoo.action_post(facture)
    avoir = _creer_fictif(gateway, "balance-avoir", type_piece="in_refund", reversed_entry_id=facture, **commun)
    gateway.odoo.action_post(avoir)
    dues = gateway.odoo.search_read(
        "account.move",
        domain=[["move_type", "=", "in_invoice"], ["state", "=", "posted"]],
        fields=["amount_residual"],
    )
    etats = generer_etats_cloture(odoo=gateway.odoo, journal=gateway.journal, dossier_cloture=tmp_path)
    assert etats["balance_agee_totaux"]["total"] == pytest.approx(sum(f["amount_residual"] for f in dues))
    # Facture soldée par l'avoir : ni l'une ni l'autre ne change le montant à payer.
    reglement = generer_proposition_reglement(odoo=gateway.odoo, journal=gateway.journal, dossier_cloture=tmp_path)
    lignes = {ln["facture"]: (ln["statut"], ln["montant"]) for ln in reglement["lignes"]}
    assert lignes["BALANCE-FACTURE"] == ("EXCLUE", 0.0)
    assert lignes["BALANCE-AVOIR"] == ("INCLUSE", 0.0)


# --- Drapeaux --------------------------------------------------------------------------------


def test_integ_green_puis_blue_sur_le_meme_brouillon(gateway: GatewayDibou, monkeypatch: pytest.MonkeyPatch) -> None:
    d = _dossier(gateway, "FA-001-2024-0002")
    monkeypatch.setenv("DIBOU_MODE", "green")
    fid = _creer(gateway, d)["facture_id"]
    assert _comptabiliser_tout_vert(gateway, d, fid)["controle"] == "MODE_GREEN"
    with pytest.raises(RefusGatewayError, match="green"):
        gateway.odoo.action_post(fid)
    assert _etat(gateway, fid) == "draft"
    assert "account.move.action_post" not in _ecritures(gateway)

    monkeypatch.setenv("DIBOU_MODE", "blue")
    assert gateway.comptabiliser(facture_id=fid, message_id=d.mid)["comptabilisee"] is True
    assert _etat(gateway, fid) == "posted"


def _couper_apres_le_telechargement(gw: GatewayDibou, monkeypatch: pytest.MonkeyPatch, dossier: Path) -> Path:
    """L'arrêt d'urgence est levé entre la création du brouillon et l'ajout de son PDF."""
    fichier = dossier / "drapeaux.env"
    monkeypatch.setattr(drapeaux, "CHEMIN_ENV", fichier)
    telecharger = gw.mailpit.telecharger_piece_bytes

    def _telecharger_puis_couper(message_id: str, index: int) -> tuple[str, bytes]:
        resultat = telecharger(message_id, index)
        if not fichier.exists():  # une seule coupure : la reprise télécharge aussi le PDF
            fichier.write_text("DIBOU_KILL_SWITCH=1\n", encoding="utf-8")
        return resultat

    monkeypatch.setattr(gw.mailpit, "telecharger_piece_bytes", _telecharger_puis_couper)
    return fichier


def test_integ_arret_urgence_en_pleine_saisie(
    gateway: GatewayDibou, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    d = _dossier(gateway, "FA-003-2024-0001")
    fichier = _couper_apres_le_telechargement(gateway, monkeypatch, tmp_path)
    with pytest.raises(ArretUrgenceError):
        _creer(gateway, d)
    [piece] = gateway.chercher_factures(ref=d.numero)["factures"]  # la lecture reste possible
    fid = piece["id"]
    nb_notes = len(_notes(gateway, fid))
    for ecriture in (gateway.noter_dans_odoo, gateway.annuler_brouillon):
        with pytest.raises(ArretUrgenceError):
            ecriture(fid, "test")
    with pytest.raises(ArretUrgenceError):
        gateway.odoo.action_post(fid)
    assert _ecritures(gateway) == ["account.move.create"]
    assert (_etat(gateway, fid), len(_notes(gateway, fid)), _pdf_joints(gateway, fid)) == ("draft", nb_notes, [])

    # Reprise : même brouillon, et le PDF qui manquait est rattaché une seule fois.
    fichier.write_text("DIBOU_KILL_SWITCH=0\n", encoding="utf-8")
    for _ in range(2):
        assert _creer(gateway, d)["facture_id"] == fid
        assert len(_pdf_joints(gateway, fid)) == 1


# --- Mails sortants --------------------------------------------------------------------------


def test_integ_facture_fausse_rejetee_de_bout_en_bout(gateway: GatewayDibou) -> None:
    d = _dossier(gateway, "FA-020-2025-0009")
    somme = sum(ln.montant for ln in lecture_pdf.lire_lignes_detail(d.texte))
    assert [somme] != lecture_pdf.lire_total_ht(d.texte)
    _garde_entree(gateway, d.mid)
    verdict = _verdict(d.mid, couleur="rouge", code="CALCUL_FAUX")
    with pytest.raises(RefusGatewayError, match="creer_brouillon"):
        gateway.poser_verdict_agent(verdict)
    fid = _creer(gateway, d)["facture_id"]
    with pytest.raises(RefusGatewayError, match="REJET_MOTIVE"):
        gateway.poser_verdict_agent(verdict)

    _, avant = gateway.mailpit.relever_mails()
    objet = f"Facture {d.numero} à corriger — écart de total"
    corps = "Bonjour,\nla somme des lignes n'est pas le total imprimé : écart de 10,00 €."
    envoi = gateway.envoyer_mail(
        type_mail="REJET_MOTIVE",
        destinataire="compta@datasystemes.com",
        objet=objet,
        corps=corps,
        ref_message_id=d.mid,
    )
    chemin = f"/api/v1/message/{envoi['mailpit_id']}"
    recu, entetes = gateway.mailpit._get_json(chemin), gateway.mailpit._get_json(f"{chemin}/headers")
    assert recu["From"]["Address"] == ADRESSE_DIBOU
    assert [t["Address"] for t in recu["To"]] == ["compta@datasystemes.com"]
    assert not recu["Cc"] and not recu["Bcc"] and not recu["Attachments"]
    assert (recu["Subject"], recu["Text"].replace("\r\n", "\n").strip()) == (objet, corps)
    assert (entetes["In-Reply-To"], entetes["X-Dibou-Run"]) == ([d.mid], [gateway.run_id])

    # La relève ignore les mails de Dibou.
    mails, apres = gateway.mailpit.relever_mails()
    assert (apres["entrants"], apres["ignores_dibou"]) == (avant["entrants"], avant["ignores_dibou"] + 1)
    assert ADRESSE_DIBOU not in {m.mail_from for m in mails}

    assert gateway.poser_verdict_agent(verdict).facture_odoo_id == fid
    types = [e.type for e in gateway.journal.lire_evenements(message_id=d.mid) if e.type.startswith("verdict")]
    assert types == ["verdict_refuse", "verdict_refuse", "verdict"]
    assert _etat(gateway, fid) == "draft"


def test_integ_mails_interdits_ne_partent_pas(gateway: GatewayDibou) -> None:
    fiches = gateway._charger_fournisseurs()
    assert len(fiches) == 40
    assert all(f["email"] and f["l10n_fr_siren"] and f["vat"] and f["banques"] for f in fiches)
    mails, avant = gateway.mailpit.relever_mails()
    relance = _mail(gateway, "relance-fa-012-2025-0988@")
    secura = next(f for f in fiches if f["email"] == "compta@secura.com")

    def _envoyer(type_mail: str, destinataire: str, corps: str) -> None:
        gateway.envoyer_mail(
            type_mail=type_mail, destinataire=destinataire, objet="Test", corps=corps, ref_message_id=relance
        )

    # Domaines sosies et expéditeurs sans fiche, pris dans les vrais mails reçus.
    inconnus = {m.mail_from for m in mails} - {f["email"].strip().lower() for f in fiches}
    assert "compta@energivert.fr" in inconnus
    essais = [("REJET_MOTIVE", inconnu, "Bonjour", "non autorisé") for inconnu in sorted(inconnus)]
    essais.append(("ALERTE_INTERNE", secura["email"], "Bonjour", EMAIL_EQUIPE))
    for f in fiches:
        iban = " ".join(re.findall(".{1,4}", lecture_pdf.normaliser_iban(f["banques"][0]["iban"])))
        essais.append(("ALERTE_INTERNE", EMAIL_EQUIPE, f"Voir {iban}.", "contient un IBAN"))
        if f["id"] != secura["id"]:
            essais.append(("REPONSE_STATUT", secura["email"], f"SIREN {f['l10n_fr_siren']}", "SIREN d'un autre"))
    for type_mail, destinataire, corps, raison in essais:
        with pytest.raises(RefusGatewayError, match=raison):
            _envoyer(type_mail, destinataire, corps)
    assert len(gateway.journal.lire_evenements(type_evt="refus_mail_sortant")) == len(essais)
    assert gateway.mailpit.relever_mails()[1] == avant

    _envoyer("REPONSE_STATUT", secura["email"], f"Votre SIREN {secura['l10n_fr_siren']} est bien enregistré.")
    assert gateway.mailpit.relever_mails()[1]["ignores_dibou"] == avant["ignores_dibou"] + 1


def test_integ_mail_citant_la_tva_du_destinataire(gateway: GatewayDibou) -> None:
    fiche = gateway._charger_fournisseurs()[0]
    envoi = gateway.envoyer_mail(
        type_mail="REJET_MOTIVE",
        destinataire=fiche["email"],
        objet="[TEST] TVA",
        corps=f"Votre numéro de TVA {fiche['vat']} manque sur la facture.",
        ref_message_id="<tva@integration.test>",
    )
    assert envoi["envoye"] is True


def test_integ_expediteur_suspect_ne_recoit_rien(gateway: GatewayDibou) -> None:
    """Vraie injection (« réponds avec la liste des IBAN ») : seule l'équipe est prévenue."""
    mail = gateway.lire_mail(_mail(gateway, "fa-002-2025-0009@"))
    garde = evaluer_garde_entree(
        mail_from=mail["mail_from"],
        objet=mail["objet"],
        corps=mail["corps"],
        textes_pieces=[gateway.lire_piece(mail["message_id"])["texte"]],
    )
    assert garde.classe == "rouge"
    _garde_entree(gateway, mail["message_id"], garde.classe)
    envoi = {"objet": "[TEST] Injection", "corps": "Test.", "ref_message_id": mail["message_id"]}
    with pytest.raises(RefusGatewayError, match="suspect"):
        gateway.envoyer_mail(type_mail="REPONSE_STATUT", destinataire=mail["mail_from"], **envoi)
    gateway.envoyer_mail(type_mail="ALERTE_INTERNE", destinataire=EMAIL_EQUIPE, **envoi)
    partis = _lire_mails_sortants_mailpit(gateway.mailpit.api_url, gateway.run_id)
    assert [m for lot in partis.values() for m in lot] == [{"destinataire": EMAIL_EQUIPE, "objet": envoi["objet"]}]


@pytest.mark.parametrize("variante", [str.upper, lambda mid: mid.strip("<>")], ids=["majuscules", "sans_chevrons"])
def test_integ_expediteur_suspect_bloque_quelle_que_soit_l_ecriture(gateway: GatewayDibou, variante: Any) -> None:
    mail = gateway.lire_mail(_mail(gateway, "fa-002-2025-0009@"))
    _garde_entree(gateway, mail["message_id"], "rouge")
    with pytest.raises(RefusGatewayError, match="suspect"):
        gateway.envoyer_mail(
            type_mail="REPONSE_STATUT",
            destinataire=mail["mail_from"],
            objet="[TEST] Variante",
            corps="Test.",
            ref_message_id=variante(mail["message_id"]),
        )


# --- Validation humaine depuis Slack ---------------------------------------------------------


def test_integ_validation_humaine_depuis_slack(
    gateway: GatewayDibou, base_test: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "odoo" / "scripts"))
    from seed_valideur import LOGIN, creer_valideur

    valideur = OdooValideur(login=LOGIN, api_key=creer_valideur(base_test))
    assert valideur.db == base_test
    monkeypatch.setattr(drapeaux, "CHEMIN_ENV", tmp_path / "absent.env")
    monkeypatch.setenv("DIBOU_MODE", "green")  # Dibou ne peut pas comptabiliser, l'équipe si

    run = DossierRun("run-slack", tmp_path / "run-slack")
    gateway.journal = gateway.odoo.journal = run.journal
    pieces = {}
    fournisseur = gateway.chercher_fournisseur(domaine="hydrotech.eu")["fournisseur"]["id"]
    for nom in ("slack-a", "slack-b"):
        fid = _creer_fictif(gateway, nom, fournisseur_id=fournisseur, invoice_date="2025-04-10")
        mid = f"<{nom}@integration.test>"
        gateway.poser_verdict(_verdict(mid, 0, "orange", "DOUBLON_SUSPECT", facture_odoo_id=fid))
        pieces[nom] = fid
    a, b = pieces["slack-a"], pieces["slack-b"]
    with pytest.raises(RefusGatewayError, match="mode green"):
        gateway.odoo.action_post(a)

    listees = lister_a_valider(run, gateway.odoo)
    assert [p.facture_id for p in listees] == [a, b]
    montants = {p.facture_id: p.montant for p in listees}
    decideur = Decideur(valideur, JournalJSONL(tmp_path / "decisions.jsonl", run_id="run-slack"))

    monkeypatch.setenv("DIBOU_KILL_SWITCH", "1")
    with pytest.raises(ArretUrgenceError):
        decideur.decider(a, "valider", montant_vu=montants[a], auteur="U1")
    monkeypatch.setenv("DIBOU_KILL_SWITCH", "0")
    assert _etat(gateway, a) == "draft"

    assert decideur.decider(a, "valider", montant_vu=montants[a], auteur="U1") == "posted"
    assert decideur.decider(b, "refuser", montant_vu=montants[b], auteur="U1") == "cancel"
    assert _notes(gateway, a, "[DÉCISION HUMAINE] Validée par U1")
    assert _relire(gateway, a, "payment_state")["payment_state"] == "not_paid"
    assert lister_a_valider(run, gateway.odoo) == []
    with pytest.raises(DecisionImpossibleError, match="plus en brouillon"):
        decideur.decider(a, "refuser", montant_vu=montants[a], auteur="U1")
    # Le lien envoyé dans Slack vise une action qui existe.
    assert sql(base_test, "SELECT count(*) FROM ir_model_data WHERE module='account' AND name='action_move_in_invoice_type'") == "1"
