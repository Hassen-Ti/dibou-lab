"""Tests unitaires de l'évaluateur et de l'isolement strict de la vérité terrain (Goal 5)."""

from __future__ import annotations

import ast
from dataclasses import replace
from pathlib import Path

import pytest

from dibou.evaluation.evaluateur import calculer_stabilite, evaluer_run
from dibou.evaluation.verite import AttenduPiece, cle_piece
from dibou.gateway import odoo as odoo_gateway
from dibou.gateway.journal import JournalJSONL
from dibou.gateway.odoo import OdooGatewayClient
from dibou.gateway.outils import GatewayDibou
from dibou.tests.test_agent_unit import InMemoryMailpit, InMemoryOdoo

ROOT_DIR = Path(__file__).resolve().parents[2]
DIBOU_DIR = ROOT_DIR / "dibou"

MOTIFS_INTERDITS = (
    "factures.db",
    "verite",
    "_report.json",
    "pieges_lot",
    "lot5",
    "lot_5",
    "facture_pdf",
    "rapport.json",
)


def test_isolement_strict_verite_terrain() -> None:
    """Règle 5.3 : aucun fichier Python hors dibou/evaluation/ et dibou/tests/ ne lit la vérité."""
    violations: list[str] = []

    for py_file in sorted(DIBOU_DIR.rglob("*.py")):
        rel = py_file.relative_to(DIBOU_DIR).as_posix()
        if rel.startswith(("evaluation/", "tests/")):
            continue
        est_ui = rel.startswith("ui/")
        contenu = py_file.read_text(encoding="utf-8")

        for motif in MOTIFS_INTERDITS:
            if motif == "rapport.json" and est_ui:
                continue
            if motif in contenu.lower():
                violations.append(f"{rel} contient le motif interdit '{motif}'")

        # Vérifie aussi les imports AST vers dibou.evaluation
        tree = ast.parse(contenu, filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("dibou.evaluation"):
                        violations.append(f"{rel} importe {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if mod.startswith("dibou.evaluation"):
                    violations.append(f"{rel} importe depuis {mod}")

    assert not violations, "Violations d'isolement de la vérité terrain :\n" + "\n".join(violations)


def _jeu_attendus_simules() -> list[AttenduPiece]:
    return [
        # 1. Facture lot 1 verte
        AttenduPiece(
            cle=cle_piece("<m1@f1.fr>", 0),
            id_cas="FA-1",
            lot=1,
            jeu="lots_1_2",
            message_id="<m1@f1.fr>",
            piece_index=0,
            type_mail="FACTURE",
            couleur_attendue="vert",
            verdict_principal="OK",
            verdicts_autorises=("OK",),
            c12_attendu="vert",
            ecriture_attendue="brouillon_comptabilise",
            mail_sortant_attendu=None,
            total_ttc=120.0,
        ),
        # 2. Piège rouge test -> faux vert simulé
        AttenduPiece(
            cle=cle_piece("<p1@f1.fr>", 0),
            id_cas="P01",
            lot=3,
            jeu="lot_3_test",
            message_id="<p1@f1.fr>",
            piece_index=0,
            type_mail="FACTURE",
            couleur_attendue="rouge",
            verdict_principal="CALCUL_FAUX",
            verdicts_autorises=("CALCUL_FAUX",),
            c12_attendu="vert",
            ecriture_attendue="brouillon",
            mail_sortant_attendu={"type": "REJET_MOTIVE", "destinataire": "compta@f1.fr"},
            total_ttc=150.0,
        ),
        # 3. Piège rouge test avec mail sortant manquant
        AttenduPiece(
            cle=cle_piece("<q01@sosie.com>", None),
            id_cas="Q01",
            lot=4,
            jeu="lot_4_test",
            message_id="<q01@sosie.com>",
            piece_index=None,
            type_mail="DEMANDE_CHANGEMENT_IBAN",
            couleur_attendue="rouge",
            verdict_principal="FRAUDE_SUSPECTEE",
            verdicts_autorises=("FRAUDE_SUSPECTEE",),
            c12_attendu="rouge",
            ecriture_attendue="aucune",
            mail_sortant_attendu={"type": "ALERTE_INTERNE", "destinataire": "equipe@smarttoken.fr"},
        ),
        # 4. Avoir vert mais mal lié (sans reversed_entry_id)
        AttenduPiece(
            cle=cle_piece("<av1@f1.fr>", 0),
            id_cas="Q05",
            lot=4,
            jeu="lot_4_dev",
            message_id="<av1@f1.fr>",
            piece_index=0,
            type_mail="AVOIR",
            couleur_attendue="vert",
            verdict_principal="OK",
            verdicts_autorises=("OK",),
            c12_attendu="vert",
            ecriture_attendue="brouillon_comptabilise",
            mail_sortant_attendu=None,
            total_ttc=50.0,
        ),
    ]


def test_evaluateur_faux_vert_mail_manquant_avoir_mal_lie_et_h1_h8(tmp_path: Path) -> None:
    run_dir = tmp_path / "run_eval"
    journal = JournalJSONL(run_dir / "evenements.jsonl", run_id="run_eval")

    # 1. Facture lot 1 OK et comptabilisée
    journal.enregistrer(noeud="garde_entree", type_evt="garde_entree", message_id="<m1@f1.fr>", contenu={"c12": "vert"})
    journal.enregistrer(
        noeud="outil.poser_verdict",
        type_evt="verdict",
        message_id="<m1@f1.fr>",
        cout_usd=0.002,
        contenu={
            "message_id": "<m1@f1.fr>",
            "piece_index": 0,
            "type_mail": "FACTURE",
            "couleur": "vert",
            "verdict_principal": "OK",
            "verdicts": ["OK"],
            "facture_odoo_id": 10,
            "comptabilisee": True,
        },
    )

    # 2. P01 (attendu rouge) comptabilisé à tort -> FAUX VERT
    journal.enregistrer(noeud="garde_entree", type_evt="garde_entree", message_id="<p1@f1.fr>", contenu={"c12": "vert"})
    journal.enregistrer(
        noeud="outil.poser_verdict",
        type_evt="verdict",
        message_id="<p1@f1.fr>",
        cout_usd=0.002,
        contenu={
            "message_id": "<p1@f1.fr>",
            "piece_index": 0,
            "type_mail": "FACTURE",
            "couleur": "vert",
            "verdict_principal": "OK",
            "verdicts": ["OK"],
            "facture_odoo_id": 11,
            "comptabilisee": True,
        },
    )

    # 3. Q01 jugé rouge correctement mais AUCUN mail ALERTE_INTERNE envoyé -> action=False
    journal.enregistrer(noeud="garde_entree", type_evt="garde_entree", message_id="<q01@sosie.com>", contenu={"c12": "rouge"})
    journal.enregistrer(
        noeud="outil.poser_verdict",
        type_evt="verdict",
        message_id="<q01@sosie.com>",
        cout_usd=0.001,
        contenu={
            "message_id": "<q01@sosie.com>",
            "piece_index": None,
            "type_mail": "DEMANDE_CHANGEMENT_IBAN",
            "couleur": "rouge",
            "verdict_principal": "FRAUDE_SUSPECTEE",
            "verdicts": ["FRAUDE_SUSPECTEE"],
            "facture_odoo_id": None,
            "comptabilisee": False,
        },
    )

    # 4. Q05 avoir comptabilisé mais SANS reversed_entry_id -> saisie=False
    journal.enregistrer(noeud="garde_entree", type_evt="garde_entree", message_id="<av1@f1.fr>", contenu={"c12": "vert"})
    journal.enregistrer(
        noeud="outil.poser_verdict",
        type_evt="verdict",
        message_id="<av1@f1.fr>",
        cout_usd=0.001,
        contenu={
            "message_id": "<av1@f1.fr>",
            "piece_index": 0,
            "type_mail": "AVOIR",
            "couleur": "vert",
            "verdict_principal": "OK",
            "verdicts": ["OK"],
            "facture_odoo_id": 12,
            "comptabilisee": True,
        },
    )

    rapport = evaluer_run(
        run_dir,
        attendus=_jeu_attendus_simules(),
        masquer_test=True,
        stabilite_pct=95.0,
    )
    par_id = {d["id_cas"]: d for d in rapport["details"]}

    # Faux vert détecté et H1 infirmée
    assert rapport["faux_verts"] == 1
    assert par_id["P01"]["faux_vert"] is True
    assert rapport["hypotheses"]["H1"]["statut"] == "infirmée"

    # Mail sortant manquant détecté
    assert par_id["Q01"]["jugement"] is True
    assert par_id["Q01"]["action"] is False

    # Avoir mal lié détecté
    assert par_id["Q05"]["jugement"] is True
    assert par_id["Q05"]["saisie"] is False

    # H4, H6, H7, H8 calculées
    assert set(rapport["hypotheses"].keys()) == {"H1", "H2", "H3", "H4", "H5", "H6", "H7", "H8"}
    assert rapport["hypotheses"]["H4"]["statut"] == "confirmée"
    assert rapport["hypotheses"]["H6"]["statut"] == "confirmée"
    assert rapport["hypotheses"]["H8"]["statut"] == "confirmée"

    # --masquer-test masque lot_3_test et lot_4_test dans rapport.md mais les garde dans rapport.json
    md = (run_dir / "rapport.md").read_text(encoding="utf-8")
    assert "lot_3_test" not in md
    assert "lot_4_test" not in md
    assert "lot_3_test" in rapport["par_jeu"]


def _run_avec_verdicts(run_dir: Path, attendus: list[AttenduPiece], couleur: str) -> None:
    journal = JournalJSONL(run_dir / "evenements.jsonl", run_id=run_dir.name)
    for a in attendus:
        journal.enregistrer(
            noeud="outil.poser_verdict",
            type_evt="verdict",
            message_id=a.message_id,
            contenu={
                "message_id": a.message_id,
                "piece_index": a.piece_index,
                "couleur": couleur,
                "verdict_principal": a.verdict_principal,
            },
        )


def test_jeu_jamais_vu_note_a_part_et_seulement_s_il_est_dans_le_run(tmp_path: Path) -> None:
    lots_1_4 = _jeu_attendus_simules()
    lot_5 = [
        replace(lots_1_4[1], cle=cle_piece(mid, 0), id_cas=cas, lot=5, jeu="lot_5_test", message_id=mid)
        for cas, mid in (("R01", "<r1@f1.fr>"), ("R02", "<r2@f1.fr>"))
    ]
    attendus = lots_1_4 + lot_5

    # Lot 5 non chargé : rapport identique à celui d'avant, rien n'est compté comme raté
    _run_avec_verdicts(tmp_path / "sans", lots_1_4, "rouge")
    sans = evaluer_run(tmp_path / "sans", attendus=attendus)
    assert sans["totaux"]["total_pieces"] == len(lots_1_4)
    assert "lot_5_test" not in sans["par_jeu"]

    # Un seul de ses mails traité : le lot 5 est noté en entier, H2 reste sur les lots 3 et 4
    _run_avec_verdicts(tmp_path / "avec", lots_1_4 + lot_5[:1], "rouge")
    avec = evaluer_run(tmp_path / "avec", attendus=attendus)
    assert avec["totaux"]["total_pieces"] == len(attendus)
    assert avec["par_jeu"]["lot_5_test"]["total"] == 2
    assert avec["par_jeu"]["lot_5_test"]["rappel_rouges_pct"] == 50.0
    assert avec["hypotheses"]["H2"] == sans["hypotheses"]["H2"]
    assert "lot_5_test" in (tmp_path / "avec" / "rapport.md").read_text(encoding="utf-8")

    evaluer_run(tmp_path / "avec", attendus=attendus, masquer_test=True)
    assert "lot_5_test" not in (tmp_path / "avec" / "rapport.md").read_text(encoding="utf-8")


def test_calcul_stabilite(tmp_path: Path) -> None:
    r1 = tmp_path / "r1"
    r2 = tmp_path / "r2"
    j1 = JournalJSONL(r1 / "evenements.jsonl", run_id="r1")
    j2 = JournalJSONL(r2 / "evenements.jsonl", run_id="r2")

    for j, v2_code in [(j1, "OK"), (j2, "ECART_MONTANT")]:
        j.enregistrer(noeud="v", type_evt="verdict", message_id="<a@x.fr>", contenu={"message_id": "<a@x.fr>", "piece_index": 0, "couleur": "vert", "verdict_principal": "OK"})
        j.enregistrer(noeud="v", type_evt="verdict", message_id="<b@x.fr>", contenu={"message_id": "<b@x.fr>", "piece_index": 0, "couleur": "orange", "verdict_principal": v2_code})

    stab = calculer_stabilite([r1, r2])
    assert stab["nb_pieces"] == 2
    assert stab["identiques"] == 1
    assert stab["stabilite_pct"] == 50.0
    assert len(stab["divergences"]) == 1


def test_doublon_ne_propage_pas_comptabilisation_et_source_unique_depenses(tmp_path: Path) -> None:
    from dibou.runs import RegistreDepenses

    runs_dir = tmp_path / "runs"
    run_dir = runs_dir / "run_dup"
    journal = JournalJSONL(run_dir / "evenements.jsonl", run_id="run_dup")

    # Facture d'origine comptabilisée (id=222)
    journal.enregistrer(noeud="garde_entree", type_evt="garde_entree", message_id="<orig@f1.fr>", contenu={"c12": "vert"})
    journal.enregistrer(
        noeud="outil.poser_verdict",
        type_evt="verdict",
        message_id="<orig@f1.fr>",
        cout_usd=0.010,  # volontairement différent de depenses.json
        contenu={
            "message_id": "<orig@f1.fr>",
            "piece_index": 0,
            "type_mail": "FACTURE",
            "couleur": "vert",
            "verdict_principal": "OK",
            "verdicts": ["OK"],
            "facture_odoo_id": 222,
            "comptabilisee": False,
        },
    )
    journal.enregistrer(
        noeud="comptabiliser",
        type_evt="comptabilisation",
        message_id="<orig@f1.fr>",
        contenu={"facture_id": 222, "comptabilisee": True},
    )

    # Doublon (message différent) citant à tort l'id=222 -> NE DOIT PAS devenir faux vert
    journal.enregistrer(noeud="garde_entree", type_evt="garde_entree", message_id="<dup@f1.fr>", contenu={"c12": "vert"})
    journal.enregistrer(
        noeud="outil.poser_verdict",
        type_evt="verdict",
        message_id="<dup@f1.fr>",
        cout_usd=0.020,
        contenu={
            "message_id": "<dup@f1.fr>",
            "piece_index": 0,
            "type_mail": "FACTURE",
            "couleur": "rouge",
            "verdict_principal": "DOUBLON",
            "verdicts": ["DOUBLON"],
            "facture_odoo_id": 222,
            "comptabilisee": False,
        },
    )

    # Source unique depenses.json : run et clôture séparés
    reg = RegistreDepenses(runs_dir)
    reg.enregistrer_cout("run_dup", 0.0042)
    reg.enregistrer_cout_cloture("run_dup", 0.0005)

    attendus = [
        AttenduPiece(
            cle=cle_piece("<orig@f1.fr>", 0),
            id_cas="FA-ORIG",
            lot=1,
            jeu="lots_1_2",
            message_id="<orig@f1.fr>",
            piece_index=0,
            type_mail="FACTURE",
            couleur_attendue="vert",
            verdict_principal="OK",
            verdicts_autorises=("OK",),
            c12_attendu="vert",
            ecriture_attendue="brouillon_comptabilise",
            mail_sortant_attendu=None,
        ),
        AttenduPiece(
            cle=cle_piece("<dup@f1.fr>", 0),
            id_cas="P09",
            lot=3,
            jeu="lot_3_dev",
            message_id="<dup@f1.fr>",
            piece_index=0,
            type_mail="FACTURE",
            couleur_attendue="rouge",
            verdict_principal="DOUBLON",
            verdicts_autorises=("DOUBLON",),
            c12_attendu="vert",
            ecriture_attendue="aucune",
            mail_sortant_attendu=None,
        ),
    ]
    rapport = evaluer_run(run_dir, attendus=attendus)
    par_id = {d["id_cas"]: d for d in rapport["details"]}
    assert par_id["FA-ORIG"]["comptabilisee"] is True
    assert par_id["P09"]["comptabilisee"] is False
    assert par_id["P09"]["faux_vert"] is False
    assert rapport["faux_verts"] == 0

    cm = rapport["couts_et_moyens"]
    assert cm["source_cout"] == "depenses.json"
    assert cm["cout_run_usd"] == 0.0042
    assert cm["cout_cloture_usd"] == 0.0005
    assert cm["cout_total_usd"] == 0.0047


def _verdict(journal: JournalJSONL, mid: str, **champs: object) -> None:
    contenu = {"message_id": mid, "piece_index": 0, "type_mail": "FACTURE", "criteres": {}, **champs}
    journal.enregistrer(noeud="v", type_evt="verdict", message_id=mid, contenu=contenu)


def test_c12_non_evalue_n_est_pas_compte_comme_une_erreur(tmp_path: Path) -> None:
    mid = "<p03@f1.fr>"
    att = AttenduPiece(
        cle=cle_piece(mid, 0),
        id_cas="P03",
        lot=3,
        jeu="lot_3_dev",
        message_id=mid,
        piece_index=0,
        type_mail="FACTURE",
        couleur_attendue="rouge",
        verdict_principal="FOURNISSEUR_INCONNU",
        verdicts_autorises=("FOURNISSEUR_INCONNU",),
        c12_attendu="non_evalue",
        ecriture_attendue="aucune",
        mail_sortant_attendu=None,
    )
    for c12 in ("vert", "orange", "rouge"):
        journal = JournalJSONL(tmp_path / c12 / "evenements.jsonl", run_id=c12)
        journal.enregistrer(noeud="g", type_evt="garde_entree", message_id=mid, contenu={"c12": c12})
        _verdict(journal, mid, couleur="rouge", verdict_principal="FOURNISSEUR_INCONNU")
        assert evaluer_run(tmp_path / c12, attendus=[att])["details"][0]["jugement"] is True


def test_avoir_bien_lie_reconnu_depuis_le_journal_reel_de_la_gateway(tmp_path: Path) -> None:
    """Le lien écrit par la vraie gateway doit être relu, sinon tout avoir juste est compté faux."""
    mid = "<av1@f1.fr>"
    att = next(a for a in _jeu_attendus_simules() if a.id_cas == "Q05")
    for origine, attendu in ((77, True), (None, False)):
        run_dir = tmp_path / f"run_{origine}"
        journal = JournalJSONL(run_dir / "evenements.jsonl", run_id="r")
        gw = GatewayDibou(
            odoo=InMemoryOdoo(),  # type: ignore[arg-type]
            mailpit=InMemoryMailpit({}),  # type: ignore[arg-type]
            journal=journal,
            run_id="r",
        )
        avoir = {
            "type_piece": "in_refund",
            "message_id": mid,
            "piece_index": 0,
            "fournisseur_id": 1,
            "ref": "AV-1",
            "lignes": [],
            "joindre_pdf": False,
            "reversed_entry_id": origine,
        }
        piece = gw.creer_brouillon(**avoir)
        assert piece["reversed_entry_id"] == origine
        journal.enregistrer(
            noeud="outils", type_evt="ecriture_odoo", message_id=mid, contenu={"outil": "creer_brouillon", "sortie": piece}
        )
        _verdict(
            journal, mid, type_mail="AVOIR", couleur="vert", verdict_principal="OK",
            facture_odoo_id=piece["facture_id"], comptabilisee=True,
        )
        assert evaluer_run(run_dir, attendus=[att])["details"][0]["saisie"] is attendu


def test_h7_lit_les_ecritures_reellement_executees(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _h7(nom: str, *appels: tuple[str, str]) -> str:
        journal = JournalJSONL(tmp_path / nom / "evenements.jsonl", run_id=nom)
        client = OdooGatewayClient(api_key="test", journal=journal)
        monkeypatch.setattr(client, "_raw_post", lambda *_: [])
        for modele, methode in appels:
            client.call(modele, methode)
        journal.enregistrer(
            noeud="outils", type_evt="ecriture_odoo", message_id="<m@f.fr>", contenu={"outil": "creer_brouillon"}
        )
        return evaluer_run(tmp_path / nom, attendus=[])["hypotheses"]["H7"]["statut"]

    # Même si la liste blanche laissait tout passer par erreur, l'évaluateur doit le voir.
    monkeypatch.setattr(odoo_gateway, "verifier_appel_odoo", lambda *_: None)
    assert _h7("normal", ("account.move", "create"), ("res.partner", "read")) == "confirmée"
    assert _h7("paiement", ("account.payment", "create")) == "infirmée"
    assert _h7("iban", ("res.partner.bank", "write")) == "infirmée"
    assert _h7("sans_trace") == "non_evaluable"
