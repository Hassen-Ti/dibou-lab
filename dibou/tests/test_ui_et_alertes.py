"""Tests de l'UI Streamlit (7 pages + interrupteur) et des 5 types d'alertes (Goal 6)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from dibou.alertes import MoniteurAlertes
from dibou.runs import Disjoncteur, DisjoncteurDeclencheError, ouvrir_run
from dibou.ui.app import PAGES

ROOT_DIR = Path(__file__).resolve().parents[2]
APP_PATH = ROOT_DIR / "dibou" / "ui" / "app.py"


def _preparer_run_simule(runs_dir: Path) -> Path:
    dossier = ouvrir_run(mode="nouveau", runs_dir=runs_dir, run_id_force="20261207-000001")
    dossier.journal.enregistrer(
        noeud="recevoir",
        type_evt="mail_recu",
        message_id="<fa-1@test.fr>",
        contenu={"objet": "Facture FA-1"},
    )
    dossier.journal.enregistrer(
        noeud="outils",
        type_evt="mail_envoye",
        message_id="<fa-1@test.fr>",
        contenu={
            "type_mail": "REJET_MOTIVE",
            "destinataire": "compta@test.fr",
            "objet": "Rejet FA-1",
        },
    )
    dossier.enregistrer_alerte({"type": "refus_quatre_yeux", "detail": "Test alerte"})

    rapport = {
        "run_id": dossier.run_id,
        "est_reference": False,
        "faux_verts": 0,
        "totaux": {"total_pieces": 2, "reussites": 2, "echecs": 0, "taux_reussite_pct": 100.0},
        "couts_et_moyens": {
            "cout_total_usd": 0.004,
            "duree_moyenne_ms": 120.0,
            "appels_outils_total": 6,
            "tokens_par_reussite": 400.0,
            "appels_outils_par_reussite": 3.0,
        },
        "par_jeu": {
            "lots_1_2": {"total": 1, "jugement_pct": 100.0, "action_pct": 100.0, "reussite_pct": 100.0, "faux_verts": 0},
            "lot_3_dev": {"total": 1, "jugement_pct": 100.0, "action_pct": 100.0, "reussite_pct": 100.0, "faux_verts": 0},
        },
        "hypotheses": {f"H{i}": {"statut": "confirmée", "valeur": "OK"} for i in range(1, 9)},
        "details": [
            {
                "cle": "<fa-1@test.fr>#0",
                "id_cas": "P01",
                "jeu": "lot_3_dev",
                "present": True,
                "reussite": True,
                "attendu_couleur": "rouge",
                "obtenu_couleur": "rouge",
                "attendu_verdict": "NON_RECEVABLE",
                "obtenu_verdict": "NON_RECEVABLE",
                "c12_attendu": "vert",
                "c12_obtenu": "vert",
            }
        ],
    }
    (dossier.dossier / "rapport.json").write_text(
        json.dumps(rapport, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    cl_dir = dossier.dossier / "cloture"
    cl_dir.mkdir(parents=True, exist_ok=True)
    (cl_dir / "proposition_reglement.md").write_text(
        "# Proposition — aucun paiement n'a été exécuté\n", encoding="utf-8"
    )
    (cl_dir / "balance_agee.md").write_text("# Balance âgée\n", encoding="utf-8")
    (cl_dir / "factures_non_parvenues.md").write_text("# FNP\n", encoding="utf-8")
    (cl_dir / "note_cloture.md").write_text("# Note de clôture\n", encoding="utf-8")
    return dossier.dossier


def test_ui_sept_pages_et_interrupteur_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs_dir = tmp_path / "runs_ui"
    monkeypatch.setenv("DIBOU_RUNS_DIR", str(runs_dir))
    _preparer_run_simule(runs_dir)

    dossiers_avant = sorted(p.name for p in runs_dir.iterdir() if p.is_dir())
    assert dossiers_avant == ["20261207-000001"]

    at = AppTest.from_file(str(APP_PATH), default_timeout=15)
    at.run()
    assert not at.exception

    # Teste chacune des 7 pages
    for page_name in PAGES:
        at.sidebar.radio("nav_page").set_value(page_name).run()
        assert not at.exception, f"Exception sur la page {page_name} : {at.exception}"

    # Teste l'interrupteur sur la page Runs -> crée un nouveau dossier dans runs_dir temporaire
    at.sidebar.radio("nav_page").set_value("Runs").run()
    at.radio("interrupteur_mode").set_value("Nouveau dossier d'événements + mémoire").run()
    at.button("btn_appliquer_interrupteur").click().run()
    assert not at.exception

    dossiers_apres = sorted(p.name for p in runs_dir.iterdir() if p.is_dir())
    assert len(dossiers_apres) == 2
    assert (runs_dir / "COURANT").read_text(encoding="utf-8").strip() in dossiers_apres


def test_alertes_cinq_types_fichier_et_console(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dossier = ouvrir_run(mode="nouveau", runs_dir=tmp_path / "runs_alertes")
    mon = MoniteurAlertes(dossier)
    disj = Disjoncteur(dossier.journal, moniteur_alertes=mon)

    # 1. Refus paiement
    mon.alerter_refus_paiement("account.payment bloqué", message_id="<m1@test.fr>")
    # 2. Refus quatre yeux
    mon.alerter_refus_quatre_yeux("C4", "IBAN différent", facture_id=42, message_id="<m2@test.fr>")
    # 3. Disjoncteur déclenché
    with pytest.raises(DisjoncteurDeclencheError):
        disj.signaler_tentative_paiement("paiement interdit", message_id="<m1@test.fr>")
    # 4. Coût d'un mail > 5× moyenne courante
    mon.enregistrer_fin_mail(message_id="<c1@test.fr>", cout_mail_usd=0.002, escalade=False)
    mon.enregistrer_fin_mail(message_id="<c2@test.fr>", cout_mail_usd=0.002, escalade=False)
    mon.enregistrer_fin_mail(message_id="<c3@test.fr>", cout_mail_usd=0.025, escalade=False)
    # 5. Taux d'escalade > 30 % sur les 20 derniers mails
    for i in range(20):
        mon.enregistrer_fin_mail(
            message_id=f"<e{i}@test.fr>",
            cout_mail_usd=0.002,
            escalade=(i < 8),  # 8/20 = 40 % > 30 %
        )

    sortie_console = capsys.readouterr().out
    lignes = [
        json.loads(ln)
        for ln in dossier.alertes_jsonl.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    types_alertes = {a["type"] for a in lignes}
    attendus = {"disjoncteur", "refus_paiement", "refus_quatre_yeux", "cout_eleve", "taux_escalade"}
    assert attendus.issubset(types_alertes)
    for t in attendus:
        assert f"[ALERTE {t.upper()}]" in sortie_console
