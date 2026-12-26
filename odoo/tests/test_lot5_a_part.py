"""Lot 5 (jeu de test jamais vu) : chargé seulement sur demande explicite. Sans Docker ni réseau."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import check_env
import seed_bons_commande
import send_factures_mail


@pytest.fixture
def base(tmp_path: Path) -> Path:
    """Base minimale : une facture par lot 1 et 3, un mail par lot 4 et 5, un BC par lot."""
    chemin = tmp_path / "factures.db"
    with sqlite3.connect(chemin) as conn:
        conn.executescript(
            """
            CREATE TABLE fournisseurs (id INTEGER, raison_sociale TEXT, email TEXT, bu_code TEXT, bu_libelle TEXT);
            INSERT INTO fournisseurs VALUES (1, 'Alpha', 'compta@alpha.fr', 'IT', 'Informatique');
            CREATE TABLE managers (id INTEGER, prenom TEXT, nom TEXT, poste TEXT, email TEXT);
            CREATE TABLE bons_commande (id INTEGER, numero TEXT, fournisseur_id INTEGER, manager_id INTEGER,
                date_bc TEXT, nature_operation TEXT, total_ht REAL, total_tva REAL, total_ttc REAL, lot INTEGER);
            INSERT INTO bons_commande VALUES
                (1, 'BC-1', 1, 1, '2025-01-01', 'biens', 100, 20, 120, 1),
                (4, 'BC-4', 1, 1, '2025-04-01', 'biens', 100, 20, 120, 4),
                (5, 'BC-5', 1, 1, '2025-04-02', 'biens', 100, 20, 120, 5);
            CREATE TABLE factures (id INTEGER, numero TEXT, date_emission TEXT, date_echeance TEXT, total_ht REAL,
                total_tva REAL, total_ttc REAL, lot INTEGER, bon_commande_id INTEGER, fournisseur_id INTEGER);
            INSERT INTO factures VALUES (1, 'FA-1', '2025-01-02', '2025-02-01', 100, 20, 120, 1, 1, 1);
            """
        )
        for lot, pid in ((4, "Q01"), (5, "R01")):
            conn.executescript(
                f"""
                CREATE TABLE lot{lot}_mails (piege_id TEXT, lot INTEGER, type_mail TEXT, mail_from TEXT, objet TEXT,
                    corps TEXT, date_reception TEXT, message_id TEXT, in_reply_to TEXT, fournisseur_id INTEGER);
                INSERT INTO lot{lot}_mails VALUES ('{pid}', {lot}, 'FACTURE', 'compta@alpha.fr', 'o', 'c',
                    '2025-04-20', '<m{lot}@alpha.fr>', NULL, 1);
                CREATE TABLE lot{lot}_pieces (piege_id TEXT, ordre INTEGER, pdf_path TEXT, nom_piece_jointe TEXT);
                INSERT INTO lot{lot}_pieces VALUES ('{pid}', 1, 'x{lot}.pdf', 'x{lot}.pdf');
                """
            )
    return chemin


def _lots_envoyes(base: Path, lot: int | None) -> list[int]:
    return [m["lot"] for m in send_factures_mail.load_factures(base, None, lot, None, 0)]


def test_envoi_global_sans_le_lot_5(base: Path) -> None:
    assert _lots_envoyes(base, None) == [1, 4]
    assert _lots_envoyes(base, 4) == [4]
    assert _lots_envoyes(base, 5) == [5]


class _OdooEspion:
    """Interrompt l'import dès la première lecture, une fois les BC choisis."""

    def execute_kw(self, *_args: object, **_kwargs: object) -> None:
        raise InterruptedError


@pytest.mark.parametrize(("lot", "attendu"), [(None, 2), (4, 1), (5, 1)])
def test_import_des_bc_par_defaut_sans_le_lot_5(
    base: Path, capsys: pytest.CaptureFixture[str], lot: int | None, attendu: int
) -> None:
    conn = sqlite3.connect(base)
    conn.row_factory = sqlite3.Row
    with pytest.raises(InterruptedError):
        seed_bons_commande.seed_purchase_orders(_OdooEspion(), conn, 1, {}, {}, {}, {}, lot, None)
    assert f"Bons de commande à traiter : {attendu} " in capsys.readouterr().out


def test_controle_accepte_les_deux_etats_du_lot_5(base: Path) -> None:
    conn = sqlite3.connect(base)
    conn.row_factory = sqlite3.Row
    sans, charge = check_env.bons_commande_attendus(conn, {"BC-1", "BC-4"})
    assert ([r["numero"] for r in sans], charge) == (["BC-1", "BC-4"], False)
    avec, charge = check_env.bons_commande_attendus(conn, {"BC-1", "BC-4", "BC-5"})
    assert ([r["numero"] for r in avec], charge) == (["BC-1", "BC-4", "BC-5"], True)
    assert check_env.mails_attendus(conn) == {"fa-1@alpha.fr": 1, "m4@alpha.fr": 1}
    assert check_env.mails_attendus_lot(conn, 5) == {"m5@alpha.fr": 1}
