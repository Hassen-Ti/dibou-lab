"""Ajoute le lot 2 (100 FA + 100 BC, mars–avril 2025) sans modifier le lot 1."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from src.bc_pdf_generator import generate_all_bc_pdfs
from src.database import get_connection
from src.generate_data import NB_FACTURES_LOT2, append_lot2, lot_checksum
from src.pdf_generator import generate_all_pdfs


def main() -> None:
    data_dir = ROOT / "data"
    db_path = data_dir / "factures.db"
    factures_dir = ROOT / "output" / "factures"
    bc_dir = ROOT / "output" / "bons_commande"

    if not db_path.exists():
        raise SystemExit(f"Base absente : {db_path}. Lancer d'abord main.py (lot 1).")

    conn = get_connection(db_path)
    print(f"Append lot 2 ({NB_FACTURES_LOT2} factures) sur {db_path}…")
    meta = append_lot2(conn, factures_dir, bc_dir)
    print(f"  Checksum lot 1 (inchangé) : {meta['checksum_lot1']}")
    if meta["deleted_previous_lot2"]:
        print(f"  Ancien lot 2 supprimé : {meta['deleted_previous_lot2']} factures")
    print(f"  Lot 2 en base : {meta['n_lot2']} factures")
    print(f"  Dates d'émission : {meta['date_min']} → {meta['date_max']}")

    print(f"Génération PDF factures lot 2 → {factures_dir}")
    n_pdf = generate_all_pdfs(conn, factures_dir, lot=2)
    print(f"  {n_pdf} PDF factures")

    print(f"Génération PDF bons de commande lot 2 → {bc_dir}")
    n_bc = generate_all_bc_pdfs(conn, bc_dir, lot=2)
    print(f"  {n_bc} PDF bons de commande")

    mismatches = conn.execute(
        """
        SELECT f.numero
        FROM factures f
        JOIN bons_commande b ON b.id = f.bon_commande_id
        WHERE f.lot = 2 AND (
            f.fournisseur_id != b.fournisseur_id
            OR f.nature_operation != b.nature_operation
            OR ABS(f.total_ttc - b.total_ttc) > 0.01
            OR b.lot != 2
        )
        """
    ).fetchall()
    line_mismatches = conn.execute(
        """
        SELECT f.numero
        FROM factures f
        JOIN bons_commande b ON b.id = f.bon_commande_id
        WHERE f.lot = 2 AND (
            SELECT COUNT(*) FROM lignes_facture lf WHERE lf.facture_id = f.id
        ) != (
            SELECT COUNT(*) FROM lignes_bon_commande lb
            WHERE lb.bon_commande_id = b.id
        )
        """
    ).fetchall()
    out_of_range = conn.execute(
        """
        SELECT numero, total_ttc FROM factures
        WHERE lot = 2 AND (total_ttc < 50 OR total_ttc > 500)
        """
    ).fetchall()
    outside_window = conn.execute(
        """
        SELECT numero, date_emission FROM factures
        WHERE lot = 2 AND (date_emission < '2025-03-10' OR date_emission > '2025-04-30')
        """
    ).fetchall()

    ok = not (mismatches or line_mismatches or out_of_range or outside_window)
    if ok:
        print("Cohérence lot 2 OK (BC=FA, TTC∈[50,500], dates∈[2025-03-10,2025-04-30]).")
    else:
        print("ATTENTION — incohérences lot 2 :")
        for r in mismatches:
            print(f"  mismatch : {r['numero']}")
        for r in line_mismatches:
            print(f"  lignes BC≠FA : {r['numero']}")
        for r in out_of_range:
            print(f"  TTC hors bornes : {r['numero']} = {r['total_ttc']}")
        for r in outside_window:
            print(f"  hors fenêtre : {r['numero']} {r['date_emission']}")

    checksum_final = lot_checksum(conn, lot=1)
    report = {
        "lot1_checksum": checksum_final,
        "lot1_count": conn.execute(
            "SELECT COUNT(*) AS c FROM factures WHERE lot = 1"
        ).fetchone()["c"],
        "lot2_count": meta["n_lot2"],
        "lot2_date_min": meta["date_min"],
        "lot2_date_max": meta["date_max"],
        "lot2_pdf_factures": n_pdf,
        "lot2_pdf_bc": n_bc,
        "coherence_ok": ok,
    }
    report_path = data_dir / "lot2_report.json"
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"Rapport : {report_path}")

    totals = conn.execute(
        """
        SELECT lot, COUNT(*) AS n,
               MIN(date_emission) AS dmin, MAX(date_emission) AS dmax
        FROM factures GROUP BY lot ORDER BY lot
        """
    ).fetchall()
    for row in totals:
        print(
            f"  lot {row['lot']}: {row['n']} factures "
            f"({row['dmin']} → {row['dmax']})"
        )

    conn.close()
    if not ok:
        raise SystemExit(1)
    print("Terminé.")


if __name__ == "__main__":
    main()
