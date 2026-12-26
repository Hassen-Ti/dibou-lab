"""Ajoute le lot 4 (20 mails pièges, matrice v0.4) sans modifier les lots 1 à 3."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import reportlab.rl_config as rl_config

rl_config.invariant = 1

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from src.bc_pdf_generator import generate_all_bc_pdfs
from src.database import ensure_lot4_tables, ensure_lot_column, get_connection
from src.generate_data import lot_checksum
from src.pdf_generator import build_pdf
from src.pieges_lot3 import lot3_checksum
from src.pieges_lot4 import (
    SEED_LOT4,
    build_lot4,
    build_pdf_payload_lot4,
    build_verite_lot4,
    build_verite_v04_lots123,
    lot4_checksum,
    persist_lot4,
)


def _combined_hash(paths: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in sorted(paths, key=lambda item: item.name.lower()):
        digest.update(path.name.encode("utf-8"))
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _lots123_pdfs(conn, factures_dir: Path, bc_dir: Path) -> tuple[list[Path], list[Path]]:
    lot12: list[Path] = []
    for row in conn.execute("SELECT numero FROM factures WHERE lot IN (1, 2) ORDER BY numero"):
        lot12.append(factures_dir / f"{row['numero']}.pdf")
    for row in conn.execute("SELECT numero FROM bons_commande WHERE lot IN (1, 2) ORDER BY numero"):
        lot12.append(bc_dir / f"{row['numero']}.pdf")
    lot3: list[Path] = []
    for row in conn.execute("SELECT pdf_path FROM pieges_factures ORDER BY piege_id"):
        lot3.append(factures_dir / Path(row["pdf_path"]).name)
    for row in conn.execute("SELECT numero FROM bons_commande WHERE lot = 3 ORDER BY numero"):
        lot3.append(bc_dir / f"{row['numero']}.pdf")
    return lot12, lot3


def exiger_lot3_complet(conn, lot3_verite: dict) -> None:
    """Refuse de construire sur un lot 3 absent, partiel ou différent de sa vérité."""
    en_base: set[tuple[str, str]] = set()
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'pieges_factures'").fetchone():
        en_base = {
            (r["piege_id"], r["numero_imprime"] or "")
            for r in conn.execute("SELECT piege_id, numero_imprime FROM pieges_factures")
        }
    attendu = {
        (f["piege_id"], f["numero_imprime"] or "") for f in lot3_verite.get("factures") or []
    }
    n_bc = conn.execute("SELECT COUNT(*) FROM bons_commande WHERE lot = 3").fetchone()[0]
    if len(en_base) != 30 or n_bc != 25 or en_base != attendu:
        raise SystemExit(
            f"Lot 3 incomplet en base ({len(en_base)}/30 factures, {n_bc}/25 BC) ou différent de "
            "lot3_verite.json. Relancer d'abord generate_lot3.py."
        )


def delete_lot4(conn, factures_dir: Path, bc_dir: Path) -> list[Path]:
    """Efface le lot 4 de la base, sans valider, et rend ses PDF à supprimer ensuite."""
    tables = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    protected = {
        f"{r['numero']}.pdf" for r in conn.execute("SELECT numero FROM factures")
    }
    protected.update(
        f"{r['numero']}.pdf"
        for r in conn.execute("SELECT numero FROM bons_commande WHERE lot <= 3")
    )
    if "pieges_factures" in tables:
        protected.update(
            Path(r["pdf_path"]).name
            for r in conn.execute("SELECT pdf_path FROM pieges_factures")
            if r["pdf_path"]
        )

    targets: list[Path] = []
    if "lot4_pieces" in tables:
        for r in conn.execute("SELECT pdf_path FROM lot4_pieces"):
            if r["pdf_path"]:
                targets.append(factures_dir / Path(r["pdf_path"]).name)
    for r in conn.execute("SELECT numero FROM bons_commande WHERE lot = 4"):
        targets.append(bc_dir / f"{r['numero']}.pdf")

    a_supprimer: list[Path] = []
    for path in sorted(set(targets)):
        if path.name in protected:
            raise RuntimeError(f"Refus de supprimer un PDF protégé des lots 1-3 : {path.name}")
        if path.exists():
            a_supprimer.append(path)

    if "lot4_tva" in tables:
        conn.execute("DELETE FROM lot4_tva")
    if "lot4_lignes" in tables:
        conn.execute("DELETE FROM lot4_lignes")
    if "lot4_pieces" in tables:
        conn.execute("DELETE FROM lot4_pieces")
    if "lot4_mails" in tables:
        conn.execute("DELETE FROM lot4_mails")
    conn.execute(
        "DELETE FROM lignes_bon_commande WHERE bon_commande_id IN (SELECT id FROM bons_commande WHERE lot = 4)"
    )
    conn.execute("DELETE FROM bons_commande WHERE lot = 4")
    return a_supprimer


def main() -> int:
    data_dir = ROOT / "data"
    db_path = data_dir / "factures.db"
    factures_dir = ROOT / "output" / "factures"
    bc_dir = ROOT / "output" / "bons_commande"
    lot3_verite_path = data_dir / "lot3_verite.json"

    if not db_path.exists():
        raise SystemExit(f"Base absente : {db_path}")
    if not lot3_verite_path.exists():
        raise SystemExit(f"Vérité lot 3 absente : {lot3_verite_path}")

    lot3_verite = json.loads(lot3_verite_path.read_text(encoding="utf-8"))
    conn = get_connection(db_path)
    ensure_lot_column(conn)
    exiger_lot3_complet(conn, lot3_verite)
    ensure_lot4_tables(conn)

    # Checksums AVANT
    c1_before = lot_checksum(conn, 1)
    c2_before = lot_checksum(conn, 2)
    c3_before = lot3_checksum(conn)
    lot12_pdfs, lot3_pdfs = _lots123_pdfs(conn, factures_dir, bc_dir)
    sha12_before = _combined_hash(lot12_pdfs)
    sha3_before = _combined_hash(lot3_pdfs)

    anciens_pdf = delete_lot4(conn, factures_dir, bc_dir)
    mails = build_lot4(conn)
    persist_lot4(conn, mails, factures_dir, bc_dir)
    for path in anciens_pdf:
        path.unlink()
    if anciens_pdf:
        print(f"Lot 4 précédent retiré : {len(anciens_pdf)} PDF")

    # Génération PDF pièces lot 4
    n_pieces = 0
    lot4_pdf_paths: list[Path] = []
    for m in mails:
        for p in m.pieces:
            payload = build_pdf_payload_lot4(conn, p)
            out_path = factures_dir / p.pdf_filename
            build_pdf(payload, out_path)
            lot4_pdf_paths.append(out_path)
            n_pieces += 1

    # Génération PDF BC lot 4
    n_bc = generate_all_bc_pdfs(conn, bc_dir, lot=4)
    for row in conn.execute("SELECT numero FROM bons_commande WHERE lot = 4 ORDER BY numero"):
        lot4_pdf_paths.append(bc_dir / f"{row['numero']}.pdf")

    # Vérité lot 4 + surcouche v0.4 lots 1-3
    verite_lot4 = build_verite_lot4(mails)
    verite_lot4_path = data_dir / "lot4_verite.json"
    verite_lot4_path.write_text(
        json.dumps(verite_lot4, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    verite_v04 = build_verite_v04_lots123(conn, lot3_verite)
    verite_v04_path = data_dir / "verite_v04_lots123.json"
    verite_v04_path.write_text(
        json.dumps(verite_v04, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    # Checksums APRÈS
    c1_after = lot_checksum(conn, 1)
    c2_after = lot_checksum(conn, 2)
    c3_after = lot3_checksum(conn)
    sha12_after = _combined_hash(lot12_pdfs)
    sha3_after = _combined_hash(lot3_pdfs)
    if (c1_before, c2_before, c3_before, sha12_before, sha3_before) != (
        c1_after,
        c2_after,
        c3_after,
        sha12_after,
        sha3_after,
    ):
        raise RuntimeError("RÉGRESSION DÉTECTÉE sur les lots 1 à 3 !")

    c4 = lot4_checksum(conn)
    sha4_pdfs = _combined_hash(lot4_pdf_paths)
    sha_verite4 = hashlib.sha256(verite_lot4_path.read_bytes()).hexdigest()
    sha_v04 = hashlib.sha256(verite_v04_path.read_bytes()).hexdigest()

    report = {
        "graine": SEED_LOT4,
        "lot4_mails": len(mails),
        "lot4_pieces_pdf": n_pieces,
        "lot4_bc": n_bc,
        "checksum_lot1": c1_after,
        "checksum_lot2": c2_after,
        "checksum_lot3": c3_after,
        "checksum_lot4": c4,
        "sha256_pdfs_lot4": sha4_pdfs,
        "sha256_lot4_verite": sha_verite4,
        "sha256_verite_v04_lots123": sha_v04,
    }
    report_path = data_dir / "lot4_report.json"
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    print(f"Lot 4 généré : {len(mails)} mails, {n_pieces} PDF pièces, {n_bc} BC")
    print(f"Checksum lot 1 (inchangé) : {c1_after}")
    print(f"Checksum lot 2 (inchangé) : {c2_after}")
    print(f"Checksum lot 3 (inchangé) : {c3_after}")
    print(f"SHA256 600 PDF lots 1-2   : {sha12_after}")
    print(f"SHA256 55 PDF lot 3       : {sha3_after}")
    print(f"Checksum lot 4            : {c4}")
    print(f"SHA256 PDF lot 4          : {sha4_pdfs}")
    print(f"SHA256 lot4_verite.json   : {sha_verite4}")
    print(f"SHA256 verite_v04_lots123 : {sha_v04}")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
