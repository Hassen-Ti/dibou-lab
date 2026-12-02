"""Vérifie que les PDF correspondent aux données en base."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent


def main() -> None:
    conn = sqlite3.connect(ROOT / "data" / "factures.db")
    conn.row_factory = sqlite3.Row
    pdf_dir = ROOT / "output" / "factures"

    samples = conn.execute(
        """
        SELECT f.numero, f.total_ht, f.total_ttc, fo.raison_sociale, fo.has_logo,
               b.numero AS bc
        FROM factures f
        JOIN fournisseurs fo ON fo.id = f.fournisseur_id
        JOIN bons_commande b ON b.id = f.bon_commande_id
        ORDER BY fo.has_logo DESC, f.id
        LIMIT 5
        """
    ).fetchall()

    ok = 0
    for s in samples:
        pdf = pdf_dir / f"{s['numero']}.pdf"
        text = "".join(p.extract_text() or "" for p in PdfReader(str(pdf)).pages)
        lignes = conn.execute(
            """
            SELECT lf.designation
            FROM lignes_facture lf
            JOIN factures f ON f.id = lf.facture_id
            WHERE f.numero = ?
            """,
            (s["numero"],),
        ).fetchall()
        checks = {
            "numero": s["numero"] in text,
            "raison": s["raison_sociale"] in text,
            "bc": s["bc"] in text,
            "designations": all(l["designation"] in text for l in lignes),
        }
        status = "OK" if all(checks.values()) else "FAIL"
        if status == "OK":
            ok += 1
        print(
            f"{s['numero']} logo={s['has_logo']} {status} {checks} "
            f"TTC={s['total_ttc']:.2f}"
        )

    # Cohérence lignes BC = lignes facture
    line_diff = conn.execute(
        """
        SELECT f.numero
        FROM factures f
        JOIN bons_commande b ON b.id = f.bon_commande_id
        WHERE EXISTS (
            SELECT 1 FROM lignes_facture lf
            WHERE lf.facture_id = f.id
              AND NOT EXISTS (
                SELECT 1 FROM lignes_bon_commande lb
                WHERE lb.bon_commande_id = b.id
                  AND lb.ordre = lf.ordre
                  AND lb.designation = lf.designation
                  AND lb.quantite = lf.quantite
                  AND lb.prix_unitaire_ht = lf.prix_unitaire_ht
                  AND lb.taux_tva = lf.taux_tva
                  AND lb.montant_ht = lf.montant_ht
              )
        )
        """
    ).fetchall()

    out_of_range = conn.execute(
        "SELECT COUNT(*) AS c FROM factures WHERE total_ttc < 50 OR total_ttc > 500"
    ).fetchone()["c"]

    logo_count = conn.execute(
        """
        SELECT COUNT(*) AS c FROM factures f
        JOIN fournisseurs fo ON fo.id = f.fournisseur_id
        WHERE fo.has_logo = 1
        """
    ).fetchone()["c"]

    print(f"PDF count: {len(list(pdf_dir.glob('*.pdf')))}")
    print(
        "Logo fournisseurs:",
        [
            r[0]
            for r in conn.execute(
                "SELECT raison_sociale FROM fournisseurs WHERE has_logo=1"
            ).fetchall()
        ],
    )
    print(f"Factures avec logo: {logo_count}")
    print(f"Lignes BC≠FA: {len(line_diff)}")
    print(f"TTC hors [50,500]: {out_of_range}")
    print(f"Échantillon PDF validé: {ok}/{len(samples)}")
    conn.close()


if __name__ == "__main__":
    main()
