"""Point d'entrée : peupler la base puis générer factures + bons de commande PDF."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from src.bc_pdf_generator import generate_all_bc_pdfs
from src.database import init_db
from src.generate_data import NB_FACTURES, NB_FOURNISSEURS, populate
from src.pdf_generator import generate_all_pdfs


def main() -> None:
    data_dir = ROOT / "data"
    db_path = data_dir / "factures.db"
    logos_dir = data_dir / "logos"
    factures_dir = ROOT / "output" / "factures"
    bc_dir = ROOT / "output" / "bons_commande"

    print("Initialisation de la base SQLite…")
    conn = init_db(db_path)

    print(f"Génération de {NB_FOURNISSEURS} fournisseurs et {NB_FACTURES} factures…")
    populate(conn, logos_dir)

    n_f = conn.execute("SELECT COUNT(*) AS c FROM fournisseurs").fetchone()["c"]
    n_fa = conn.execute("SELECT COUNT(*) AS c FROM factures").fetchone()["c"]
    n_logo = conn.execute(
        "SELECT COUNT(*) AS c FROM factures f "
        "JOIN fournisseurs fo ON fo.id = f.fournisseur_id WHERE fo.has_logo = 1"
    ).fetchone()["c"]
    n_bc = conn.execute("SELECT COUNT(*) AS c FROM bons_commande").fetchone()["c"]
    n_mg = conn.execute("SELECT COUNT(*) AS c FROM managers").fetchone()["c"]
    n_lignes = conn.execute("SELECT COUNT(*) AS c FROM lignes_facture").fetchone()["c"]
    ttc_stats = conn.execute(
        "SELECT MIN(total_ttc) AS mn, MAX(total_ttc) AS mx, AVG(total_ttc) AS av FROM factures"
    ).fetchone()

    n_comptes = conn.execute("SELECT COUNT(*) AS c FROM comptes_comptables").fetchone()["c"]
    n_cats = conn.execute("SELECT COUNT(*) AS c FROM categories_depense").fetchone()["c"]
    print(f"  Fournisseurs : {n_f}")
    print(f"  Comptes comptables : {n_comptes}")
    print(f"  Catégories de dépense : {n_cats}")
    print("  Répartition des lignes par catégorie :")
    for row in conn.execute(
        """
        SELECT c.code, c.libelle, cc.numero AS compte, COUNT(lf.id) AS n
        FROM categories_depense c
        JOIN comptes_comptables cc ON cc.id = c.compte_comptable_id
        LEFT JOIN lignes_facture lf ON lf.categorie_depense_id = c.id
        GROUP BY c.id
        ORDER BY n DESC, c.code
        """
    ):
        print(f"    {row['code']} → {row['compte']} ({row['libelle']}) : {row['n']} lignes")
    print("  Répartition par BU :")
    for row in conn.execute(
        """
        SELECT bu_code, bu_libelle, COUNT(*) AS n
        FROM fournisseurs
        GROUP BY bu_code, bu_libelle
        ORDER BY bu_code
        """
    ):
        print(f"    {row['bu_code']} ({row['bu_libelle']}) : {row['n']} fournisseurs")
    print(f"  Managers : {n_mg}")
    print(f"  Bons de commande : {n_bc}")
    print(f"  Factures : {n_fa}")
    print(f"  Lignes de facture : {n_lignes}")
    print(f"  Factures avec logo : {n_logo}")
    print(
        f"  TTC min/max/moy : {ttc_stats['mn']:.2f} / {ttc_stats['mx']:.2f} / {ttc_stats['av']:.2f} €"
    )

    print("Répartition des commandes par manager :")
    for row in conn.execute(
        """
        SELECT m.prenom, m.nom, m.poste, COUNT(b.id) AS n
        FROM managers m
        LEFT JOIN bons_commande b ON b.manager_id = m.id
        GROUP BY m.id
        ORDER BY m.id
        """
    ):
        print(f"    {row['prenom']} {row['nom']} ({row['poste']}) : {row['n']} BC")

    print(f"Génération des factures PDF dans {factures_dir}…")
    n_pdf = generate_all_pdfs(conn, factures_dir)
    print(f"  {n_pdf} factures PDF générées.")

    print(f"Génération des bons de commande PDF dans {bc_dir}…")
    n_bc_pdf = generate_all_bc_pdfs(conn, bc_dir)
    print(f"  {n_bc_pdf} bons de commande PDF générés.")

    mismatches = conn.execute(
        """
        SELECT f.numero
        FROM factures f
        JOIN bons_commande b ON b.id = f.bon_commande_id
        WHERE f.fournisseur_id != b.fournisseur_id
           OR f.nature_operation != b.nature_operation
           OR ABS(f.total_ttc - b.total_ttc) > 0.01
        """
    ).fetchall()
    line_mismatches = conn.execute(
        """
        SELECT f.numero
        FROM factures f
        JOIN bons_commande b ON b.id = f.bon_commande_id
        WHERE (
            SELECT COUNT(*) FROM lignes_facture lf WHERE lf.facture_id = f.id
        ) != (
            SELECT COUNT(*) FROM lignes_bon_commande lb WHERE lb.bon_commande_id = b.id
        )
        """
    ).fetchall()
    orphan_bc = conn.execute(
        """
        SELECT b.numero FROM bons_commande b
        WHERE NOT EXISTS (SELECT 1 FROM factures f WHERE f.bon_commande_id = b.id)
        """
    ).fetchall()
    out_of_range = conn.execute(
        "SELECT numero, total_ttc FROM factures WHERE total_ttc < 50 OR total_ttc > 500"
    ).fetchall()

    if mismatches or line_mismatches or orphan_bc or out_of_range:
        print("ATTENTION — incohérences détectées :")
        for r in mismatches:
            print(f"  fournisseur/nature/TTC : {r['numero']}")
        for r in line_mismatches:
            print(f"  lignes BC≠FA : {r['numero']}")
        for r in orphan_bc:
            print(f"  BC sans facture : {r['numero']}")
        for r in out_of_range:
            print(f"  TTC hors bornes : {r['numero']} = {r['total_ttc']}")
    else:
        print(
            "Cohérence OK : 1 facture = 1 BC (mêmes lignes/TTC), manager assigné, TTC ∈ [50, 500]."
        )

    # Ancien dossier éventuel
    legacy = ROOT / "output" / "pdfs"
    if legacy.exists():
        print(f"Note : l'ancien dossier {legacy} peut être supprimé (nouveaux chemins utilisés).")

    conn.close()
    print(f"Base : {db_path}")
    print("Terminé.")


if __name__ == "__main__":
    main()
