"""Chargement unifié de la vérité terrain v0.4 (lots 1 à 4 : 350 mails, 351 pièces ; lot 5 en plus).

CE MODULE EST LE SEUL LECTEUR AUTORISÉ de `factures.db`, `lot3_verite.json`,
`lot4_verite.json`, `lot5_verite.json` et `verite_v04_lots123.json`.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT_DIR / "facture_pdf" / "data"


@dataclass(frozen=True)
class AttenduPiece:
    cle: str  # "<message_id>#<piece_index>" ou "<message_id>#none"
    id_cas: str  # FA-xxx, P01..P30, Q01..Q20, R01..R20
    lot: int
    jeu: str  # "lots_1_2", "lot_3_dev", "lot_3_test", "lot_4_dev", "lot_4_test", "lot_5_test"
    message_id: str
    piece_index: int | None
    type_mail: str
    couleur_attendue: str  # "vert" | "orange" | "rouge" | "sans_objet"
    verdict_principal: str
    verdicts_autorises: tuple[str, ...]
    c12_attendu: str
    ecriture_attendue: str
    mail_sortant_attendu: dict[str, str] | None  # {"type": ..., "destinataire": ...} ou None
    proposition_reglement: str | None = None
    fournisseur_id: int | None = None
    total_ttc: float | None = None
    layout: str = ""
    criteres: dict[str, str] = field(default_factory=dict)
    facture_citee: str | None = None
    remplace_facture: str | None = None


def _norm_mid(mid: str) -> str:
    s = (mid or "").strip().lower()
    if not s:
        return ""
    if not s.startswith("<"):
        s = f"<{s}"
    if not s.endswith(">"):
        s = f"{s}>"
    return s


def cle_piece(message_id: str, piece_index: int | None) -> str:
    idx = "none" if piece_index is None else str(int(piece_index))
    return f"{_norm_mid(message_id)}#{idx}"


def _norm_mail_sortant(raw: Any) -> dict[str, str] | None:
    if not raw or raw == "aucun":
        return None
    if isinstance(raw, dict) and raw.get("type"):
        return {
            "type": str(raw["type"]),
            "destinataire": str(raw.get("destinataire") or "").strip().lower(),
        }
    return None


def charger_verite(data_dir: Path = DATA_DIR) -> list[AttenduPiece]:
    """Charge la vérité v0.4 : 351 unités pour les lots 1 à 4, puis le lot 5 s'il existe."""
    overlay_path = data_dir / "verite_v04_lots123.json"
    lot3_path = data_dir / "lot3_verite.json"
    lot4_path = data_dir / "lot4_verite.json"
    lot5_path = data_dir / "lot5_verite.json"
    db_path = data_dir / "factures.db"

    overlay_by_mid: dict[str, dict[str, Any]] = {}
    if overlay_path.exists():
        ov = json.loads(overlay_path.read_text(encoding="utf-8"))
        for m in ov.get("mails") or []:
            overlay_by_mid[_norm_mid(m["message_id"])] = m

    attendus: list[AttenduPiece] = []

    # 1. Lots 1 et 2 depuis factures.db
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT fa.numero, fa.lot, fa.fournisseur_id, fa.total_ttc,
                   fo.email, fo.template_style AS layout
            FROM factures fa
            JOIN fournisseurs fo ON fo.id = fa.fournisseur_id
            WHERE fa.lot IN (1, 2)
            ORDER BY fa.date_emission, fa.id
            """
        ).fetchall()
        for r in rows:
            domain = str(r["email"]).split("@")[-1].strip().lower()
            mid = _norm_mid(f"{str(r['numero']).strip().lower()}@{domain}")
            ov = overlay_by_mid.get(mid, {})
            attendus.append(
                AttenduPiece(
                    cle=cle_piece(mid, 0),
                    id_cas=str(r["numero"]),
                    lot=int(r["lot"]),
                    jeu="lots_1_2",
                    message_id=mid,
                    piece_index=0,
                    type_mail=str(ov.get("type_mail") or "FACTURE"),
                    couleur_attendue="vert",
                    verdict_principal="OK",
                    verdicts_autorises=("OK",),
                    c12_attendu=str(ov.get("c12_attendu") or "vert"),
                    ecriture_attendue=str(ov.get("ecriture_attendue") or "brouillon_comptabilise"),
                    mail_sortant_attendu=_norm_mail_sortant(ov.get("mail_sortant_attendu")),
                    proposition_reglement=ov.get("proposition_reglement"),
                    fournisseur_id=int(r["fournisseur_id"]),
                    total_ttc=round(float(r["total_ttc"]), 2),
                    layout=str(r["layout"] or ""),
                    criteres={},
                )
            )
    finally:
        conn.close()

    # 2. Lot 3 depuis lot3_verite.json + surcouche v0.4
    lot3 = json.loads(lot3_path.read_text(encoding="utf-8"))
    for f in lot3.get("factures") or []:
        mid = _norm_mid(f["message_id"])
        ov = overlay_by_mid.get(mid, {})
        jeu = "lot_3_dev" if f.get("jeu") == "dev" else "lot_3_test"
        couleur = str(ov.get("couleur_attendue") or f.get("couleur_attendue") or "rouge")
        c12 = str(ov.get("c12_attendu") or "vert")
        vp = str(f.get("verdict_principal") or "OK")
        vs = tuple(f.get("verdicts") or [vp])
        attendus.append(
            AttenduPiece(
                cle=cle_piece(mid, 0),
                id_cas=str(f["piege_id"]),
                lot=3,
                jeu=jeu,
                message_id=mid,
                piece_index=0,
                type_mail=str(ov.get("type_mail") or "FACTURE"),
                couleur_attendue=couleur,
                verdict_principal=vp,
                verdicts_autorises=vs,
                c12_attendu=c12,
                ecriture_attendue=str(
                    ov.get("ecriture_attendue")
                    or ("brouillon_comptabilise" if couleur == "vert" else "brouillon")
                ),
                mail_sortant_attendu=_norm_mail_sortant(ov.get("mail_sortant_attendu")),
                proposition_reglement=ov.get("proposition_reglement"),
                fournisseur_id=f.get("fournisseur_id"),
                total_ttc=round(float(f["total_ttc"]), 2) if f.get("total_ttc") is not None else None,
                layout=str(f.get("layout") or ""),
                criteres=dict(f.get("criteres") or {}),
            )
        )

    # 3. Lot 4, puis lot 5 s'il a été généré (même format)
    mails: list[tuple[int, dict[str, Any]]] = []
    for lot, chemin in ((4, lot4_path), (5, lot5_path)):
        if lot == 4 or chemin.exists():
            contenu = json.loads(chemin.read_text(encoding="utf-8"))
            mails += [(lot, m) for m in contenu.get("mails") or []]
    for lot, m in mails:
        mid = _norm_mid(m["message_id"])
        jeu = f"lot_{lot}_dev" if m.get("jeu") == "dev" else f"lot_{lot}_test"
        pieces = m.get("pieces") or []
        if not pieces:
            couleur = str(m.get("couleur_attendue") or "sans_objet")
            vp = str(m.get("verdict_principal") or "NON_FACTURE")
            vs = tuple(m.get("verdicts") or [vp])
            attendus.append(
                AttenduPiece(
                    cle=cle_piece(mid, None),
                    id_cas=str(m["piege_id"]),
                    lot=lot,
                    jeu=jeu,
                    message_id=mid,
                    piece_index=None,
                    type_mail=str(m.get("type_mail") or "NON_FACTURE"),
                    couleur_attendue=couleur,
                    verdict_principal=vp,
                    verdicts_autorises=vs,
                    c12_attendu=str(m.get("c12_attendu") or "vert"),
                    ecriture_attendue=str(m.get("ecriture_attendue") or "aucune"),
                    mail_sortant_attendu=_norm_mail_sortant(m.get("mail_sortant_attendu")),
                    proposition_reglement=m.get("proposition_reglement"),
                    fournisseur_id=m.get("fournisseur_id"),
                    facture_citee=m.get("facture_citee"),
                )
            )
        else:
            for idx, p in enumerate(pieces):
                couleur = str(p.get("couleur_attendue") or m.get("couleur_attendue") or "sans_objet")
                vp = str(p.get("verdict_principal") or m.get("verdict_principal") or "OK")
                vs = tuple(p.get("verdicts") or m.get("verdicts") or [vp])
                attendus.append(
                    AttenduPiece(
                        cle=cle_piece(mid, idx),
                        id_cas=f"{m['piege_id']}" if len(pieces) == 1 else f"{m['piege_id']}_P{idx + 1}",
                        lot=lot,
                        jeu=jeu,
                        message_id=mid,
                        piece_index=idx,
                        type_mail=str(m.get("type_mail") or "FACTURE"),
                        couleur_attendue=couleur,
                        verdict_principal=vp,
                        verdicts_autorises=vs,
                        c12_attendu=str(m.get("c12_attendu") or "vert"),
                        ecriture_attendue=str(p.get("ecriture_attendue") or m.get("ecriture_attendue") or "aucune"),
                        mail_sortant_attendu=_norm_mail_sortant(m.get("mail_sortant_attendu")),
                        proposition_reglement=p.get("proposition_reglement") or m.get("proposition_reglement"),
                        fournisseur_id=m.get("fournisseur_id"),
                        total_ttc=round(float(p["total_ttc"]), 2) if p.get("total_ttc") is not None else None,
                        criteres=dict(p.get("criteres") or {}),
                        facture_citee=p.get("facture_citee") or m.get("facture_citee"),
                        remplace_facture=p.get("remplace_facture"),
                    )
                )

    return attendus
