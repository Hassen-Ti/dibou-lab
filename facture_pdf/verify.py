"""Contrôle toutes les données générées : chaque PDF contre la base, IBAN, cohérence BC/facture.

Sort en erreur (code 1) à la première famille de contrôle qui échoue :
    python facture_pdf/verify.py
"""

from __future__ import annotations

import sqlite3
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from src.french_ids import is_valid_iban_fr


@dataclass(frozen=True)
class Attendu:
    """Un PDF et les textes qu'il doit contenir (aucun pour un scan, illisible par nature)."""

    chemin: Path
    textes: tuple[str, ...]


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _montant(valeur: float) -> str:
    return f"{valeur:,.2f}".replace(",", " ").replace(".", ",")


def pdf_attendus(conn: sqlite3.Connection, output: Path) -> list[Attendu]:
    factures, bcs = output / "factures", output / "bons_commande"
    designations: dict[int, list[str]] = {}
    for r in conn.execute("SELECT facture_id, designation FROM lignes_facture"):
        designations.setdefault(r[0], []).append(r[1])

    attendus = [
        Attendu(
            factures / f"{r['numero']}.pdf",
            (r["numero"], r["raison_sociale"], r["bc"], _montant(r["total_ttc"]), *designations.get(r["id"], [])),
        )
        for r in conn.execute(
            """
            SELECT f.id, f.numero, f.total_ttc, fo.raison_sociale, b.numero AS bc
            FROM factures f
            JOIN fournisseurs fo ON fo.id = f.fournisseur_id
            JOIN bons_commande b ON b.id = f.bon_commande_id
            """
        )
    ]
    attendus += [
        Attendu(bcs / f"{r['numero']}.pdf", (r["numero"],))
        for r in conn.execute("SELECT numero FROM bons_commande")
    ]
    tables = _tables(conn)
    if "pieges_factures" in tables:
        attendus += [
            Attendu(
                factures / Path(r["pdf_path"]).name,
                () if r["rendu"] == "scan" else (r["raison_sociale"], r["numero_imprime"] or ""),
            )
            for r in conn.execute(
                "SELECT pdf_path, rendu, raison_sociale, numero_imprime FROM pieges_factures"
            )
        ]
    for table in sorted(t for t in tables if t.startswith("lot") and t.endswith("_pieces")):
        attendus += [
            Attendu(
                factures / Path(r["pdf_path"]).name, (r["raison_sociale"], r["numero_imprime"] or "")
            )
            for r in conn.execute(f"SELECT pdf_path, raison_sociale, numero_imprime FROM {table}")
        ]
    return attendus


def controler_pdf(attendu: Attendu) -> str | None:
    if not attendu.chemin.exists():
        return f"{attendu.chemin.name} : absent"
    if not attendu.textes:
        return None
    brut = "\n".join(p.extract_text() or "" for p in PdfReader(str(attendu.chemin)).pages)
    # Certains modèles coupent les libellés ou écrivent en capitales.
    texte = "".join(brut.split()).lower()
    manquants = [t for t in attendu.textes if "".join(t.split()).lower() not in texte]
    return f"{attendu.chemin.name} : introuvable dans le PDF {manquants}" if manquants else None


def controler_ibans(conn: sqlite3.Connection) -> list[str]:
    tables = _tables(conn)
    erreurs: list[str] = []
    for table in sorted(tables):
        if "iban" not in {c[1] for c in conn.execute(f"PRAGMA table_info({table})")}:
            continue
        erreurs += [
            f"{table} : IBAN invalide {r[0]}"
            for r in conn.execute(f"SELECT DISTINCT iban FROM {table} WHERE IFNULL(iban, '') != ''")
            if not is_valid_iban_fr(str(r[0]))
        ]
    return erreurs


def controler_coherence(conn: sqlite3.Connection) -> list[str]:
    lignes = """
        SELECT ordre, designation, quantite, prix_unitaire_ht, taux_tva, montant_ht
        FROM {table} WHERE {cle} = ? ORDER BY ordre
    """
    erreurs: list[str] = []
    for f in conn.execute("SELECT id, numero, bon_commande_id, total_ttc FROM factures").fetchall():
        fa = conn.execute(lignes.format(table="lignes_facture", cle="facture_id"), (f["id"],))
        bc = conn.execute(
            lignes.format(table="lignes_bon_commande", cle="bon_commande_id"), (f["bon_commande_id"],)
        )
        if [tuple(r) for r in fa] != [tuple(r) for r in bc]:
            erreurs.append(f"{f['numero']} : lignes différentes de son BC")
        if not 50 <= f["total_ttc"] <= 500:
            erreurs.append(f"{f['numero']} : TTC hors [50, 500] ({f['total_ttc']:.2f})")
    return erreurs


def verifier(racine: Path = ROOT) -> dict[str, list[str]]:
    """Toutes les erreurs trouvées, par famille de contrôle."""
    db_path = racine / "data" / "factures.db"
    if not db_path.exists():
        return {"base": [f"base absente : {db_path}"]}
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        attendus = pdf_attendus(conn, racine / "output")
        with ProcessPoolExecutor() as pool:
            pdf = [e for e in pool.map(controler_pdf, attendus, chunksize=25) if e]
        if not attendus:
            pdf = ["aucun PDF attendu : base vide"]
        return {
            f"PDF ({len(attendus)})": pdf,
            "IBAN": controler_ibans(conn),
            "cohérence BC/facture": controler_coherence(conn),
        }
    finally:
        conn.close()


def main() -> int:
    resultats = verifier()
    for famille, erreurs in resultats.items():
        print(f"{'ERREUR' if erreurs else 'OK':<6} {famille} : {len(erreurs)} erreur(s)")
        for erreur in erreurs[:20]:
            print(f"       {erreur}")
    return 1 if any(resultats.values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
