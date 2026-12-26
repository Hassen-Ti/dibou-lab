"""Ajoute le lot 5 : 20 mails de test à ne jamais regarder avant un run final.

Affiche seulement des comptes et des sommes de contrôle, jamais le contenu des mails.
Mode d'emploi : docs/jeu_test_lot5.md.
"""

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
from src.database import ensure_lot4_tables, get_connection
from src.generate_data import lot_checksum
from src.pdf_generator import build_pdf
from src.pieges_lot3 import lot3_checksum
from src.pieges_lot4 import (
    build_pdf_payload_lot4,
    build_verite_lot4,
    lot4_checksum,
    persist_lot4,
)
from src.pieges_lot5 import SEED_LOT5, build_lot5


def exiger_lot4_complet(conn, lot4_verite: dict) -> None:
    """Refuse de construire sur un lot 4 absent, partiel ou différent de sa vérité."""
    en_base: set[tuple[str, str]] = set()
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'lot4_mails'").fetchone():
        en_base = {tuple(r) for r in conn.execute("SELECT piege_id, message_id FROM lot4_mails")}
    attendu = {(m["piege_id"], m["message_id"]) for m in lot4_verite.get("mails") or []}
    if len(en_base) != 20 or en_base != attendu:
        raise SystemExit(
            f"Lot 4 incomplet en base ({len(en_base)}/20 mails) ou différent de lot4_verite.json. "
            "Relancer d'abord generate_lot4.py."
        )


def _sommes(conn) -> tuple[str, ...]:
    return lot_checksum(conn, 1), lot_checksum(conn, 2), lot3_checksum(conn), lot4_checksum(conn)


def effacer_lot5(conn, factures_dir: Path, bc_dir: Path) -> list[Path]:
    """Efface le lot 5 de la base, sans valider, et rend ses PDF à supprimer ensuite."""
    pdfs = [
        factures_dir / Path(r["pdf_path"]).name for r in conn.execute("SELECT pdf_path FROM lot5_pieces")
    ]
    pdfs += [
        bc_dir / f"{r['numero']}.pdf" for r in conn.execute("SELECT numero FROM bons_commande WHERE lot = 5")
    ]
    for table in ("lot5_tva", "lot5_lignes", "lot5_pieces", "lot5_mails"):
        conn.execute(f"DELETE FROM {table}")
    conn.execute(
        "DELETE FROM lignes_bon_commande WHERE bon_commande_id IN (SELECT id FROM bons_commande WHERE lot = 5)"
    )
    conn.execute("DELETE FROM bons_commande WHERE lot = 5")
    return [p for p in pdfs if p.exists()]


def main() -> int:
    data_dir = ROOT / "data"
    db_path = data_dir / "factures.db"
    factures_dir = ROOT / "output" / "factures"
    bc_dir = ROOT / "output" / "bons_commande"
    if not db_path.exists():
        raise SystemExit(f"Base absente : {db_path}")

    conn = get_connection(db_path)
    exiger_lot4_complet(conn, json.loads((data_dir / "lot4_verite.json").read_text(encoding="utf-8")))
    ensure_lot4_tables(conn, lot=5)
    avant = _sommes(conn)

    anciens_pdf = effacer_lot5(conn, factures_dir, bc_dir)
    mails = build_lot5(conn)
    persist_lot4(conn, mails, factures_dir, bc_dir, lot=5)
    for path in anciens_pdf:
        path.unlink()

    n_pieces = 0
    for m in mails:
        for p in m.pieces:
            build_pdf(build_pdf_payload_lot4(conn, p), factures_dir / p.pdf_filename)
            n_pieces += 1
    n_bc = generate_all_bc_pdfs(conn, bc_dir, lot=5)

    if _sommes(conn) != avant:
        raise RuntimeError("Les lots 1 à 4 ont été modifiés")

    verite_path = data_dir / "lot5_verite.json"
    verite = build_verite_lot4(mails, lot=5, graine=SEED_LOT5)
    verite_path.write_text(json.dumps(verite, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    report = {
        "graine": SEED_LOT5,
        "lot5_mails": len(mails),
        "lot5_pieces_pdf": n_pieces,
        "lot5_bc": n_bc,
        "checksum_lot5": lot4_checksum(conn, lot=5),
        "sha256_lot5_verite": hashlib.sha256(verite_path.read_bytes()).hexdigest(),
    }
    (data_dir / "lot5_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    conn.close()
    print(f"Lot 5 généré : {len(mails)} mails, {n_pieces} PDF, {n_bc} BC")
    print(f"Checksum lot 5 : {report['checksum_lot5']}")
    print("Ne pas ouvrir son contenu avant le run final (docs/jeu_test_lot5.md).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
