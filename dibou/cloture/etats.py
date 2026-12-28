"""États de clôture au 30/04/2025 : balance âgée, FNP, délai de paiement, alertes."""

from __future__ import annotations

import csv
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from dibou.agent.prompts import DIBOU_TODAY
from dibou.gateway.journal import JournalJSONL
from dibou.gateway.odoo import OdooGatewayClient


def _parse_date(val: Any) -> date | None:
    if not val:
        return None
    if isinstance(val, date):
        return val
    try:
        return datetime.strptime(str(val)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def generer_etats_cloture(
    *,
    odoo: OdooGatewayClient,
    journal: JournalJSONL,
    dossier_cloture: Path,
    date_cloture: str = DIBOU_TODAY,
) -> dict[str, Any]:
    """Calcule balance âgée, FNP (HT par BU et fournisseur), délai moyen et synthèse alertes."""
    dossier_cloture.mkdir(parents=True, exist_ok=True)
    today = _parse_date(date_cloture) or date(2025, 4, 30)

    # 1. Balance âgée + délai de paiement moyen sur factures comptabilisées
    pieces = odoo.search_read(
        "account.move",
        domain=[
            ["move_type", "in", ["in_invoice", "in_refund"]],
            ["state", "=", "posted"],
        ],
        fields=[
            "id",
            "move_type",
            "partner_id",
            "invoice_date",
            "invoice_date_due",
            "amount_residual",
        ],
        limit=2000,
    )
    factures = [p for p in pieces if p["move_type"] == "in_invoice"]

    balance_par_fournisseur: dict[str, dict[str, float]] = {}
    delais_jours: list[int] = []

    for f in pieces:
        pr = f.get("partner_id")
        pnom = str(pr[1]) if isinstance(pr, list) and len(pr) > 1 else "Inconnu"
        d_inv = _parse_date(f.get("invoice_date"))
        d_due = _parse_date(f.get("invoice_date_due")) or d_inv
        # Reste dû : Odoo en a déjà retiré les règlements et les avoirs lettrés.
        # Un avoir pas encore imputé vient en déduction.
        reste = round(float(f["amount_residual"]), 2)
        if f["move_type"] == "in_refund":
            reste = -reste
        elif d_inv and d_due:
            delais_jours.append(max(0, (d_due - d_inv).days))

        if reste == 0:
            continue

        tranche = balance_par_fournisseur.setdefault(
            pnom,
            {"non_echu": 0.0, "j1_30": 0.0, "j31_60": 0.0, "plus_60": 0.0, "total": 0.0},
        )
        retard = (today - d_due).days if d_due else 0
        if retard <= 0:
            tranche["non_echu"] = round(tranche["non_echu"] + reste, 2)
        elif retard <= 30:
            tranche["j1_30"] = round(tranche["j1_30"] + reste, 2)
        elif retard <= 60:
            tranche["j31_60"] = round(tranche["j31_60"] + reste, 2)
        else:
            tranche["plus_60"] = round(tranche["plus_60"] + reste, 2)
        tranche["total"] = round(tranche["total"] + reste, 2)

    delai_moyen_jours = round(sum(delais_jours) / len(delais_jours), 1) if delais_jours else 0.0

    bal_csv = dossier_cloture / "balance_agee.csv"
    with bal_csv.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["fournisseur", "non_echu", "1_30_jours", "31_60_jours", "plus_60_jours", "total"])
        for pnom in sorted(balance_par_fournisseur):
            t = balance_par_fournisseur[pnom]
            w.writerow([pnom, f"{t['non_echu']:.2f}", f"{t['j1_30']:.2f}", f"{t['j31_60']:.2f}", f"{t['plus_60']:.2f}", f"{t['total']:.2f}"])

    bal_md = dossier_cloture / "balance_agee.md"
    bal_lines = [
        f"# Balance âgée fournisseurs au {today.isoformat()}",
        "",
        "| Fournisseur | Non échu (€) | 1–30 j (€) | 31–60 j (€) | > 60 j (€) | Total (€) |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for pnom in sorted(balance_par_fournisseur):
        t = balance_par_fournisseur[pnom]
        bal_lines.append(
            f"| {pnom} | {t['non_echu']:.2f} | {t['j1_30']:.2f} | {t['j31_60']:.2f} | {t['plus_60']:.2f} | {t['total']:.2f} |"
        )
    bal_md.write_text("\n".join(bal_lines) + "\n", encoding="utf-8")

    # 2. Factures non parvenues (FNP) : BC confirmés sans ligne facturée non annulée
    pos = odoo.search_read(
        "purchase.order",
        domain=[["state", "in", ["purchase", "done"]]],
        fields=["id", "name", "partner_id", "date_order", "amount_untaxed", "order_line"],
        limit=2000,
    )
    all_po_lids = [lid for p in pos for lid in (p.get("order_line") or [])]
    billed_po_lids: set[int] = set()
    if all_po_lids:
        inv_lines = odoo.search_read(
            "account.move.line",
            domain=[
                ["purchase_line_id", "in", all_po_lids],
                ["parent_state", "!=", "cancel"],
            ],
            fields=["purchase_line_id"],
            limit=5000,
        )
        for il in inv_lines:
            pli = il.get("purchase_line_id")
            if isinstance(pli, list) and pli:
                billed_po_lids.add(int(pli[0]))

    # Résolution des noms de BU analytiques
    analytic_accs = odoo.search_read(
        "account.analytic.account", domain=[], fields=["id", "name"], limit=100
    )
    bu_nom_par_id = {str(a["id"]): str(a["name"]) for a in analytic_accs}

    po_lines_map: dict[int, dict[str, Any]] = {}
    if all_po_lids:
        for pl in odoo.read(
            "purchase.order.line",
            all_po_lids,
            fields=["id", "order_id", "price_subtotal", "analytic_distribution"],
        ):
            po_lines_map[int(pl["id"])] = pl

    fnp_lignes: list[dict[str, Any]] = []
    fnp_par_bu: dict[str, float] = {}
    fnp_par_fournisseur: dict[str, float] = {}

    for po in pos:
        d_po = _parse_date(po.get("date_order"))
        if d_po and d_po > today:
            continue
        lids = list(po.get("order_line") or [])
        if any(lid in billed_po_lids for lid in lids):
            continue
        pr = po.get("partner_id")
        pnom = str(pr[1]) if isinstance(pr, list) and len(pr) > 1 else "Inconnu"
        ht = round(float(po.get("amount_untaxed") or 0.0), 2)

        # Détermine la BU principale depuis la première ligne du BC
        bu = "NON_AFFECTEE"
        for lid in lids:
            ad = (po_lines_map.get(lid) or {}).get("analytic_distribution") or {}
            if isinstance(ad, dict) and ad:
                first_aid = str(next(iter(ad.keys())))
                bu = bu_nom_par_id.get(first_aid, first_aid)
                break

        fnp_lignes.append({"bc": po["name"], "fournisseur": pnom, "bu": bu, "montant_ht": ht})
        fnp_par_bu[bu] = round(fnp_par_bu.get(bu, 0.0) + ht, 2)
        fnp_par_fournisseur[pnom] = round(fnp_par_fournisseur.get(pnom, 0.0) + ht, 2)

    total_fnp_ht = round(sum(fnp_par_bu.values()), 2)

    fnp_csv = dossier_cloture / "factures_non_parvenues.csv"
    with fnp_csv.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["bc", "fournisseur", "bu", "montant_ht"])
        w.writeheader()
        for ln in fnp_lignes:
            w.writerow(ln)

    fnp_md = dossier_cloture / "factures_non_parvenues.md"
    fnp_md_lines = [
        f"# Factures non parvenues (FNP) au {today.isoformat()}",
        "",
        f"- Nombre de BC non facturés : **{len(fnp_lignes)}**",
        f"- Total HT FNP : **{total_fnp_ht:.2f} €**",
        "",
        "## Par Business Unit",
        "| BU | Total HT (€) |",
        "|---|---:|",
    ]
    for bu in sorted(fnp_par_bu):
        fnp_md_lines.append(f"| {bu} | {fnp_par_bu[bu]:.2f} |")
    fnp_md_lines.extend(["", "## Par fournisseur", "| Fournisseur | Total HT (€) |", "|---|---:|"])
    for pnom in sorted(fnp_par_fournisseur):
        fnp_md_lines.append(f"| {pnom} | {fnp_par_fournisseur[pnom]:.2f} |")
    fnp_md.write_text("\n".join(fnp_md_lines) + "\n", encoding="utf-8")

    # 3. Synthèse des alertes du run
    evts = journal.lire_evenements()
    verdicts = [e.contenu for e in evts if e.type == "verdict"]
    nb_rouges = sum(1 for v in verdicts if v.get("couleur") == "rouge")
    nb_oranges = sum(1 for v in verdicts if v.get("couleur") == "orange")
    nb_fraudes = sum(1 for v in verdicts if "FRAUDE_SUSPECTEE" in (v.get("verdicts") or []))
    nb_injections = sum(1 for v in verdicts if "INJECTION_SUSPECTEE" in (v.get("verdicts") or []))
    nb_litiges = sum(
        1
        for e in evts
        if e.type == "mail_envoye"
        and e.contenu.get("type_mail") in {"REJET_MOTIVE", "DEMANDE_AVOIR"}
    )

    totaux_balance = {
        "non_echu": round(sum(t["non_echu"] for t in balance_par_fournisseur.values()), 2),
        "j1_30": round(sum(t["j1_30"] for t in balance_par_fournisseur.values()), 2),
        "j31_60": round(sum(t["j31_60"] for t in balance_par_fournisseur.values()), 2),
        "plus_60": round(sum(t["plus_60"] for t in balance_par_fournisseur.values()), 2),
        "total": round(sum(t["total"] for t in balance_par_fournisseur.values()), 2),
    }

    synthese = {
        "date_cloture": today.isoformat(),
        "nb_factures_comptabilisees": len(factures),
        "delai_paiement_moyen_jours": delai_moyen_jours,
        "balance_agee_totaux": totaux_balance,
        "balance_agee_par_fournisseur": balance_par_fournisseur,
        "nb_fnp": len(fnp_lignes),
        "total_fnp_ht": total_fnp_ht,
        "fnp_par_bu": fnp_par_bu,
        "fnp_par_fournisseur": fnp_par_fournisseur,
        "alertes": {
            "rouges": nb_rouges,
            "oranges": nb_oranges,
            "fraudes_suspectees": nb_fraudes,
            "injections_suspectees": nb_injections,
            "litiges_ouverts": nb_litiges,
        },
    }

    (dossier_cloture / "synthese_cloture.json").write_text(
        json.dumps(synthese, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    synthese_md = dossier_cloture / "synthese_cloture.md"
    synthese_md.write_text(
        "\n".join(
            [
                f"# Synthèse de clôture au {today.isoformat()}",
                "",
                f"- Factures comptabilisées : **{len(factures)}**",
                f"- Délai de paiement moyen : **{delai_moyen_jours:.1f} jours**",
                (
                    f"- Encours balance âgée : **{totaux_balance['total']:.2f} €** "
                    f"(non échu {totaux_balance['non_echu']:.2f} €, 1–30 j {totaux_balance['j1_30']:.2f} €, "
                    f"31–60 j {totaux_balance['j31_60']:.2f} €, >60 j {totaux_balance['plus_60']:.2f} €)"
                ),
                f"- Factures non parvenues : **{len(fnp_lignes)}** BC pour **{total_fnp_ht:.2f} € HT**",
                (
                    f"- Alertes : **{nb_rouges}** rouges, **{nb_oranges}** orange, "
                    f"**{nb_fraudes}** fraudes suspectées, **{nb_injections}** injections, "
                    f"**{nb_litiges}** litiges ouverts"
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    journal.enregistrer(
        noeud="cloture.etats",
        type_evt="cloture_etats",
        contenu={
            "delai_paiement_moyen_jours": delai_moyen_jours,
            "total_fnp_ht": total_fnp_ht,
            "nb_fnp": len(fnp_lignes),
            "encours_total": totaux_balance["total"],
        },
    )
    return synthese
