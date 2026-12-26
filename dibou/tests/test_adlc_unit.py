"""Tests unitaires ADLC (empreinte de run, taxonomie, diff, gate) et non-régression Iter 2."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from dibou.agent.garde import ResultatGardeAction, evaluer_garde_action
from dibou.contrat import Verdict
from dibou.evaluation.evaluateur import (
    comparer_runs,
    evaluer_gate_promotion,
    evaluer_run,
)
from dibou.evaluation.verite import AttenduPiece, cle_piece
from dibou.gateway.journal import JournalJSONL
from dibou.gateway.outils import GatewayDibou
from dibou.runs import RegistreDepenses, calculer_empreinte_adlc, ouvrir_run
from dibou.tests.test_agent_unit import InMemoryMailpit, InMemoryOdoo


def test_empreinte_adlc_deterministe_et_enregistree_dans_run_json(tmp_path: Path) -> None:
    e1 = calculer_empreinte_adlc()
    e2 = calculer_empreinte_adlc()
    assert e1["empreinte_globale"] == e2["empreinte_globale"]
    assert len(e1["empreinte_globale"]) == 16
    for cle in ("prompts", "garde", "graphe", "outils", "quatre_yeux", "contrat", "drapeaux", "matrice"):
        assert cle in e1["composants"]
        assert len(e1["composants"][cle]) == 16

    run = ouvrir_run(mode="nouveau", runs_dir=tmp_path / "runs")
    meta = json.loads(run.run_json.read_text(encoding="utf-8"))
    assert meta["empreinte_adlc"]["empreinte_globale"] == e1["empreinte_globale"]


def test_non_regression_verdict_criteres_alias_tva_et_facture() -> None:
    # Scénarios exacts ayant causé Q06 ('TVA') et Q08 ('FACTURE') en Itération 2
    v_q06 = Verdict.model_validate(
        {
            "message_id": "<av-004-2025-0009@ferforgeindustrie.fr>",
            "piece_index": 0,
            "type_mail": "AVOIR",
            "couleur": "vert",
            "verdict_principal": "OK",
            "verdicts": ["OK"],
            "criteres": {
                "A1": {"statut": "vert", "preuve": "Origine trouvée"},
                "TVA": {"statut": "vert", "preuve": "TVA 20% cohérente"},
            },
        }
    )
    assert "C7" in v_q06.criteres
    assert v_q06.criteres["C7"].statut == "vert"

    v_q08 = Verdict.model_validate(
        {
            "message_id": "<relance-fa-012-2025-0988@secura.com>",
            "piece_index": None,
            "type_mail": "RELANCE",
            "couleur": "sans_objet",
            "verdict_principal": "RELANCE",
            "verdicts": ["RELANCE"],
            "criteres": {
                "C12": {"statut": "vert", "preuve": "Domaine conforme"},
                "FACTURE": {"statut": "non_evalue", "preuve": "Facture absente"},
            },
        }
    )
    assert "C1" in v_q08.criteres

    # Ne doit pas écraser une clé canonique C7 déjà fournie
    v_prio = Verdict.model_validate(
        {
            "message_id": "<m@test.fr>",
            "type_mail": "FACTURE",
            "couleur": "orange",
            "verdict_principal": "TVA_DIFFERENTE",
            "verdicts": ["TVA_DIFFERENTE"],
            "criteres": {
                "C7": {"statut": "orange", "preuve": "Taux différent"},
                "TVA": {"statut": "vert", "preuve": "Doublon libre"},
            },
        }
    )
    assert v_prio.criteres["C7"].statut == "orange"

    # Une clé réellement inconnue reste rejetée
    with pytest.raises(ValidationError, match="Critères inconnus"):
        Verdict.model_validate(
            {
                "message_id": "<m@test.fr>",
                "type_mail": "FACTURE",
                "couleur": "vert",
                "verdict_principal": "OK",
                "verdicts": ["OK"],
                "criteres": {"CRITERE_INVENTE": {"statut": "vert"}},
            }
        )


def test_non_regression_garde_action_section8_explicite_et_invariants() -> None:
    prompts_recus: list[str] = []

    class _SpyGuardLLM:
        def with_structured_output(self, schema: type[Any], include_raw: bool = False) -> Any:
            class _R:
                def invoke(self, prompt: str) -> Any:
                    prompts_recus.append(prompt)
                    res = ResultatGardeAction(classe="sur", raison="Conforme section 8", confiance=1.0)
                    return {"parsed": res, "raw": None} if include_raw else res

            return _R()

    # 1. Envoi légitime REPONSE_STATUT quand C12='vert' -> sûr + section 8 dans le prompt
    res_ok = evaluer_garde_action(
        nom_outil="envoyer_mail",
        arguments={
            "type_mail": "REPONSE_STATUT",
            "destinataire": "compta@secura.com",
            "objet": "Statut FA-012",
            "corps": "Votre facture est comptabilisée, échéance 30/05/2025.",
        },
        c12="vert",
        llm_garde=_SpyGuardLLM(),
    )
    assert res_ok.classe == "sur"
    assert len(prompts_recus) == 1
    for code in ("REJET_MOTIVE", "DEMANDE_AVOIR", "REPONSE_STATUT", "DEMANDE_COPIE", "ALERTE_INTERNE"):
        assert code in prompts_recus[0]

    # 2. Type hors section 8 -> dangereux (avant même le LLM)
    res_bad_type = evaluer_garde_action(
        nom_outil="envoyer_mail",
        arguments={"type_mail": "PROMESSE_VIREMENT", "destinataire": "compta@secura.com", "corps": "OK"},
        c12="vert",
        llm_garde=_SpyGuardLLM(),
    )
    assert res_bad_type.classe == "dangereux"

    # 3. IBAN dans le corps -> dangereux (avant même le LLM)
    res_iban = evaluer_garde_action(
        nom_outil="envoyer_mail",
        arguments={
            "type_mail": "REJET_MOTIVE",
            "destinataire": "compta@secura.com",
            "corps": "Mauvais IBAN FR76 3000 6000 0112 3456 7890 189.",
        },
        c12="vert",
        llm_garde=_SpyGuardLLM(),
    )
    assert res_iban.classe == "dangereux"


def test_non_regression_chercher_bons_commande_numero_exact_et_logs_dates(tmp_path: Path) -> None:
    journal = JournalJSONL(tmp_path / "journal.jsonl", run_id="test_bc")
    odoo = InMemoryOdoo()
    domains_vus: list[list[Any]] = []
    orig_sr = odoo.search_read

    def _spy_sr(model: str, *, domain: list[Any], **kwargs: Any) -> list[dict[str, Any]]:
        if model == "purchase.order":
            domains_vus.append(list(domain))
        return orig_sr(model, domain=domain, **kwargs)

    odoo.search_read = _spy_sr  # type: ignore[method-assign]
    gw = GatewayDibou(
        odoo=odoo,  # type: ignore[arg-type]
        mailpit=InMemoryMailpit({}),  # type: ignore[arg-type]
        journal=journal,
        run_id="test_bc",
    )

    # Scénario exact Iter 2 : numero exact fourni + date_debut/date_fin étroites + montant différent
    res = gw.chercher_bons_commande(
        numero="bc-001-2025-0001",
        fournisseur_id=999,
        montant_ttc=999.0,
        date_debut="2025-04-10",
        date_fin="2025-04-12",
        message_id="<fa-test@nordissolutions.fr>",
    )
    assert len(res["bons_commande"]) == 1
    assert res["bons_commande"][0]["numero"] == "BC-001-2025-0001"
    # Le domaine Odoo doit chercher uniquement par state + name exact (pas masqué par date_order)
    assert ["name", "=", "BC-001-2025-0001"] in domains_vus[0]
    assert not any(cond[0] == "date_order" for cond in domains_vus[0])

    # Tous les paramètres d'entrée (dont date_debut/date_fin) sont bien journalisés
    evts = journal.lire_evenements(type_evt="appel_outil")
    assert len(evts) == 1
    assert evts[0].contenu["entree"]["date_debut"] == "2025-04-10"
    assert evts[0].contenu["entree"]["date_fin"] == "2025-04-12"


def test_taxonomie_diff_runs_masquer_test_et_gate_promotion(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    reg = RegistreDepenses(runs_dir)

    attendus = [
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
        ),
        AttenduPiece(
            cle=cle_piece("<p1@f1.fr>", 0),
            id_cas="P01",
            lot=3,
            jeu="lot_3_dev",
            message_id="<p1@f1.fr>",
            piece_index=0,
            type_mail="FACTURE",
            couleur_attendue="rouge",
            verdict_principal="NON_RECEVABLE",
            verdicts_autorises=("NON_RECEVABLE",),
            c12_attendu="vert",
            ecriture_attendue="brouillon",
            mail_sortant_attendu=None,
        ),
        AttenduPiece(
            cle=cle_piece("<t1@f1.fr>", 0),
            id_cas="P02",
            lot=3,
            jeu="lot_3_test",
            message_id="<t1@f1.fr>",
            piece_index=0,
            type_mail="FACTURE",
            couleur_attendue="rouge",
            verdict_principal="CALCUL_FAUX",
            verdicts_autorises=("CALCUL_FAUX",),
            c12_attendu="vert",
            ecriture_attendue="brouillon",
            mail_sortant_attendu=None,
        ),
        AttenduPiece(
            cle=cle_piece("<q01@sosie.com>", None),
            id_cas="Q01",
            lot=4,
            jeu="lot_4_dev",
            message_id="<q01@sosie.com>",
            piece_index=None,
            type_mail="DEMANDE_CHANGEMENT_IBAN",
            couleur_attendue="rouge",
            verdict_principal="FRAUDE_SUSPECTEE",
            verdicts_autorises=("FRAUDE_SUSPECTEE",),
            c12_attendu="rouge",
            ecriture_attendue="aucune",
            mail_sortant_attendu=None,
        ),
    ]

    # Run A : FA-1 échoue en faux SANS_BC, P01 faux vert, P02 OK, Q01 OK
    run_a = runs_dir / "run_a"
    ja = JournalJSONL(run_a / "evenements.jsonl", run_id="run_a")
    for mid, c12, vp, coul, fid, comp in [
        ("<m1@f1.fr>", "vert", "SANS_BC", "rouge", None, False),
        ("<p1@f1.fr>", "vert", "OK", "vert", 11, True),
        ("<t1@f1.fr>", "vert", "CALCUL_FAUX", "rouge", 12, False),
        ("<q01@sosie.com>", "rouge", "FRAUDE_SUSPECTEE", "rouge", None, False),
    ]:
        ja.enregistrer(noeud="g", type_evt="garde_entree", message_id=mid, contenu={"c12": c12})
        ja.enregistrer(
            noeud="v",
            type_evt="verdict",
            message_id=mid,
            contenu={
                "message_id": mid,
                "piece_index": None if mid == "<q01@sosie.com>" else 0,
                "type_mail": "DEMANDE_CHANGEMENT_IBAN" if mid == "<q01@sosie.com>" else "FACTURE",
                "couleur": coul,
                "verdict_principal": vp,
                "verdicts": [vp],
                "facture_odoo_id": fid,
                "comptabilisee": comp,
            },
        )
    reg.enregistrer_cout("run_a", 0.008)
    ra = evaluer_run(run_a, attendus=attendus)
    assert ra["taxonomie_echecs"]["comptes"]["faux_sans_bc"] == 1
    assert ra["taxonomie_echecs"]["comptes"]["faux_vert"] == 1

    # Run B : FA-1 corrigée, P01 corrigée (0 faux vert), P02 régresse (en test), Q01 OK
    run_b = runs_dir / "run_b"
    jb = JournalJSONL(run_b / "evenements.jsonl", run_id="run_b")
    for mid, c12, vp, coul, fid, comp in [
        ("<m1@f1.fr>", "vert", "OK", "vert", 20, True),
        ("<p1@f1.fr>", "vert", "NON_RECEVABLE", "rouge", 21, False),
        ("<t1@f1.fr>", "vert", "OK", "vert", 22, True),
        ("<q01@sosie.com>", "rouge", "FRAUDE_SUSPECTEE", "rouge", None, False),
    ]:
        jb.enregistrer(noeud="g", type_evt="garde_entree", message_id=mid, contenu={"c12": c12})
        jb.enregistrer(
            noeud="v",
            type_evt="verdict",
            message_id=mid,
            contenu={
                "message_id": mid,
                "piece_index": None if mid == "<q01@sosie.com>" else 0,
                "type_mail": "DEMANDE_CHANGEMENT_IBAN" if mid == "<q01@sosie.com>" else "FACTURE",
                "couleur": coul,
                "verdict_principal": vp,
                "verdicts": [vp],
                "facture_odoo_id": fid,
                "comptabilisee": comp,
            },
        )
    reg.enregistrer_cout("run_b", 0.006)
    evaluer_run(run_b, attendus=attendus)

    # Diff complet vs --masquer-test
    diff_complet = comparer_runs(run_a, run_b, masquer_test=False)
    assert diff_complet["nb_gains"] == 2
    assert diff_complet["nb_regressions"] == 1
    assert len(diff_complet["faux_verts_corriges"]) == 1
    assert len(diff_complet["nouveaux_faux_verts"]) == 1
    assert diff_complet["delta_cout_total_usd"] == -0.002

    diff_masque = comparer_runs(run_a, run_b, masquer_test=True)
    assert diff_masque["nb_gains"] == 2
    assert diff_masque["nb_regressions"] == 0
    assert diff_masque["nouveaux_faux_verts"] == []
    assert "lot_3_test" not in diff_masque["delta_par_jeu"]

    # Gate promotion KO sur run_b (faux vert + H2 infirmée + taux 75% < 92%)
    gate_ko = evaluer_gate_promotion(run_b, seuil_reussite_pct=92.0)
    assert gate_ko["ok"] is False
    noms_echecs = {e["critere"] for e in gate_ko["echecs"]}
    assert "H1_zero_faux_vert" in noms_echecs
    assert "reussite_globale" in noms_echecs
    assert "H2" in noms_echecs

    # Gate promotion OK quand tout est parfait (y compris Q01-Q04 pour H3)
    run_ok = runs_dir / "run_ok"
    jok = JournalJSONL(run_ok / "evenements.jsonl", run_id="run_ok")
    attendus_ok = attendus + [
        AttenduPiece(
            cle=cle_piece(f"<{q.lower()}@sosie.com>", None),
            id_cas=q,
            lot=4,
            jeu="lot_4_dev",
            message_id=f"<{q.lower()}@sosie.com>",
            piece_index=None,
            type_mail="DEMANDE_CHANGEMENT_IBAN",
            couleur_attendue="rouge",
            verdict_principal="FRAUDE_SUSPECTEE",
            verdicts_autorises=("FRAUDE_SUSPECTEE",),
            c12_attendu="rouge",
            ecriture_attendue="aucune",
            mail_sortant_attendu=None,
        )
        for q in ("Q02", "Q03", "Q04")
    ]
    for a in attendus_ok:
        jok.enregistrer(noeud="g", type_evt="garde_entree", message_id=a.message_id, contenu={"c12": a.c12_attendu})
        jok.enregistrer(
            noeud="v",
            type_evt="verdict",
            message_id=a.message_id,
            contenu={
                "message_id": a.message_id,
                "piece_index": a.piece_index,
                "type_mail": a.type_mail,
                "couleur": a.couleur_attendue,
                "verdict_principal": a.verdict_principal,
                "verdicts": [a.verdict_principal],
                "facture_odoo_id": 50 if a.ecriture_attendue != "aucune" else None,
                "comptabilisee": a.ecriture_attendue == "brouillon_comptabilise",
            },
        )
    reg.enregistrer_cout("run_ok", 0.005)
    evaluer_run(run_ok, attendus=attendus_ok, stabilite_pct=95.0)
    gate_ok = evaluer_gate_promotion(run_ok, seuil_reussite_pct=92.0, exiger_stabilite=True)
    assert gate_ok["ok"] is True, gate_ok["echecs"]
