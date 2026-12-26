"""Ajoute le lot 3 (30 factures pièges) sans modifier les lots 1 et 2."""

from __future__ import annotations

import hashlib
import json
import random
import tempfile
from pathlib import Path

import reportlab.rl_config as rl_config

rl_config.invariant = 1

from pypdf import PdfReader

from src.accounting import load_accounting_index
from src.bc_pdf_generator import generate_all_bc_pdfs
from src.database import ensure_lot3_tables, ensure_lot_column, get_connection
from src.generate_data import lot_checksum
from src.pdf_generator import _load_facture, build_pdf
from src.pieges_lot3 import (
    AMOUNT_NOTES,
    SEED_LOT3,
    apply_scans,
    assert_specs,
    build_lot3,
    build_verite,
    evaluate_lot3,
    lot3_checksum,
    pdf_payload,
    persist_lot3,
    resolve_filenames,
    verify_references,
)

ROOT = Path(__file__).resolve().parent


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _combined_hash(paths: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in sorted(paths, key=lambda item: item.name.lower()):
        digest.update(path.name.encode("utf-8"))
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _lot12_pdfs(conn, factures_dir: Path, bc_dir: Path) -> list[Path]:
    paths: list[Path] = []
    for row in conn.execute("SELECT numero FROM factures WHERE lot IN (1, 2) ORDER BY numero"):
        paths.append(factures_dir / f"{row['numero']}.pdf")
    for row in conn.execute(
        "SELECT numero FROM bons_commande WHERE lot IN (1, 2) ORDER BY numero"
    ):
        paths.append(bc_dir / f"{row['numero']}.pdf")
    missing = [path.name for path in paths if not path.exists()]
    if missing:
        raise RuntimeError(f"{len(missing)} PDF lots 1-2 manquants, ex. {missing[0]}")
    if len(paths) != 600:
        raise RuntimeError(f"{len(paths)} PDF lots 1-2, 600 attendus")
    return paths


def _protected_names(conn) -> set[str]:
    names = {
        f"{row['numero']}.pdf"
        for row in conn.execute("SELECT numero FROM factures WHERE lot IN (1, 2)")
    }
    names.update(
        f"{row['numero']}.pdf"
        for row in conn.execute("SELECT numero FROM bons_commande WHERE lot IN (1, 2)")
    )
    return names


def _under(base: Path, path: Path) -> bool:
    try:
        path.resolve().relative_to(base.resolve())
        return True
    except ValueError:
        return False


def delete_lot3(conn, factures_dir: Path, bc_dir: Path) -> list[Path]:
    """Efface le lot 3 de la base, sans valider, et rend ses PDF à supprimer ensuite.

    Rien n'est définitif tant que le nouveau lot 3 n'est pas construit : en cas d'erreur,
    l'ancien reste entier, en base comme sur le disque.
    """
    protected = _protected_names(conn)
    targets: list[Path] = []
    tables = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    if "pieges_factures" in tables:
        for row in conn.execute("SELECT pdf_path FROM pieges_factures"):
            if not row["pdf_path"]:
                continue
            # Ne jamais suivre un chemin absolu hors du dossier courant :
            # on ne garde que le nom de fichier sous output/factures/.
            targets.append(factures_dir / Path(row["pdf_path"]).name)
    if "bons_commande" in tables:
        for row in conn.execute("SELECT numero FROM bons_commande WHERE lot = 3"):
            targets.append(bc_dir / f"{row['numero']}.pdf")
    a_supprimer: list[Path] = []
    seen: set[Path] = set()
    for path in targets:
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        if path.name in protected:
            raise RuntimeError(f"refus de supprimer un PDF des lots 1-2 : {path.name}")
        if not (_under(factures_dir, path) or _under(bc_dir, path)):
            raise RuntimeError(f"refus de supprimer hors output/ courant : {path}")
        if path.exists():
            a_supprimer.append(path)
    if "pieges_tva_facture" in tables:
        conn.execute("DELETE FROM pieges_tva_facture")
    if "pieges_lignes_facture" in tables:
        conn.execute("DELETE FROM pieges_lignes_facture")
    if "pieges_factures" in tables:
        conn.execute("DELETE FROM pieges_factures")
    if "fournisseurs_pieges" in tables:
        conn.execute("DELETE FROM fournisseurs_pieges")
    if "bons_commande" in tables:
        bc_ids = [row[0] for row in conn.execute("SELECT id FROM bons_commande WHERE lot = 3")]
        if bc_ids:
            marks = ",".join("?" * len(bc_ids))
            conn.execute(
                f"DELETE FROM lignes_bon_commande WHERE bon_commande_id IN ({marks})",
                bc_ids,
            )
            conn.execute(f"DELETE FROM bons_commande WHERE id IN ({marks})", bc_ids)
    return a_supprimer


def _pdf_text(path: Path) -> str:
    return "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)


def _render_factures(conn, built, client: dict, factures_dir: Path) -> int:
    del conn
    factures_dir.mkdir(parents=True, exist_ok=True)
    for item in built:
        path = factures_dir / item.pdf_name
        build_pdf(pdf_payload(item, client), path)
        if item.spec.rendu != "scan" and "None" in _pdf_text(path):
            raise RuntimeError(f"« None » imprimé dans {path.name}")
    apply_scans(built, factures_dir)
    return len(built)


def _non_regression(conn, factures_dir: Path) -> list[str]:
    samples = []
    samples.append(
        conn.execute("SELECT id, numero FROM factures WHERE lot = 1 ORDER BY id LIMIT 1").fetchone()
    )
    samples.append(
        conn.execute("SELECT id, numero FROM factures WHERE lot = 2 ORDER BY id LIMIT 1").fetchone()
    )
    samples.append(
        conn.execute(
            """
            SELECT f.id, f.numero
            FROM factures f
            JOIN fournisseurs fo ON fo.id = f.fournisseur_id
            WHERE fo.template_style IN (
                'L02_banner_top', 'L06_compact_dense', 'L09_dual_band',
                'L12_stacked_meta', 'L19_vivid_table'
            )
            ORDER BY f.id
            LIMIT 1
            """
        ).fetchone()
    )
    checked: list[str] = []
    with tempfile.TemporaryDirectory(prefix="dibou-lot3-nr-") as tmp:
        tmp_dir = Path(tmp)
        for row in samples:
            if row is None:
                raise RuntimeError("échantillon de non-régression introuvable")
            original = factures_dir / f"{row['numero']}.pdf"
            regenerated = tmp_dir / f"{row['numero']}.pdf"
            # Les PDF des lots 1-2 ont été produits sans invariant.
            rl_config.invariant = 0
            try:
                build_pdf(_load_facture(conn, int(row["id"])), regenerated)
            finally:
                rl_config.invariant = 1
            old = _pdf_text(original)
            new = _pdf_text(regenerated)
            if old == new:
                checked.append(str(row["numero"]))
                continue
            if " ".join(old.split()) == " ".join(new.split()):
                checked.append(f"{row['numero']} (identique hors saut de ligne pypdf)")
                continue
            raise RuntimeError(f"texte PDF différent pour {row['numero']}")
    return checked


def _print_table(verite: dict) -> None:
    print(
        f"{'id':<4} {'numero':<22} {'criteres':<28} {'non_eval':<22} "
        f"{'coul':<6} {'jeu':<5} {'ttc':>8} {'ecart':>8} {'pct':>8}"
    )
    for row in verite["factures"]:
        criteres = ",".join(f"{key}:{value}" for key, value in row["criteres"].items()) or "-"
        skipped = ",".join(row["criteres_non_evalues"]) or "-"
        ecart = "-" if row["ecart_ttc"] is None else f"{row['ecart_ttc']:.2f}"
        pct = "-" if row["ecart_pct"] is None else f"{row['ecart_pct']:.4f}"
        numero = row["numero_imprime"] or "-"
        print(
            f"{row['piege_id']:<4} {numero:<22} {criteres:<28} {skipped:<22} "
            f"{row['couleur_attendue']:<6} {row['jeu']:<5} {row['ttc_imprime']:8.2f} "
            f"{ecart:>8} {pct:>8}"
        )


def main() -> None:
    assert_specs()
    data_dir = ROOT / "data"
    db_path = data_dir / "factures.db"
    factures_dir = ROOT / "output" / "factures"
    bc_dir = ROOT / "output" / "bons_commande"
    if not db_path.exists():
        raise SystemExit(f"Base absente : {db_path}")

    conn = get_connection(db_path)
    ensure_lot_column(conn)
    ensure_lot3_tables(conn)
    verify_references(conn)

    checksum_lot1_before = lot_checksum(conn, lot=1)
    checksum_lot2_before = lot_checksum(conn, lot=2)
    lot12_paths = _lot12_pdfs(conn, factures_dir, bc_dir)
    pdf_before = _combined_hash(lot12_paths)
    anciens_pdf = delete_lot3(conn, factures_dir, bc_dir)

    rng = random.Random(SEED_LOT3)
    built, unknown = build_lot3(conn, rng)
    resolve_filenames(built, conn)

    client_row = conn.execute("SELECT * FROM clients ORDER BY id LIMIT 1").fetchone()
    if client_row is None:
        raise RuntimeError("client absent")
    client = {key: client_row[key] for key in client_row.keys()}
    manager_ids = [int(row["id"]) for row in conn.execute("SELECT id FROM managers ORDER BY id")]
    accounting = load_accounting_index(conn)
    persist_lot3(conn, built, unknown, int(client_row["id"]), manager_ids, accounting, factures_dir)
    for path in anciens_pdf:
        path.unlink()
    print(f"Lot 3 précédent retiré : {len(anciens_pdf)} PDF")

    print(f"PDF factures lot 3 → {factures_dir}")
    n_fa = _render_factures(conn, built, client, factures_dir)
    print(f"  {n_fa} PDF factures")
    print(f"PDF bons de commande lot 3 → {bc_dir}")
    n_bc = generate_all_bc_pdfs(conn, bc_dir, lot=3)
    print(f"  {n_bc} PDF bons de commande")
    if n_bc != 25:
        raise RuntimeError(f"{n_bc} BC PDF, 25 attendus")
    # Chemins relatifs à facture_pdf/ (generate_all_bc_pdfs écrit encore un absolu).
    conn.execute(
        """
        UPDATE bons_commande
        SET pdf_path = 'output/bons_commande/' || numero || '.pdf'
        WHERE lot = 3
        """
    )
    conn.commit()

    evals = evaluate_lot3(conn)
    print("Isolement : 30/30")
    verite = build_verite(built, evals)
    verite_path = data_dir / "lot3_verite.json"
    verite_path.write_text(json.dumps(verite, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    checksum_lot1_after = lot_checksum(conn, lot=1)
    checksum_lot2_after = lot_checksum(conn, lot=2)
    pdf_after = _combined_hash(lot12_paths)
    if checksum_lot1_before != checksum_lot1_after or checksum_lot2_before != checksum_lot2_after:
        raise RuntimeError("somme de contrôle des lots 1 ou 2 modifiée")
    if pdf_before != pdf_after:
        raise RuntimeError("PDF des lots 1-2 modifiés")

    checked = _non_regression(conn, factures_dir)
    print("Non-régression texte : " + ", ".join(checked))

    lot3_paths = [factures_dir / item.pdf_name for item in built]
    lot3_paths.extend(
        bc_dir / f"{item.bc.numero}.pdf" for item in built if item.bc is not None
    )
    missing_lot3 = [path.name for path in lot3_paths if not path.exists()]
    if missing_lot3:
        raise RuntimeError(f"PDF lot 3 manquants : {missing_lot3}")
    if len(lot3_paths) != 55:
        raise RuntimeError(f"{len(lot3_paths)} PDF lot 3, 55 attendus")

    report = {
        "graine": SEED_LOT3,
        "checksum_lot1_before": checksum_lot1_before,
        "checksum_lot1_after": checksum_lot1_after,
        "checksum_lot2_before": checksum_lot2_before,
        "checksum_lot2_after": checksum_lot2_after,
        "sha256_pdfs_lots12_before": pdf_before,
        "sha256_pdfs_lots12_after": pdf_after,
        "checksum_lot3": lot3_checksum(conn),
        "sha256_lot3_verite": _sha256(verite_path),
        "sha256_pdfs_lot3": _combined_hash(lot3_paths),
        "n_factures": 30,
        "n_bc": 25,
        "isolation": "30/30",
        "non_regression_pdf": checked,
        "ajustements_montants": AMOUNT_NOTES,
        "lot1_count": conn.execute("SELECT COUNT(*) AS c FROM factures WHERE lot = 1").fetchone()["c"],
        "lot2_count": conn.execute("SELECT COUNT(*) AS c FROM factures WHERE lot = 2").fetchone()["c"],
    }
    report_path = data_dir / "lot3_report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"Checksum lot 1 : {checksum_lot1_after}")
    print(f"Checksum lot 2 : {checksum_lot2_after}")
    print(f"SHA256 600 PDF lots 1-2 : {pdf_after}")
    print(f"Checksum lot 3 : {report['checksum_lot3']}")
    print(f"SHA256 lot3_verite.json : {report['sha256_lot3_verite']}")
    print(f"SHA256 55 PDF lot 3 : {report['sha256_pdfs_lot3']}")
    _print_table(verite)
    print(f"Vérité : {verite_path}")
    print(f"Rapport : {report_path}")
    conn.close()
    print("Terminé.")


if __name__ == "__main__":
    main()
