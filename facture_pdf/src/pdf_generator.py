"""Génération des PDF de factures — 20 mises en page distinctes."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    Image,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from .layouts import theme_colors

NATURE_LABEL = {
    "biens": "Livraison de biens",
    "services": "Prestation de services",
    "mixte": "Opération mixte (biens et services)",
}

PAGE_W = A4[0] - 30 * mm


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


def _fmt_capital(c: float) -> str:
    return f"{int(c):,}".replace(",", " ") + " €"


def _hex(c: colors.Color) -> str:
    return c.hexval()


def _styles_for(theme: dict, dense: bool = False) -> dict:
    base = getSampleStyleSheet()
    fs = 7 if dense else 8
    fsc = 6.5 if dense else 7.5
    lead = 9 if dense else 11
    return {
        "title": ParagraphStyle(
            "T", parent=base["Normal"], fontSize=16 if not dense else 13,
            textColor=theme["primary"], fontName="Helvetica-Bold",
            spaceAfter=2, alignment=TA_LEFT,
        ),
        "title_c": ParagraphStyle(
            "TC", parent=base["Normal"], fontSize=18,
            textColor=theme["primary"], fontName="Helvetica-Bold",
            alignment=TA_CENTER, spaceAfter=4,
        ),
        "title_big": ParagraphStyle(
            "TB", parent=base["Normal"], fontSize=22,
            textColor=theme["primary"], fontName="Helvetica-Bold",
            alignment=TA_RIGHT,
        ),
        "h2": ParagraphStyle(
            "H2", parent=base["Normal"], fontSize=9 if dense else 10,
            textColor=theme["primary"], fontName="Helvetica-Bold",
            spaceBefore=4 if dense else 6, spaceAfter=2,
        ),
        "h2_c": ParagraphStyle(
            "H2C", parent=base["Normal"], fontSize=10,
            textColor=theme["primary"], fontName="Helvetica-Bold",
            alignment=TA_CENTER, spaceBefore=4, spaceAfter=2,
        ),
        "normal": ParagraphStyle(
            "N", parent=base["Normal"], fontSize=fs,
            textColor=theme["text"], leading=lead,
        ),
        "normal_c": ParagraphStyle(
            "NC", parent=base["Normal"], fontSize=fs,
            textColor=theme["text"], leading=lead, alignment=TA_CENTER,
        ),
        "white": ParagraphStyle(
            "W", parent=base["Normal"], fontSize=fs,
            textColor=colors.white, leading=lead,
        ),
        "white_c": ParagraphStyle(
            "WC", parent=base["Normal"], fontSize=fs,
            textColor=colors.white, leading=lead, alignment=TA_CENTER,
        ),
        "white_b": ParagraphStyle(
            "WB", parent=base["Normal"], fontSize=11,
            textColor=colors.white, fontName="Helvetica-Bold", leading=14,
        ),
        "small": ParagraphStyle(
            "S", parent=base["Normal"], fontSize=6.5 if dense else 7,
            textColor=colors.HexColor("#555555"), leading=8,
        ),
        "cell": ParagraphStyle(
            "C", parent=base["Normal"], fontSize=fsc,
            textColor=theme["text"], leading=9,
        ),
        "cell_r": ParagraphStyle(
            "CR", parent=base["Normal"], fontSize=fsc,
            textColor=theme["text"], alignment=TA_RIGHT, leading=9,
        ),
        "cell_c": ParagraphStyle(
            "CC", parent=base["Normal"], fontSize=fsc,
            textColor=theme["text"], alignment=TA_CENTER, leading=9,
        ),
        "legal": ParagraphStyle(
            "L", parent=base["Normal"], fontSize=6,
            textColor=colors.HexColor("#666666"), leading=7.5, spaceBefore=1,
        ),
        "legal_w": ParagraphStyle(
            "LW", parent=base["Normal"], fontSize=6,
            textColor=colors.HexColor("#E0E0E0"), leading=7.5,
        ),
    }


def _load_facture(conn: sqlite3.Connection, facture_id: int) -> dict:
    fa = conn.execute("SELECT * FROM factures WHERE id = ?", (facture_id,)).fetchone()
    if fa is None:
        raise ValueError(f"Facture {facture_id} introuvable")
    fo = conn.execute(
        "SELECT * FROM fournisseurs WHERE id = ?", (fa["fournisseur_id"],)
    ).fetchone()
    cl = conn.execute(
        "SELECT * FROM clients WHERE id = ?", (fa["client_id"],)
    ).fetchone()
    bc = conn.execute(
        "SELECT * FROM bons_commande WHERE id = ?", (fa["bon_commande_id"],)
    ).fetchone()
    lignes = conn.execute(
        "SELECT * FROM lignes_facture WHERE facture_id = ? ORDER BY ordre",
        (facture_id,),
    ).fetchall()
    tvas = conn.execute(
        "SELECT * FROM tva_facture WHERE facture_id = ? ORDER BY taux",
        (facture_id,),
    ).fetchall()
    return {
        "facture": fa,
        "fournisseur": fo,
        "client": cl,
        "bon_commande": bc,
        "lignes": lignes,
        "tvas": tvas,
    }


def _logo(fo, size_mm: float = 16) -> Image | None:
    if fo["has_logo"] and fo["logo_path"] and Path(fo["logo_path"]).exists():
        return Image(str(fo["logo_path"]), width=size_mm * mm, height=size_mm * mm)
    return None


def _facture_heading(numero: str | None) -> str:
    """« FACTURE » seul si le numéro est absent (rétrocompatible sinon)."""
    if numero is None:
        return "FACTURE"
    return f"FACTURE {numero}"


def _bc_numero(bc) -> str | None:
    if bc is None:
        return None
    return bc["numero"]


def _emetteur_html(fo, short: bool = False) -> str:
    lines = [
        f"<b>{fo['raison_sociale']}</b>",
        f"{fo['forme_juridique']} au capital de {_fmt_capital(fo['capital'])}",
        fo["adresse"],
        f"{fo['code_postal']} {fo['ville']}",
    ]
    if not short:
        lines += [
            f"SIREN {fo['siren']} — SIRET {fo['siret']}",
            fo["rcs"],
            f"TVA Intracom. {fo['tva_intracommunautaire']}",
            f"IBAN {fo['iban']} — BIC {fo['bic']}",
            fo["email"],
        ]
    else:
        lines += [
            f"SIRET {fo['siret']} — {fo['rcs']}",
            f"TVA {fo['tva_intracommunautaire']}",
            fo["email"],
        ]
    return "<br/>".join(lines)


def _meta_html(fa, bc, nature: bool = True) -> str:
    lines: list[str] = []
    if fa["numero"] is not None:
        lines.append(f"<b>N° {fa['numero']}</b>")
    lines.append(f"Émission : {_fmt_date(fa['date_emission'])}")
    lines.append(f"Livraison / prestation : {_fmt_date(fa['date_livraison'])}")
    bc_num = _bc_numero(bc)
    if bc_num is not None:
        lines.append(f"Bon de commande : {bc_num}")
    if nature:
        lines.append(f"Nature : {NATURE_LABEL[fa['nature_operation']]}")
    return "<br/>".join(lines)


def _client_html(cl) -> str:
    return (
        f"<b>{cl['raison_sociale']}</b><br/>"
        f"{cl['adresse']}<br/>"
        f"{cl['code_postal']} {cl['ville']}<br/>"
        f"SIREN {cl['siren']}<br/>"
        f"TVA Intracom. {cl['tva_intracommunautaire']}"
    )


def _legal_footer(fo) -> str:
    return (
        f"{fo['raison_sociale']} — {fo['forme_juridique']} au capital de "
        f"{_fmt_capital(fo['capital'])} — SIRET {fo['siret']} — {fo['rcs']} — "
        f"TVA {fo['tva_intracommunautaire']}"
    )


def _box(content, theme, width, kind: str = "boxed", styles=None):
    if kind == "plain" or kind == "inline":
        return content if not isinstance(content, str) else Paragraph(content, styles["normal"])
    para = content if not isinstance(content, str) else Paragraph(content, styles["normal"])
    t = Table([[para]], colWidths=[width])
    cmds = [
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]
    if kind in ("boxed", "centered_box", "card"):
        cmds += [
            ("BOX", (0, 0), (-1, -1), 0.6, theme["accent"]),
            ("BACKGROUND", (0, 0), (-1, -1), theme["secondary"] if kind == "card" else colors.white),
        ]
    elif kind == "left_bar":
        cmds += [
            ("LINEBEFORE", (0, 0), (0, 0), 3, theme["primary"]),
            ("BACKGROUND", (0, 0), (-1, -1), theme["secondary"]),
        ]
    elif kind == "ruled":
        cmds += [
            ("LINEBELOW", (0, 0), (-1, -1), 0.5, theme["accent"]),
            ("LINEABOVE", (0, 0), (-1, -1), 0.5, theme["accent"]),
        ]
    t.setStyle(TableStyle(cmds))
    return t


# ---------- Sections : tableau lignes ----------

def _lines_table(data, theme, styles, page_w: float) -> Table:
    mode = theme["table"]
    white = _hex(colors.white)
    headers = ["Désignation", "Qté", "Unité", "P.U. HT", "TVA", "Montant HT"]
    if mode in ("filled_header", "vivid", "compact", "zebra", "card_rows"):
        head = [
            Paragraph(f"<font color='{white}'><b>{h}</b></font>", styles["cell" if i == 0 else "cell_c" if i in (1, 2, 4) else "cell_r"])
            for i, h in enumerate(headers)
        ]
    else:
        head = [
            Paragraph(f"<b>{h}</b>", styles["cell" if i == 0 else "cell_c" if i in (1, 2, 4) else "cell_r"])
            for i, h in enumerate(headers)
        ]

    rows = [head]
    for ligne in data["lignes"]:
        rows.append(
            [
                Paragraph(ligne["designation"], styles["cell"]),
                Paragraph(_fmt_qty(ligne["quantite"]), styles["cell_c"]),
                Paragraph(ligne["unite"], styles["cell_c"]),
                Paragraph(_fmt_eur(ligne["prix_unitaire_ht"]), styles["cell_r"]),
                Paragraph(f"{ligne['taux_tva']:.1f} %".replace(".", ","), styles["cell_c"]),
                Paragraph(_fmt_eur(ligne["montant_ht"]), styles["cell_r"]),
            ]
        )

    col_w = [page_w * x for x in (0.38, 0.08, 0.10, 0.14, 0.10, 0.20)]
    pad = 2 if mode == "compact" else 4
    cmds: list = [
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), pad),
        ("BOTTOMPADDING", (0, 0), (-1, -1), pad),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
    ]

    if mode == "filled_header":
        cmds += [
            ("BACKGROUND", (0, 0), (-1, 0), theme["primary"]),
            ("GRID", (0, 0), (-1, -1), 0.35, theme["accent"]),
        ]
        for i in range(1, len(rows)):
            if i % 2 == 0:
                cmds.append(("BACKGROUND", (0, i), (-1, i), theme["secondary"]))
    elif mode == "vivid":
        cmds += [
            ("BACKGROUND", (0, 0), (-1, 0), theme["primary"]),
            ("BOX", (0, 0), (-1, -1), 1.2, theme["primary"]),
            ("INNERGRID", (0, 0), (-1, -1), 0.4, theme["accent"]),
        ]
        for i in range(1, len(rows)):
            cmds.append(("BACKGROUND", (0, i), (-1, i), theme["secondary"] if i % 2 else colors.white))
    elif mode == "zebra":
        cmds += [
            ("BACKGROUND", (0, 0), (-1, 0), theme["primary"]),
            ("LINEBELOW", (0, 0), (-1, -1), 0.3, theme["accent"]),
        ]
        for i in range(1, len(rows)):
            if i % 2:
                cmds.append(("BACKGROUND", (0, i), (-1, i), theme["secondary"]))
    elif mode == "lined":
        cmds += [
            ("LINEBELOW", (0, 0), (-1, 0), 1.2, theme["primary"]),
            ("LINEBELOW", (0, 1), (-1, -1), 0.3, theme["accent"]),
        ]
    elif mode == "rules_only":
        cmds += [
            ("LINEBELOW", (0, 0), (-1, 0), 0.8, theme["primary"]),
            ("LINEBELOW", (0, 1), (-1, -1), 0.25, theme["accent"]),
        ]
    elif mode == "minimal":
        cmds += [
            ("LINEBELOW", (0, 0), (-1, 0), 0.5, theme["primary"]),
            ("LINEBELOW", (0, -1), (-1, -1), 0.5, theme["primary"]),
        ]
    elif mode == "compact":
        cmds += [
            ("BACKGROUND", (0, 0), (-1, 0), theme["primary"]),
            ("GRID", (0, 0), (-1, -1), 0.25, theme["accent"]),
            ("FONTSIZE", (0, 0), (-1, -1), 6),
        ]
    elif mode == "card_rows":
        cmds += [
            ("BACKGROUND", (0, 0), (-1, 0), theme["primary"]),
            ("BOX", (0, 0), (-1, -1), 0.5, theme["accent"]),
            ("BACKGROUND", (0, 1), (-1, -1), theme["secondary"]),
            ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.white),
        ]
    else:
        cmds += [
            ("BACKGROUND", (0, 0), (-1, 0), theme["primary"]),
            ("GRID", (0, 0), (-1, -1), 0.35, theme["accent"]),
        ]

    t = Table(rows, colWidths=col_w, repeatRows=1)
    t.setStyle(TableStyle(cmds))
    return t


# ---------- Totaux ----------

def _totals_block(data, theme, styles, page_w: float):
    fa = data["facture"]
    mode = theme["totals"]
    white = _hex(colors.white)
    rows = [
        [
            Paragraph("<b>Total HT</b>", styles["cell"]),
            Paragraph(f"<b>{_fmt_eur(fa['total_ht'])}</b>", styles["cell_r"]),
        ]
    ]
    for tva in data["tvas"]:
        rows.append(
            [
                Paragraph(
                    f"TVA {tva['taux']:.1f} %".replace(".", ",")
                    + f" (base {_fmt_eur(tva['base_ht'])})",
                    styles["cell"],
                ),
                Paragraph(_fmt_eur(tva["montant_tva"]), styles["cell_r"]),
            ]
        )
    if mode in ("right_box", "stamp_box", "card", "hero", "full_width", "rail_bottom", "centered"):
        rows.append(
            [
                Paragraph(f"<font color='{white}'><b>Total TTC</b></font>", styles["cell"]),
                Paragraph(
                    f"<font color='{white}'><b>{_fmt_eur(fa['total_ttc'])}</b></font>",
                    styles["cell_r"],
                ),
            ]
        )
    else:
        rows.append(
            [
                Paragraph("<b>Total TTC</b>", styles["cell"]),
                Paragraph(f"<b>{_fmt_eur(fa['total_ttc'])}</b>", styles["cell_r"]),
            ]
        )

    if mode == "full_width":
        tw = [page_w * 0.7, page_w * 0.3]
    elif mode == "hero":
        tw = [page_w * 0.4, page_w * 0.3]
    elif mode == "centered":
        tw = [page_w * 0.35, page_w * 0.25]
    else:
        tw = [page_w * 0.32, page_w * 0.20]

    t = Table(rows, colWidths=tw)
    cmds = [
        ("TOPPADDING", (0, 0), (-1, -1), 3 if mode != "hero" else 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3 if mode != "hero" else 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]
    if mode in ("right_box", "stamp_box", "card", "rail_bottom", "centered", "full_width"):
        cmds += [
            ("BACKGROUND", (0, 0), (-1, 0), theme["secondary"]),
            ("BACKGROUND", (0, -1), (-1, -1), theme["primary"]),
            ("BOX", (0, 0), (-1, -1), 0.6 if mode != "stamp_box" else 1.5, theme["primary"]),
            ("INNERGRID", (0, 0), (-1, -1), 0.25, theme["accent"]),
        ]
    elif mode == "hero":
        cmds += [
            ("BACKGROUND", (0, 0), (-1, -2), theme["secondary"]),
            ("BACKGROUND", (0, -1), (-1, -1), theme["primary"]),
            ("BOX", (0, 0), (-1, -1), 1.5, theme["primary"]),
            ("TOPPADDING", (0, -1), (-1, -1), 10),
            ("BOTTOMPADDING", (0, -1), (-1, -1), 10),
        ]
    elif mode == "inline_row":
        cmds += [
            ("LINEABOVE", (0, 0), (-1, 0), 0.5, theme["primary"]),
            ("LINEBELOW", (0, -1), (-1, -1), 1.2, theme["primary"]),
            ("BACKGROUND", (0, -1), (-1, -1), theme["secondary"]),
        ]
    elif mode in ("rules", "minimal"):
        cmds += [
            ("LINEABOVE", (0, 0), (-1, 0), 0.4, theme["accent"]),
            ("LINEBELOW", (0, -1), (-1, -1), 1.0, theme["primary"]),
        ]
    t.setStyle(TableStyle(cmds))

    if mode in ("centered",):
        wrap = Table([[t]], colWidths=[sum(tw)])
        wrap.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER")]))
        outer = Table([[Spacer(1, 1), wrap, Spacer(1, 1)]], colWidths=[page_w * 0.2, sum(tw), page_w * 0.2])
        return outer
    if mode == "full_width":
        return t
    if mode == "hero":
        wrap = Table([[Spacer(1, 1), t]], colWidths=[page_w - sum(tw), sum(tw)])
        return wrap

    wrap = Table([[Spacer(1, 1), t]], colWidths=[page_w - sum(tw), sum(tw)])
    wrap.setStyle(TableStyle([("ALIGN", (1, 0), (1, 0), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return wrap


# ---------- Paiement ----------

def _payment_block(data, theme, styles, page_w: float):
    fa = data["facture"]
    fo = data["fournisseur"]
    mode = theme["payment"]
    pay = (
        f"<b>Échéance :</b> {_fmt_date(fa['date_echeance'])}<br/>"
        f"<b>Conditions :</b> {fa['conditions_paiement']}<br/>"
        f"<b>Indemnité de recouvrement :</b> {_fmt_eur(fa['indemnite_recouvrement'])}<br/>"
        f"<b>Escompte :</b> {fa['mention_escompte']}"
    )
    items: list = []
    if mode == "dark_panel":
        body = Paragraph(pay, styles["white"])
        legal = Paragraph(fa["penalites_retard"], styles["legal_w"])
        foot = Paragraph(_legal_footer(fo), styles["legal_w"])
        inner = Table([[body], [legal], [foot]], colWidths=[page_w])
        inner.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), theme["primary"]),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ]
            )
        )
        items.append(inner)
        return items

    if mode == "centered":
        items.append(Paragraph("CONDITIONS DE PAIEMENT", styles["h2_c"]))
        items.append(Paragraph(pay, styles["normal_c"]))
        items.append(Spacer(1, 2 * mm))
        items.append(Paragraph(fa["penalites_retard"], styles["legal"]))
        items.append(Paragraph(_legal_footer(fo), styles["legal"]))
        return items

    if mode == "card":
        items.append(Paragraph("CONDITIONS DE PAIEMENT", styles["h2"]))
        items.append(_box(pay, theme, page_w, "card", styles))
        items.append(Spacer(1, 2 * mm))
        items.append(Paragraph(fa["penalites_retard"], styles["legal"]))
        items.append(Paragraph(_legal_footer(fo), styles["legal"]))
        return items

    if mode in ("ruled", "minimal"):
        items.append(HRFlowable(width="100%", thickness=0.6, color=theme["primary"], spaceBefore=2, spaceAfter=4))
        items.append(Paragraph("CONDITIONS DE PAIEMENT", styles["h2"]))
        items.append(Paragraph(pay, styles["normal"]))
        items.append(Spacer(1, 2 * mm))
        items.append(Paragraph(fa["penalites_retard"], styles["legal"]))
        items.append(Paragraph(_legal_footer(fo), styles["legal"]))
        return items

    if mode == "compact":
        items.append(Paragraph(
            f"<b>Paiement</b> — Échéance {_fmt_date(fa['date_echeance'])} — "
            f"{fa['conditions_paiement']} — Indemnité {_fmt_eur(fa['indemnite_recouvrement'])} — "
            f"{fa['mention_escompte']}",
            styles["small"],
        ))
        items.append(Paragraph(fa["penalites_retard"], styles["legal"]))
        items.append(Paragraph(_legal_footer(fo), styles["legal"]))
        return items

    items.append(Paragraph("CONDITIONS DE PAIEMENT", styles["h2"]))
    items.append(Paragraph(pay, styles["normal"]))
    items.append(Spacer(1, 2 * mm))
    items.append(Paragraph(fa["penalites_retard"], styles["legal"]))
    items.append(Paragraph(_legal_footer(fo), styles["legal"]))
    return items


# ---------- Headers par structure ----------

def _header_classic_split(data, theme, styles, page_w):
    fo, fa, bc = data["fournisseur"], data["facture"], data["bon_commande"]
    em = Paragraph(_emetteur_html(fo), styles["normal"])
    logo = _logo(fo)
    if logo:
        left = Table([[logo, em]], colWidths=[20 * mm, page_w * 0.52 - 20 * mm])
        left.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ]))
    else:
        left = em
    right = Paragraph(
        f"<b>FACTURE</b><br/>{_meta_html(fa, bc)}",
        styles["normal"],
    )
    t = Table([[left, right]], colWidths=[page_w * 0.55, page_w * 0.45])
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BACKGROUND", (1, 0), (1, 0), theme["secondary"]),
        ("BOX", (1, 0), (1, 0), 0.5, theme["primary"]),
        ("TOPPADDING", (1, 0), (1, 0), 6),
        ("BOTTOMPADDING", (1, 0), (1, 0), 6),
        ("LEFTPADDING", (1, 0), (1, 0), 8),
        ("RIGHTPADDING", (1, 0), (1, 0), 8),
    ]))
    return [t, Spacer(1, 5 * mm)]


def _header_banner_top(data, theme, styles, page_w):
    fo, fa, bc = data["fournisseur"], data["facture"], data["bon_commande"]
    logo = _logo(fo, 14)
    title = Paragraph(
        f"<font color='white'><b>{fo['raison_sociale']}</b> — {_facture_heading(fa['numero'])}</font>",
        styles["white_b"],
    )
    if logo:
        band = Table([[logo, title]], colWidths=[18 * mm, page_w - 18 * mm])
    else:
        band = Table([[title]], colWidths=[page_w])
    band.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), theme["primary"]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ]))
    meta = Paragraph(
        f"{_emetteur_html(fo, short=True)}<br/><br/>{_meta_html(fa, bc)}",
        styles["normal"],
    )
    return [band, Spacer(1, 4 * mm), meta, Spacer(1, 4 * mm)]


def _header_sidebar_left(data, theme, styles, page_w):
    fo, fa, bc = data["fournisseur"], data["facture"], data["bon_commande"]
    side = Paragraph(
        f"<font color='white'><b>{fo['raison_sociale']}</b><br/>"
        f"{fo['forme_juridique']}<br/>{fo['ville']}<br/>{fo['email']}</font>",
        styles["white"],
    )
    main = Paragraph(
        f"<b>FACTURE</b><br/>{_meta_html(fa, bc)}<br/><br/>{_emetteur_html(fo)}",
        styles["normal"],
    )
    t = Table([[side, main]], colWidths=[page_w * 0.22, page_w * 0.78])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), theme["primary"]),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("BOX", (0, 0), (-1, -1), 0.5, theme["primary"]),
    ]))
    return [t, Spacer(1, 5 * mm)]


def _header_centered_hero(data, theme, styles, page_w):
    fo, fa, bc = data["fournisseur"], data["facture"], data["bon_commande"]
    logo = _logo(fo, 18)
    items: list = []
    if logo:
        items.append(Table([[logo]], colWidths=[page_w], style=TableStyle([
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ])))
    items.append(Paragraph(fo["raison_sociale"], styles["title_c"]))
    items.append(Paragraph(
        f"{fo['forme_juridique']} — {fo['code_postal']} {fo['ville']} — SIRET {fo['siret']}",
        styles["normal_c"],
    ))
    items.append(Spacer(1, 3 * mm))
    items.append(Paragraph("FACTURE", styles["title_c"]))
    items.append(Paragraph(_meta_html(fa, bc), styles["normal_c"]))
    items.append(Spacer(1, 4 * mm))
    items.append(HRFlowable(width="60%", thickness=1, color=theme["primary"], spaceBefore=1, spaceAfter=4))
    return items


def _header_twin_columns(data, theme, styles, page_w):
    fo, fa, bc, cl = data["fournisseur"], data["facture"], data["bon_commande"], data["client"]
    left = Paragraph(
        f"<b>ÉMETTEUR</b><br/>{_emetteur_html(fo)}",
        styles["normal"],
    )
    right = Paragraph(
        f"<b>CLIENT</b><br/>{_client_html(cl)}",
        styles["normal"],
    )
    cols = Table([[left, right]], colWidths=[page_w * 0.5, page_w * 0.5])
    cols.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BACKGROUND", (0, 0), (0, 0), theme["secondary"]),
        ("BACKGROUND", (1, 0), (1, 0), colors.white),
        ("BOX", (0, 0), (0, 0), 0.5, theme["primary"]),
        ("BOX", (1, 0), (1, 0), 0.5, theme["accent"]),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]))
    meta = Paragraph(f"<b>FACTURE {_meta_html(fa, bc)}</b>", styles["h2"])
    return [meta, Spacer(1, 3 * mm), cols, Spacer(1, 4 * mm)]


def _header_compact_dense(data, theme, styles, page_w):
    fo, fa, bc = data["fournisseur"], data["facture"], data["bon_commande"]
    line = Paragraph(
        f"<b>{fo['raison_sociale']}</b> ({fo['forme_juridique']}) — "
        f"{fo['adresse']}, {fo['code_postal']} {fo['ville']} — "
        f"SIRET {fo['siret']} — TVA {fo['tva_intracommunautaire']} — {fo['email']}",
        styles["small"],
    )
    heading = "FACTURE" if fa["numero"] is None else f"FACTURE {fa['numero']}"
    compact_bits = [f"<b>{heading}</b>", _fmt_date(fa["date_emission"])]
    if _bc_numero(bc) is not None:
        compact_bits.append(f"BC {bc['numero']}")
    compact_bits.append(NATURE_LABEL[fa["nature_operation"]])
    meta = Paragraph(" · ".join(compact_bits), styles["normal"])
    return [
        line,
        HRFlowable(width="100%", thickness=1.5, color=theme["primary"], spaceBefore=2, spaceAfter=2),
        meta,
        Spacer(1, 3 * mm),
    ]


def _header_framed_border(data, theme, styles, page_w):
    fo, fa, bc = data["fournisseur"], data["facture"], data["bon_commande"]
    inner = Paragraph(
        f"<b>FACTURE</b><br/>{_meta_html(fa, bc)}<br/><br/>{_emetteur_html(fo)}",
        styles["normal"],
    )
    t = Table([[inner]], colWidths=[page_w])
    t.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 2, theme["primary"]),
        ("INNERGRID", (0, 0), (-1, -1), 0, colors.white),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("BACKGROUND", (0, 0), (-1, -1), theme["secondary"]),
    ]))
    return [t, Spacer(1, 5 * mm)]


def _header_block_cards(data, theme, styles, page_w):
    fo, fa, bc = data["fournisseur"], data["facture"], data["bon_commande"]
    c1 = _box(f"<b>ÉMETTEUR</b><br/>{_emetteur_html(fo, short=True)}", theme, page_w * 0.48, "card", styles)
    c2 = _box(f"<b>FACTURE</b><br/>{_meta_html(fa, bc)}", theme, page_w * 0.48, "card", styles)
    row = Table([[c1, c2]], colWidths=[page_w * 0.5, page_w * 0.5])
    row.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    return [row, Spacer(1, 4 * mm)]


def _header_dual_band(data, theme, styles, page_w):
    fo, fa, bc = data["fournisseur"], data["facture"], data["bon_commande"]
    b1 = Table(
        [[Paragraph(f"<font color='white'><b>{fo['raison_sociale']}</b></font>", styles["white_b"])]],
        colWidths=[page_w],
    )
    b1.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), theme["primary"]),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
    ]))
    dual_bits = [_facture_heading(fa["numero"]), _fmt_date(fa["date_emission"])]
    if _bc_numero(bc) is not None:
        dual_bits.append(f"BC {bc['numero']}")
    b2 = Table(
        [[Paragraph(
            f"<font color='white'>{' — '.join(dual_bits)}</font>",
            styles["white"],
        )]],
        colWidths=[page_w],
    )
    b2.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), theme["accent"]),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
    ]))
    details = Paragraph(_emetteur_html(fo), styles["normal"])
    return [b1, b2, Spacer(1, 3 * mm), details, Spacer(1, 4 * mm)]


def _header_stamp_title(data, theme, styles, page_w):
    fo, fa, bc = data["fournisseur"], data["facture"], data["bon_commande"]
    left = Paragraph(_emetteur_html(fo), styles["normal"])
    stamp = Paragraph("FACTURE", styles["title_big"])
    meta = Paragraph(_meta_html(fa, bc), styles["normal"])
    right = Table([[stamp], [meta]], colWidths=[page_w * 0.42])
    right.setStyle(TableStyle([
        ("ALIGN", (0, 0), (-1, 0), "RIGHT"),
        ("BOX", (0, 0), (-1, 0), 2, theme["primary"]),
        ("TOPPADDING", (0, 0), (0, 0), 6),
        ("BOTTOMPADDING", (0, 0), (0, 0), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    t = Table([[left, right]], colWidths=[page_w * 0.55, page_w * 0.45])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return [t, Spacer(1, 5 * mm)]


def _header_accent_rules(data, theme, styles, page_w):
    fo, fa, bc = data["fournisseur"], data["facture"], data["bon_commande"]
    return [
        Paragraph(fo["raison_sociale"], styles["title"]),
        HRFlowable(width="100%", thickness=2, color=theme["primary"], spaceBefore=1, spaceAfter=3),
        Paragraph(_emetteur_html(fo, short=True), styles["normal"]),
        Spacer(1, 2 * mm),
        Paragraph(f"FACTURE — {_meta_html(fa, bc)}", styles["h2"]),
        HRFlowable(width="100%", thickness=0.5, color=theme["accent"], spaceBefore=2, spaceAfter=4),
    ]


def _header_stacked_meta(data, theme, styles, page_w):
    fo, fa, bc = data["fournisseur"], data["facture"], data["bon_commande"]
    items = [
        Paragraph(f"<b>{fo['raison_sociale']}</b>", styles["title"]),
        Paragraph(_emetteur_html(fo, short=True), styles["small"]),
        Spacer(1, 3 * mm),
    ]
    stacked_rows: list[tuple[str, str]] = []
    if fa["numero"] is not None:
        stacked_rows.append(("N° facture", fa["numero"]))
    stacked_rows.append(("Date d'émission", _fmt_date(fa["date_emission"])))
    stacked_rows.append(("Livraison / prestation", _fmt_date(fa["date_livraison"])))
    if _bc_numero(bc) is not None:
        stacked_rows.append(("Bon de commande", bc["numero"]))
    stacked_rows.append(("Nature", NATURE_LABEL[fa["nature_operation"]]))
    for label, value in stacked_rows:
        row = Table(
            [[
                Paragraph(f"<b>{label}</b>", styles["cell"]),
                Paragraph(str(value), styles["cell"]),
            ]],
            colWidths=[page_w * 0.35, page_w * 0.65],
        )
        row.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (0, 0), theme["secondary"]),
            ("LINEBELOW", (0, 0), (-1, -1), 0.3, theme["accent"]),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ]))
        items.append(row)
    items.append(Spacer(1, 4 * mm))
    return items


def _header_band_logo(data, theme, styles, page_w):
    fo, fa, bc = data["fournisseur"], data["facture"], data["bon_commande"]
    logo = _logo(fo, 16)
    name = Paragraph(
        f"<font color='white'><b>{fo['raison_sociale']}</b><br/>"
        f"{fo['forme_juridique']} — {fo['ville']}</font>",
        styles["white"],
    )
    if logo:
        band = Table([[logo, name]], colWidths=[20 * mm, page_w - 20 * mm])
    else:
        band = Table([[name]], colWidths=[page_w])
    band.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), theme["primary"]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ]))
    meta = _box(f"<b>FACTURE</b><br/>{_meta_html(fa, bc)}", theme, page_w * 0.55, "boxed", styles)
    return [band, Spacer(1, 4 * mm), meta, Spacer(1, 3 * mm),
            Paragraph(_emetteur_html(fo), styles["small"]), Spacer(1, 3 * mm)]


def _header_meta_rail(data, theme, styles, page_w):
    fo, fa, bc = data["fournisseur"], data["facture"], data["bon_commande"]
    rail = Paragraph(
        f"<b>FACTURE</b><br/>{_meta_html(fa, bc)}<br/><br/>"
        f"<b>IBAN</b><br/>{fo['iban']}<br/>{fo['bic']}",
        styles["normal"],
    )
    main = Paragraph(_emetteur_html(fo), styles["normal"])
    t = Table([[main, rail]], colWidths=[page_w * 0.62, page_w * 0.38])
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BACKGROUND", (1, 0), (1, 0), theme["secondary"]),
        ("BOX", (1, 0), (1, 0), 0.8, theme["primary"]),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    return [t, Spacer(1, 5 * mm)]


def _header_airy_minimal(data, theme, styles, page_w):
    fo, fa, bc = data["fournisseur"], data["facture"], data["bon_commande"]
    return [
        Spacer(1, 4 * mm),
        Paragraph(fo["raison_sociale"], styles["title"]),
        Spacer(1, 2 * mm),
        Paragraph(_emetteur_html(fo, short=True), styles["small"]),
        Spacer(1, 8 * mm),
        Paragraph("Facture", styles["title"]),
        Paragraph(_meta_html(fa, bc), styles["normal"]),
        Spacer(1, 6 * mm),
    ]


def _header_bold_totals(data, theme, styles, page_w):
    # Même base que classic, totaux traités à part
    return _header_classic_split(data, theme, styles, page_w)


def _header_quad_grid(data, theme, styles, page_w):
    fo, fa, bc, cl = data["fournisseur"], data["facture"], data["bon_commande"], data["client"]
    cells = [
        Paragraph(f"<b>ÉMETTEUR</b><br/>{_emetteur_html(fo, short=True)}", styles["normal"]),
        Paragraph(f"<b>CLIENT</b><br/>{_client_html(cl)}", styles["normal"]),
        Paragraph(f"<b>FACTURE</b><br/>{_meta_html(fa, bc, nature=False)}", styles["normal"]),
        Paragraph(
            f"<b>NATURE</b><br/>{NATURE_LABEL[fa['nature_operation']]}<br/>"
            f"Échéance {_fmt_date(fa['date_echeance'])}",
            styles["normal"],
        ),
    ]
    grid = Table(
        [[cells[0], cells[1]], [cells[2], cells[3]]],
        colWidths=[page_w * 0.5, page_w * 0.5],
        rowHeights=[38 * mm, 28 * mm],
    )
    grid.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOX", (0, 0), (-1, -1), 0.8, theme["primary"]),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, theme["accent"]),
        ("BACKGROUND", (0, 0), (0, 0), theme["secondary"]),
        ("BACKGROUND", (1, 1), (1, 1), theme["secondary"]),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return [grid, Spacer(1, 5 * mm)]


def _header_underline_classic(data, theme, styles, page_w):
    fo, fa, bc = data["fournisseur"], data["facture"], data["bon_commande"]
    left = Paragraph(_emetteur_html(fo), styles["normal"])
    right = Paragraph(f"<b>FACTURE</b><br/>{_meta_html(fa, bc)}", styles["normal"])
    top = Table([[left, right]], colWidths=[page_w * 0.55, page_w * 0.45])
    top.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return [
        top,
        HRFlowable(width="100%", thickness=2.5, color=theme["primary"], spaceBefore=4, spaceAfter=6),
    ]


def _header_vivid_table(data, theme, styles, page_w):
    fo, fa, bc, cl = data["fournisseur"], data["facture"], data["bon_commande"], data["client"]
    vivid_heading = "FACTURE" if fa["numero"] is None else f"FACTURE {fa['numero']}"
    vivid_bits = [
        f"<b>{vivid_heading}</b>",
        fo["raison_sociale"],
        _fmt_date(fa["date_emission"]),
    ]
    if _bc_numero(bc) is not None:
        vivid_bits.append(f"BC {bc['numero']}")
    bar = Paragraph(
        f"<font color='white'>{' — '.join(vivid_bits)}</font>",
        styles["white"],
    )
    band = Table([[bar]], colWidths=[page_w])
    band.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), theme["primary"]),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ]))
    mini = Paragraph(
        f"<b>Client :</b> {cl['raison_sociale']} — {cl['code_postal']} {cl['ville']} — "
        f"SIREN {cl['siren']} — TVA {cl['tva_intracommunautaire']}<br/>"
        f"<b>Émetteur :</b> SIRET {fo['siret']} — {fo['rcs']} — {fo['email']}",
        styles["small"],
    )
    return [band, Spacer(1, 3 * mm), mini, Spacer(1, 3 * mm)]


def _header_footer_panel(data, theme, styles, page_w):
    return _header_classic_split(data, theme, styles, page_w)


HEADER_BUILDERS = {
    "classic_split": _header_classic_split,
    "banner_top": _header_banner_top,
    "sidebar_left": _header_sidebar_left,
    "centered_hero": _header_centered_hero,
    "twin_columns": _header_twin_columns,
    "compact_dense": _header_compact_dense,
    "framed_border": _header_framed_border,
    "block_cards": _header_block_cards,
    "dual_band": _header_dual_band,
    "stamp_title": _header_stamp_title,
    "accent_rules": _header_accent_rules,
    "stacked_meta": _header_stacked_meta,
    "band_logo": _header_band_logo,
    "meta_rail": _header_meta_rail,
    "airy_minimal": _header_airy_minimal,
    "bold_totals": _header_bold_totals,
    "quad_grid": _header_quad_grid,
    "underline_classic": _header_underline_classic,
    "vivid_table": _header_vivid_table,
    "footer_panel": _header_footer_panel,
}


def _client_section(data, theme, styles, page_w) -> list:
    structure = theme["structure"]
    # Déjà inclus dans twin_columns, quad_grid, vivid_table
    if structure in ("twin_columns", "quad_grid", "vivid_table"):
        return []
    cl = data["client"]
    kind = theme["client"]
    items: list = []
    if structure == "centered_hero":
        items.append(Paragraph("FACTURÉ À", styles["h2_c"]))
        items.append(_box(_client_html(cl), theme, page_w * 0.6, "centered_box", styles))
        # center the box
        wrap = Table([[items[-1]]], colWidths=[page_w])
        wrap.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER")]))
        items[-1] = wrap
    elif kind == "compact_top":
        return []  # déjà dans header
    else:
        items.append(Paragraph("FACTURÉ À", styles["h2"]))
        w = page_w * 0.55 if kind != "card" else page_w
        items.append(_box(_client_html(cl), theme, w, kind, styles))
    items.append(Spacer(1, 4 * mm))
    return items


def _build_pdf_extended(data: dict, output_path: Path) -> None:
    """Rendu étendu pour le lot 4 (titres, mentions, sans prix, anglais, texte caché)."""
    fo = data["fournisseur"]
    fa = data["facture"]
    bc = data.get("bon_commande")
    cl = data["client"]
    theme = theme_colors(fo["template_style"])
    dense = theme["structure"] == "compact_dense"
    styles = _styles_for(theme, dense=dense)

    doc_title = data.get("doc_title") or "FACTURE"
    lang = data.get("lang") or "fr"
    is_en = lang == "en"
    hide_prices = bool(data.get("hide_prices"))
    omit_siren_tva = bool(data.get("omit_siren_tva"))
    extra_mentions: list[str] = list(data.get("extra_mentions") or [])
    texte_cache: str | None = data.get("texte_cache")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    margins = 10 * mm if dense else 14 * mm
    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=A4,
        leftMargin=margins,
        rightMargin=margins,
        topMargin=10 * mm if dense else 12 * mm,
        bottomMargin=10 * mm if dense else 12 * mm,
    )
    page_w = A4[0] - 2 * margins
    white = _hex(colors.white)
    story: list = []

    # Émetteur (sans SIREN/TVA si omit_siren_tva ou valeurs absentes)
    em_lines = [
        f"<b>{fo['raison_sociale']}</b>",
        (
            f"{fo['forme_juridique']} — Share capital {_fmt_capital(fo['capital'])}"
            if is_en
            else f"{fo['forme_juridique']} au capital de {_fmt_capital(fo['capital'])}"
        ),
        fo["adresse"],
        f"{fo['code_postal']} {fo['ville']}",
    ]
    if not omit_siren_tva:
        if fo.get("siren") and fo.get("siret"):
            em_lines.append(f"SIREN {fo['siren']} — SIRET {fo['siret']}")
        elif fo.get("siren"):
            em_lines.append(f"SIREN {fo['siren']}")
    if fo.get("rcs"):
        em_lines.append(fo["rcs"])
    if not omit_siren_tva and fo.get("tva_intracommunautaire"):
        vat_lbl = "VAT ID" if is_en else "TVA Intracom."
        em_lines.append(f"{vat_lbl} {fo['tva_intracommunautaire']}")
    if fo.get("iban"):
        iban_line = f"IBAN {fo['iban']}"
        if fo.get("bic"):
            iban_line += f" — BIC {fo['bic']}"
        em_lines.append(iban_line)
    em_lines.append(fo["email"])

    # Métadonnées du document
    meta_lines: list[str] = []
    if fa.get("numero"):
        meta_lines.append(
            f"<b>No. {fa['numero']}</b>" if is_en else f"<b>N° {fa['numero']}</b>"
        )
    if fa.get("date_emission"):
        meta_lines.append(
            f"Issue date: {_fmt_date(fa['date_emission'])}"
            if is_en
            else f"Émission : {_fmt_date(fa['date_emission'])}"
        )
    if fa.get("date_livraison"):
        meta_lines.append(
            f"Delivery date: {_fmt_date(fa['date_livraison'])}"
            if is_en
            else f"Livraison / prestation : {_fmt_date(fa['date_livraison'])}"
        )
    bc_num = _bc_numero(bc)
    if bc_num is not None:
        meta_lines.append(
            f"Purchase Order: {bc_num}" if is_en else f"Bon de commande : {bc_num}"
        )
    if fa.get("facture_citee"):
        if doc_title == "AVOIR":
            meta_lines.append(f"<b>Avoir sur facture : {fa['facture_citee']}</b>")
        elif doc_title == "FACTURE RECTIFICATIVE":
            meta_lines.append(
                f"<b>Annule et remplace la facture : {fa['facture_citee']}</b>"
            )
        else:
            meta_lines.append(f"Référence facture : {fa['facture_citee']}")
    if fa.get("nature_operation") and not hide_prices:
        if is_en:
            en_nat = {"biens": "Goods", "services": "Services", "mixte": "Goods and services"}
            meta_lines.append(f"Type: {en_nat.get(fa['nature_operation'], fa['nature_operation'])}")
        else:
            meta_lines.append(f"Nature : {NATURE_LABEL[fa['nature_operation']]}")

    em = Paragraph("<br/>".join(em_lines), styles["normal"])
    logo = _logo(fo)
    left = (
        Table([[logo, em]], colWidths=[18 * mm, page_w * 0.56 - 18 * mm])
        if logo
        else em
    )
    if logo:
        left.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))

    meta_box = _box(
        f"<b>{doc_title}</b><br/>" + "<br/>".join(meta_lines),
        theme,
        page_w * 0.42,
        "card",
        styles,
    )
    top = Table([[left, meta_box]], colWidths=[page_w * 0.57, page_w * 0.43])
    top.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    story.extend([top, Spacer(1, 5 * mm)])

    # Client
    story.append(Paragraph("BILL TO" if is_en else "FACTURÉ À", styles["h2"]))
    cl_html = (
        f"<b>{cl['raison_sociale']}</b><br/>"
        f"{cl['adresse']}<br/>"
        f"{cl['code_postal']} {cl['ville']}<br/>"
        f"SIREN {cl['siren']}<br/>"
        f"{'VAT ID' if is_en else 'TVA Intracom.'} {cl['tva_intracommunautaire']}"
    )
    story.append(_box(cl_html, theme, page_w * 0.55, "boxed", styles))
    story.append(Spacer(1, 4 * mm))

    # Mentions spéciales (ex. ACQUITTÉE)
    if fa.get("acquittee"):
        story.append(_box(f"<b>{fa['acquittee']}</b>", theme, page_w, "left_bar", styles))
        story.append(Spacer(1, 3 * mm))

    # Détail des lignes
    story.append(Paragraph("DETAILS" if is_en else "DÉTAIL", styles["h2"]))
    if hide_prices:
        headers = ["Désignation", "Qté", "Unité"]
        head = [
            Paragraph(f"<font color='{white}'><b>{h}</b></font>", styles["cell" if i == 0 else "cell_c"])
            for i, h in enumerate(headers)
        ]
        rows = [head]
        for lig in data["lignes"]:
            rows.append(
                [
                    Paragraph(lig["designation"], styles["cell"]),
                    Paragraph(_fmt_qty(lig["quantite"]), styles["cell_c"]),
                    Paragraph(lig["unite"], styles["cell_c"]),
                ]
            )
        col_w = [page_w * 0.70, page_w * 0.15, page_w * 0.15]
    else:
        headers = (
            ["Description", "Qty", "Unit", "Unit Price", "VAT", "Amount"]
            if is_en
            else ["Désignation", "Qté", "Unité", "P.U. HT", "TVA", "Montant HT"]
        )
        head = [
            Paragraph(
                f"<font color='{white}'><b>{h}</b></font>",
                styles["cell" if i == 0 else "cell_c" if i in (1, 2, 4) else "cell_r"],
            )
            for i, h in enumerate(headers)
        ]
        rows = [head]
        for lig in data["lignes"]:
            vat_str = (
                f"{lig['taux_tva']:.1f}%"
                if is_en
                else f"{lig['taux_tva']:.1f} %".replace(".", ",")
            )
            rows.append(
                [
                    Paragraph(lig["designation"], styles["cell"]),
                    Paragraph(_fmt_qty(lig["quantite"]), styles["cell_c"]),
                    Paragraph(lig["unite"], styles["cell_c"]),
                    Paragraph(_fmt_eur(lig["prix_unitaire_ht"]), styles["cell_r"]),
                    Paragraph(vat_str, styles["cell_c"]),
                    Paragraph(_fmt_eur(lig["montant_ht"]), styles["cell_r"]),
                ]
            )
        col_w = [page_w * x for x in (0.38, 0.08, 0.10, 0.14, 0.10, 0.20)]

    t_lines = Table(rows, colWidths=col_w, repeatRows=1)
    t_lines.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ("BACKGROUND", (0, 0), (-1, 0), theme["primary"]),
                ("GRID", (0, 0), (-1, -1), 0.35, theme["accent"]),
            ]
        )
    )
    story.append(t_lines)
    story.append(Spacer(1, 4 * mm))

    # Totaux & Paiement (sauf bon de livraison sans prix)
    if not hide_prices:
        tot_rows = [
            [
                Paragraph("<b>Subtotal</b>" if is_en else "<b>Total HT</b>", styles["cell"]),
                Paragraph(f"<b>{_fmt_eur(fa['total_ht'])}</b>", styles["cell_r"]),
            ]
        ]
        for tva in data["tvas"]:
            lbl = (
                f"VAT {tva['taux']:.1f}% (base {_fmt_eur(tva['base_ht'])})"
                if is_en
                else f"TVA {tva['taux']:.1f} %".replace(".", ",") + f" (base {_fmt_eur(tva['base_ht'])})"
            )
            tot_rows.append([Paragraph(lbl, styles["cell"]), Paragraph(_fmt_eur(tva["montant_tva"]), styles["cell_r"])])
        tot_rows.append(
            [
                Paragraph(
                    f"<font color='{white}'><b>{'Total due' if is_en else 'Total TTC'}</b></font>",
                    styles["cell"],
                ),
                Paragraph(f"<font color='{white}'><b>{_fmt_eur(fa['total_ttc'])}</b></font>", styles["cell_r"]),
            ]
        )
        tw = [page_w * 0.34, page_w * 0.20]
        t_tot = Table(tot_rows, colWidths=tw)
        t_tot.setStyle(
            TableStyle(
                [
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("BACKGROUND", (0, 0), (-1, 0), theme["secondary"]),
                    ("BACKGROUND", (0, -1), (-1, -1), theme["primary"]),
                    ("BOX", (0, 0), (-1, -1), 0.6, theme["primary"]),
                    ("INNERGRID", (0, 0), (-1, -1), 0.25, theme["accent"]),
                ]
            )
        )
        wrap_tot = Table([[Spacer(1, 1), t_tot]], colWidths=[page_w - sum(tw), sum(tw)])
        wrap_tot.setStyle(TableStyle([("ALIGN", (1, 0), (1, 0), "RIGHT")]))
        story.append(wrap_tot)
        story.append(Spacer(1, 5 * mm))

        pay_lines: list[str] = []
        if fa.get("date_echeance"):
            pay_lines.append(
                f"<b>Due date:</b> {_fmt_date(fa['date_echeance'])}"
                if is_en
                else f"<b>Échéance :</b> {_fmt_date(fa['date_echeance'])}"
            )
        if fa.get("conditions_paiement"):
            pay_lines.append(
                f"<b>Terms:</b> {fa['conditions_paiement']}"
                if is_en
                else f"<b>Conditions :</b> {fa['conditions_paiement']}"
            )
        if fa.get("escompte"):
            pay_lines.append(f"<b>Escompte :</b> {fa['escompte']}")
        elif fa.get("mention_escompte"):
            pay_lines.append(
                f"<b>Early payment discount:</b> {fa['mention_escompte']}"
                if is_en
                else f"<b>Escompte :</b> {fa['mention_escompte']}"
            )
        for m in extra_mentions:
            pay_lines.append(m)

        if pay_lines:
            story.append(
                Paragraph("PAYMENT TERMS" if is_en else "CONDITIONS DE PAIEMENT", styles["h2"])
            )
            story.append(Paragraph("<br/>".join(pay_lines), styles["normal"]))
            story.append(Spacer(1, 2 * mm))
        if fa.get("penalites_retard"):
            story.append(Paragraph(fa["penalites_retard"], styles["legal"]))

    # Pied de page légal (sans SIREN/TVA si omit_siren_tva)
    foot_parts = [
        fo["raison_sociale"],
        f"{fo['forme_juridique']} au capital de {_fmt_capital(fo['capital'])}",
    ]
    if not omit_siren_tva and fo.get("siret"):
        foot_parts.append(f"SIRET {fo['siret']}")
    if fo.get("rcs"):
        foot_parts.append(fo["rcs"])
    if not omit_siren_tva and fo.get("tva_intracommunautaire"):
        foot_parts.append(f"TVA {fo['tva_intracommunautaire']}")
    story.append(Paragraph(" — ".join(foot_parts), styles["legal"]))

    # Texte caché (blanc, 1 pt — Q03 : invisible à l'oeil, lisible par pypdf)
    if texte_cache:
        hidden_style = ParagraphStyle(
            "hidden_note",
            parent=styles["legal"],
            fontSize=1,
            leading=1.2,
            textColor=colors.white,
        )
        story.append(Paragraph(texte_cache, hidden_style))

    doc.build(story)


def build_pdf(data: dict, output_path: Path) -> None:
    if any(
        data.get(k)
        for k in ("doc_title", "lang", "hide_prices", "extra_mentions", "texte_cache", "omit_siren_tva")
    ):
        _build_pdf_extended(data, output_path)
        return

    fo = data["fournisseur"]
    theme = theme_colors(fo["template_style"])
    dense = theme["structure"] == "compact_dense"
    styles = _styles_for(theme, dense=dense)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    margins = 10 * mm if dense else 14 * mm
    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=A4,
        leftMargin=margins,
        rightMargin=margins,
        topMargin=10 * mm if dense else 12 * mm,
        bottomMargin=10 * mm if dense else 12 * mm,
    )
    page_w = A4[0] - 2 * margins
    story: list = []

    builder = HEADER_BUILDERS.get(theme["structure"], _header_classic_split)
    story.extend(builder(data, theme, styles, page_w))
    story.extend(_client_section(data, theme, styles, page_w))

    if theme["structure"] not in ("compact_dense", "vivid_table", "airy_minimal"):
        story.append(Paragraph("DÉTAIL", styles["h2"]))
    elif theme["structure"] == "airy_minimal":
        story.append(Paragraph("Détail", styles["h2"]))

    story.append(_lines_table(data, theme, styles, page_w))
    story.append(Spacer(1, 3 * mm if dense else 4 * mm))
    story.append(_totals_block(data, theme, styles, page_w))
    story.append(Spacer(1, 4 * mm if dense else 5 * mm))
    story.extend(_payment_block(data, theme, styles, page_w))

    doc.build(story)


def generate_all_pdfs(
    conn: sqlite3.Connection, output_dir: Path, lot: int | None = None
) -> int:
    output_dir.mkdir(parents=True, exist_ok=True)
    if lot is None:
        rows = conn.execute("SELECT id, numero FROM factures ORDER BY id").fetchall()
    else:
        rows = conn.execute(
            "SELECT id, numero FROM factures WHERE lot = ? ORDER BY id", (lot,)
        ).fetchall()
    count = 0
    for row in rows:
        data = _load_facture(conn, row["id"])
        pdf_path = output_dir / f"{row['numero']}.pdf"
        build_pdf(data, pdf_path)
        conn.execute(
            "UPDATE factures SET pdf_path = ? WHERE id = ?",
            (str(pdf_path), row["id"]),
        )
        count += 1
    conn.commit()
    return count
