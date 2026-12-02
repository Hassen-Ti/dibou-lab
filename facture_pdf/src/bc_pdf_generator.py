"""Génération des PDF de bons de commande à partir de la base."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

NATURE_LABEL = {
    "biens": "Livraison de biens",
    "services": "Prestation de services",
    "mixte": "Opération mixte (biens et services)",
}

PRIMARY = colors.HexColor("#0F172A")
ACCENT = colors.HexColor("#2563EB")
SOFT = colors.HexColor("#EFF6FF")
TEXT = colors.HexColor("#1E293B")


def _fmt_eur(amount: float) -> str:
    s = f"{amount:,.2f}".replace(",", " ").replace(".", ",")
    return f"{s} €"


def _fmt_date(iso: str) -> str:
    y, m, d = iso.split("-")
    return f"{d}/{m}/{y}"


def _fmt_qty(q: float) -> str:
    if q == int(q):
        return str(int(q))
    return f"{q:.2f}".replace(".", ",")


def _styles() -> dict:
    base = getSampleStyleSheet()
    return {
        "brand": ParagraphStyle(
            "BCBrand", parent=base["Normal"], fontSize=14,
            textColor=PRIMARY, fontName="Helvetica-Bold", leading=18,
        ),
        "title": ParagraphStyle(
            "BCTitle", parent=base["Normal"], fontSize=18,
            textColor=ACCENT, fontName="Helvetica-Bold", alignment=TA_RIGHT,
        ),
        "h2": ParagraphStyle(
            "BCH2", parent=base["Normal"], fontSize=10,
            textColor=PRIMARY, fontName="Helvetica-Bold", spaceBefore=6, spaceAfter=3,
        ),
        "normal": ParagraphStyle(
            "BCN", parent=base["Normal"], fontSize=8, textColor=TEXT, leading=11,
        ),
        "small": ParagraphStyle(
            "BCS", parent=base["Normal"], fontSize=7,
            textColor=colors.HexColor("#64748B"), leading=9,
        ),
        "cell": ParagraphStyle(
            "BCC", parent=base["Normal"], fontSize=7.5, textColor=TEXT, leading=9,
        ),
        "cell_r": ParagraphStyle(
            "BCCR", parent=base["Normal"], fontSize=7.5, textColor=TEXT,
            alignment=TA_RIGHT, leading=9,
        ),
        "cell_c": ParagraphStyle(
            "BCCC", parent=base["Normal"], fontSize=7.5, textColor=TEXT,
            alignment=TA_CENTER, leading=9,
        ),
        "sign": ParagraphStyle(
            "BCSign", parent=base["Normal"], fontSize=8, textColor=TEXT,
            alignment=TA_CENTER, leading=11,
        ),
    }


def _load_bc(conn: sqlite3.Connection, bc_id: int) -> dict:
    bc = conn.execute("SELECT * FROM bons_commande WHERE id = ?", (bc_id,)).fetchone()
    if bc is None:
        raise ValueError(f"Bon de commande {bc_id} introuvable")
    fo = conn.execute(
        "SELECT * FROM fournisseurs WHERE id = ?", (bc["fournisseur_id"],)
    ).fetchone()
    cl = conn.execute(
        "SELECT * FROM clients WHERE id = ?", (bc["client_id"],)
    ).fetchone()
    mg = conn.execute(
        "SELECT * FROM managers WHERE id = ?", (bc["manager_id"],)
    ).fetchone()
    lignes = conn.execute(
        "SELECT * FROM lignes_bon_commande WHERE bon_commande_id = ? ORDER BY ordre",
        (bc_id,),
    ).fetchall()
    fa = conn.execute(
        "SELECT numero FROM factures WHERE bon_commande_id = ?", (bc_id,)
    ).fetchone()
    return {
        "bc": bc,
        "fournisseur": fo,
        "client": cl,
        "manager": mg,
        "lignes": lignes,
        "facture_numero": fa["numero"] if fa else None,
    }


def build_bc_pdf(data: dict, output_path: Path) -> None:
    bc = data["bc"]
    fo = data["fournisseur"]
    cl = data["client"]
    mg = data["manager"]
    styles = _styles()
    page_w = A4[0] - 28 * mm

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
    )
    story: list = []

    # En-tête client (émetteur du BC)
    left = Paragraph(
        f"<b>{cl['raison_sociale']}</b><br/>"
        f"{cl['adresse']}<br/>"
        f"{cl['code_postal']} {cl['ville']}<br/>"
        f"SIREN {cl['siren']}<br/>"
        f"TVA {cl['tva_intracommunautaire']}",
        styles["normal"],
    )
    right = Paragraph(
        f"BON DE COMMANDE<br/><b>N° {bc['numero']}</b><br/>"
        f"Date : {_fmt_date(bc['date_bc'])}",
        styles["title"],
    )
    header = Table([[left, right]], colWidths=[page_w * 0.55, page_w * 0.45])
    header.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BACKGROUND", (1, 0), (1, 0), SOFT),
        ("BOX", (1, 0), (1, 0), 0.8, ACCENT),
        ("TOPPADDING", (1, 0), (1, 0), 8),
        ("BOTTOMPADDING", (1, 0), (1, 0), 8),
        ("LEFTPADDING", (1, 0), (1, 0), 8),
        ("RIGHTPADDING", (1, 0), (1, 0), 8),
    ]))
    story.append(header)
    story.append(Spacer(1, 5 * mm))
    story.append(HRFlowable(width="100%", thickness=1.2, color=PRIMARY, spaceBefore=1, spaceAfter=4))

    # Manager + fournisseur
    manager_box = Paragraph(
        f"<b>Commandé par</b><br/>"
        f"{mg['prenom']} {mg['nom']}<br/>"
        f"{mg['poste']}<br/>"
        f"{mg['email']}<br/>"
        f"{mg['telephone']}",
        styles["normal"],
    )
    fournisseur_box = Paragraph(
        f"<b>Fournisseur</b><br/>"
        f"{fo['raison_sociale']} ({fo['forme_juridique']})<br/>"
        f"{fo['adresse']}<br/>"
        f"{fo['code_postal']} {fo['ville']}<br/>"
        f"SIRET {fo['siret']}<br/>"
        f"TVA {fo['tva_intracommunautaire']}<br/>"
        f"{fo['email']}",
        styles["normal"],
    )
    parties = Table(
        [[manager_box, fournisseur_box]],
        colWidths=[page_w * 0.45, page_w * 0.55],
    )
    parties.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOX", (0, 0), (0, 0), 0.5, ACCENT),
        ("BOX", (1, 0), (1, 0), 0.5, PRIMARY),
        ("BACKGROUND", (0, 0), (0, 0), SOFT),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(parties)
    story.append(Spacer(1, 4 * mm))

    story.append(Paragraph(
        f"<b>Nature de l'opération :</b> {NATURE_LABEL[bc['nature_operation']]}"
        + (
            f" — Facture associée : {data['facture_numero']}"
            if data["facture_numero"]
            else ""
        ),
        styles["normal"],
    ))
    story.append(Spacer(1, 3 * mm))

    # Lignes
    story.append(Paragraph("ARTICLES / PRESTATIONS COMMANDÉ(E)S", styles["h2"]))
    white = "#FFFFFF"
    rows = [[
        Paragraph(f"<font color='{white}'><b>Désignation</b></font>", styles["cell"]),
        Paragraph(f"<font color='{white}'><b>Qté</b></font>", styles["cell_c"]),
        Paragraph(f"<font color='{white}'><b>Unité</b></font>", styles["cell_c"]),
        Paragraph(f"<font color='{white}'><b>P.U. HT</b></font>", styles["cell_r"]),
        Paragraph(f"<font color='{white}'><b>TVA</b></font>", styles["cell_c"]),
        Paragraph(f"<font color='{white}'><b>Montant HT</b></font>", styles["cell_r"]),
    ]]
    for ligne in data["lignes"]:
        rows.append([
            Paragraph(ligne["designation"], styles["cell"]),
            Paragraph(_fmt_qty(ligne["quantite"]), styles["cell_c"]),
            Paragraph(ligne["unite"], styles["cell_c"]),
            Paragraph(_fmt_eur(ligne["prix_unitaire_ht"]), styles["cell_r"]),
            Paragraph(f"{ligne['taux_tva']:.1f} %".replace(".", ","), styles["cell_c"]),
            Paragraph(_fmt_eur(ligne["montant_ht"]), styles["cell_r"]),
        ])

    col_w = [page_w * x for x in (0.38, 0.08, 0.10, 0.14, 0.10, 0.20)]
    table = Table(rows, colWidths=col_w, repeatRows=1)
    cmds = [
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY),
        ("GRID", (0, 0), (-1, -1), 0.35, ACCENT),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
    ]
    for i in range(1, len(rows)):
        if i % 2 == 0:
            cmds.append(("BACKGROUND", (0, i), (-1, i), SOFT))
    table.setStyle(TableStyle(cmds))
    story.append(table)
    story.append(Spacer(1, 4 * mm))

    # Totaux
    tot = Table(
        [
            [Paragraph("<b>Total HT</b>", styles["cell"]),
             Paragraph(f"<b>{_fmt_eur(bc['total_ht'])}</b>", styles["cell_r"])],
            [Paragraph("<b>Total TVA</b>", styles["cell"]),
             Paragraph(_fmt_eur(bc["total_tva"]), styles["cell_r"])],
            [Paragraph(f"<font color='{white}'><b>Total TTC</b></font>", styles["cell"]),
             Paragraph(f"<font color='{white}'><b>{_fmt_eur(bc['total_ttc'])}</b></font>", styles["cell_r"])],
        ],
        colWidths=[page_w * 0.28, page_w * 0.18],
    )
    tot.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), SOFT),
        ("BACKGROUND", (0, -1), (-1, -1), ACCENT),
        ("BOX", (0, 0), (-1, -1), 0.6, PRIMARY),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, ACCENT),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    wrap = Table([[Spacer(1, 1), tot]], colWidths=[page_w * 0.54, page_w * 0.46])
    story.append(wrap)
    story.append(Spacer(1, 8 * mm))

    # Signature
    story.append(Paragraph("VALIDATION INTERNE", styles["h2"]))
    sign = Table(
        [[
            Paragraph(
                f"<b>Manager demandeur</b><br/><br/>"
                f"{mg['prenom']} {mg['nom']}<br/>"
                f"{mg['poste']}<br/><br/>"
                f"Signature : ________________",
                styles["sign"],
            ),
            Paragraph(
                f"<b>Service Achats</b><br/><br/>"
                f"{cl['raison_sociale']}<br/>"
                f"Bon émis le {_fmt_date(bc['date_bc'])}<br/><br/>"
                f"Cachet : ________________",
                styles["sign"],
            ),
        ]],
        colWidths=[page_w * 0.5, page_w * 0.5],
        rowHeights=[40 * mm],
    )
    sign.setStyle(TableStyle([
        ("BOX", (0, 0), (0, 0), 0.5, colors.HexColor("#94A3B8")),
        ("BOX", (1, 0), (1, 0), 0.5, colors.HexColor("#94A3B8")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(sign)
    story.append(Spacer(1, 5 * mm))
    story.append(Paragraph(
        "Document interne — bon de commande généré pour suivi fournisseur. "
        "Les montants TTC correspondent à la facture associée.",
        styles["small"],
    ))

    doc.build(story)


def generate_all_bc_pdfs(
    conn: sqlite3.Connection, output_dir: Path, lot: int | None = None
) -> int:
    output_dir.mkdir(parents=True, exist_ok=True)
    if lot is None:
        rows = conn.execute(
            "SELECT id, numero FROM bons_commande ORDER BY id"
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, numero FROM bons_commande WHERE lot = ? ORDER BY id",
            (lot,),
        ).fetchall()
    count = 0
    for row in rows:
        data = _load_bc(conn, row["id"])
        pdf_path = output_dir / f"{row['numero']}.pdf"
        build_bc_pdf(data, pdf_path)
        conn.execute(
            "UPDATE bons_commande SET pdf_path = ? WHERE id = ?",
            (str(pdf_path), row["id"]),
        )
        count += 1
    conn.commit()
    return count
