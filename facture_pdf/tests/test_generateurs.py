"""Générateurs de données : IBAN valides, relance sans surprise, vérification qui échoue vraiment.

Lancer avec `pytest facture_pdf/tests` (environ 40 s : la chaîne complète est générée dans un
dossier temporaire, les données du dépôt ne sont pas touchées).
"""

from __future__ import annotations

import json
import random
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))

from src.french_ids import generate_iban_fr, is_valid_iban, is_valid_iban_fr

CHAINE = ("main.py", "generate_lot2.py", "generate_lot3.py", "generate_lot4.py", "generate_lot5.py")


def _lancer(dossier: Path, *scripts: str) -> list[int]:
    return [
        subprocess.run([sys.executable, s], cwd=dossier, capture_output=True, check=False).returncode
        for s in scripts
    ]


def _verites(dossier: Path) -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in (dossier / "data").glob("*verite*.json")}


def _contenu(dossier: Path) -> dict[str, list[tuple]]:
    """Contenu des tables, hors identifiants techniques et chemins."""
    with closing(sqlite3.connect(dossier / "data" / "factures.db")) as conn:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        ignorees = {"id", "piece_id", "bon_commande_id", "pdf_path", "logo_path"}
        contenu = {}
        for table in tables:
            if table.startswith("sqlite_"):
                continue
            cols = [c[1] for c in conn.execute(f"PRAGMA table_info({table})") if c[1] not in ignorees]
            contenu[table] = sorted(conn.execute(f"SELECT {', '.join(cols)} FROM {table}"), key=repr)
        return contenu


@pytest.fixture(scope="module")
def generee(tmp_path_factory: pytest.TempPathFactory) -> Path:
    dossier = tmp_path_factory.mktemp("lab") / "facture_pdf"
    shutil.copytree(
        RACINE, dossier, ignore=shutil.ignore_patterns("output", "factures.db", "__pycache__", "tests")
    )
    assert _lancer(dossier, *CHAINE) == [0] * len(CHAINE)
    return dossier


@pytest.fixture
def copie(generee: Path, tmp_path: Path) -> Path:
    return Path(shutil.copytree(generee, tmp_path / "facture_pdf"))


def test_iban_connu_et_ibans_generes_valides() -> None:
    assert is_valid_iban_fr("FR7630006000011234567890189")  # exemple public courant
    assert not is_valid_iban_fr("FR7630006000011234567890188")
    assert not is_valid_iban_fr("DE89370400440532013000")
    rng = random.Random(1)
    ibans = [generate_iban_fr(rng) for _ in range(2000)]
    assert all(is_valid_iban_fr(i) for i in ibans)
    assert len(set(ibans)) == 2000
    assert is_valid_iban("DE89370400440532013000")  # exemple public courant
    assert not is_valid_iban("DE89370400440532013001")


def test_verites_du_depot_a_jour(generee: Path) -> None:
    assert _verites(generee) == _verites(RACINE)


def test_chaine_relancee_deux_fois_donne_les_memes_donnees(copie: Path) -> None:
    avant = _contenu(copie), _verites(copie)
    assert _lancer(copie, "generate_lot3.py", "generate_lot4.py") == [0, 0]
    assert (_contenu(copie), _verites(copie)) == avant
    assert _lancer(copie, *CHAINE) == [0] * len(CHAINE)
    assert (_contenu(copie), _verites(copie)) == avant


def test_relancer_les_lots_3_et_4_ne_touche_pas_au_lot_5(copie: Path) -> None:
    lot_5 = {t: v for t, v in _contenu(copie).items() if t.startswith("lot5_")}
    assert len(lot_5["lot5_mails"]) == 20
    assert _lancer(copie, "generate_lot3.py", "generate_lot4.py") == [0, 0]
    assert {t: v for t, v in _contenu(copie).items() if t.startswith("lot5_")} == lot_5


def test_lot_5_equilibre_et_sans_collision(generee: Path) -> None:
    """Contrôle des comptes seulement : aucun scénario n'est décrit ici."""
    mails = json.loads((generee / "data" / "lot5_verite.json").read_text(encoding="utf-8"))["mails"]
    couleurs = [m["couleur_attendue"] for m in mails]
    assert {m["jeu"] for m in mails} == {"test"}
    assert min(couleurs.count(c) for c in ("vert", "orange", "rouge", None)) >= 3
    with closing(sqlite3.connect(generee / "data" / "factures.db")) as conn:
        mids = [
            r[0].strip("<>").lower()
            for table in ("pieges_factures", "lot4_mails", "lot5_mails")
            for r in conn.execute(f"SELECT message_id FROM {table}")
        ] + [
            f"{n}@{e.split('@')[1]}".lower()
            for n, e in conn.execute(
                "SELECT fa.numero, f.email FROM factures fa JOIN fournisseurs f ON f.id = fa.fournisseur_id"
            )
        ]
    assert len(mids) == len(set(mids)) == 370


def test_lot_5_refuse_un_lot_4_incomplet(copie: Path) -> None:
    with closing(sqlite3.connect(copie / "data" / "factures.db")) as conn:
        with conn:
            conn.execute("DELETE FROM lot4_mails WHERE piege_id = 'Q11'")
    proc = subprocess.run(
        [sys.executable, "generate_lot5.py"], cwd=copie, capture_output=True, text=True, check=False
    )
    assert proc.returncode == 1
    assert "Lot 4 incomplet" in proc.stderr


def test_panne_du_lot_3_ne_detruit_rien(copie: Path) -> None:
    avant = _contenu(copie), {p.name for p in (copie / "output").rglob("*.pdf")}
    panne = (
        "import generate_lot3 as g\n"
        "def boum(*a): raise RuntimeError('panne simulée')\n"
        "g.persist_lot3 = boum\n"
        "g.main()\n"
    )
    proc = subprocess.run([sys.executable, "-c", panne], cwd=copie, capture_output=True, check=False)
    assert proc.returncode != 0
    assert (_contenu(copie), {p.name for p in (copie / "output").rglob("*.pdf")}) == avant


def test_lot_4_refuse_un_lot_3_incomplet(copie: Path) -> None:
    with closing(sqlite3.connect(copie / "data" / "factures.db")) as conn:
        with conn:
            conn.execute("DELETE FROM pieges_factures WHERE piege_id = 'P07'")
    proc = subprocess.run(
        [sys.executable, "generate_lot4.py"], cwd=copie, capture_output=True, text=True, check=False
    )
    assert proc.returncode == 1
    assert "Lot 3 incomplet" in proc.stderr


@pytest.mark.parametrize("degat", ["aucun", "pdf_absent", "pdf_faux", "iban", "ligne"])
def test_verify_sort_en_erreur_si_une_seule_donnee_est_fausse(copie: Path, degat: str) -> None:
    pdfs = sorted((copie / "output" / "factures").glob("FA-*-2024-*.pdf"))
    with closing(sqlite3.connect(copie / "data" / "factures.db")) as conn:
        with conn:
            if degat == "pdf_absent":
                pdfs[-1].unlink()
            elif degat == "pdf_faux":
                shutil.copy(pdfs[0], pdfs[-1])
            elif degat == "iban":
                conn.execute("UPDATE fournisseurs SET iban = 'FR0012345678901234567890123' WHERE id = 40")
            elif degat == "ligne":
                conn.execute("UPDATE lignes_facture SET quantite = quantite + 1 WHERE id = 150")
    proc = subprocess.run(
        [sys.executable, "verify.py"], cwd=copie, capture_output=True, text=True, check=False
    )
    assert proc.returncode == (0 if degat == "aucun" else 1), proc.stdout


def test_rapports_json_lisibles(generee: Path) -> None:
    for chemin in (generee / "data").glob("*_report.json"):
        assert json.loads(chemin.read_text(encoding="utf-8"))
