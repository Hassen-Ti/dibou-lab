"""Proposition de règlement (lecture seule dans Odoo, aucun paiement jamais exécuté)."""

from __future__ import annotations

import csv
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from dibou.agent.prompts import DIBOU_TODAY
from dibou.gateway.journal import JournalJSONL
from dibou.gateway.odoo import OdooGatewayClient

ENTETE_PROPOSITION = "Proposition — aucun paiement n'a été exécuté"
_ESCOMPTE_RE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*%.*?(?:sous|dans|en)\s*(\d+)\s*jour",
    re.IGNORECASE,
)


def _parse_date(val: Any) -> date | None:
    if not val:
        return None
    if isinstance(val, date):
        return val
    try:
        return datetime.strptime(str(val)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _extraire_escompte(
    texte_escompte: str | None,
    date_facture: date | None,
    montant_ttc: float,
) -> tuple[str, float]:
    """Retourne (date_limite_iso, montant_economise) si un escompte anticipé est détecté."""
    if not texte_escompte:
        return "", 0.0
    m = _ESCOMPTE_RE.search(texte_escompte)
    if not m:
        return "", 0.0
    taux = float(m.group(1).replace(",", "."))
    jours = int(m.group(2))
    if taux <= 0 or jours <= 0:
        return "", 0.0
    date_lim = (date_facture + timedelta(days=jours)).isoformat() if date_facture else ""
    economie = round(montant_ttc * (taux / 100.0), 2)
    return date_lim, economie


def _indexer_verdicts_par_facture(journal: JournalJSONL) -> dict[int, dict[str, Any]]:
    par_fid: dict[int, dict[str, Any]] = {}
    for evt in journal.lire_evenements(type_evt="verdict"):
        fid = evt.contenu.get("facture_odoo_id")
        if fid:
            par_fid[int(fid)] = evt.contenu
    return par_fid


def generer_proposition_reglement(
    *,
    odoo: OdooGatewayClient,
    journal: JournalJSONL,
    dossier_cloture: Path,
    date_du_jour: str = DIBOU_TODAY,
) -> dict[str, Any]:
    """Calcule la proposition de règlement à `date_du_jour` + 30 jours et écrit CSV + Markdown."""
    dossier_cloture.mkdir(parents=True, exist_ok=True)
    today = _parse_date(date_du_jour) or date(2025, 4, 30)
    horizon = today + timedelta(days=30)

    verdicts_par_fid = _indexer_verdicts_par_facture(journal)

    # Lecture seule : pièces fournisseurs comptabilisées ou en brouillon (pour motiver exclusions)
    moves = odoo.search_read(
        "account.move",
        domain=[
            ["move_type", "in", ["in_invoice", "in_refund"]],
            ["state", "in", ["posted", "draft"]],
        ],
        fields=[
            "id",
            "name",
            "move_type",
            "state",
            "partner_id",
            "ref",
            "invoice_date",
            "invoice_date_due",
            "amount_total",
            "amount_residual",
            "payment_state",
            "reversed_entry_id",
        ],
        order="invoice_date_due asc",
        limit=2000,
    )

    banks = odoo.search_read(
        "res.partner.bank",
        domain=[],
        fields=["partner_id", "account_number"],
        limit=500,
    )
    iban_par_partner: dict[int, str] = {}
    for b in banks:
        pr = b.get("partner_id")
        pid = int(pr[0]) if isinstance(pr, list) and pr else None
        if pid and pid not in iban_par_partner:
            iban_par_partner[pid] = str(b.get("account_number") or "")

    lignes: list[dict[str, Any]] = []

    for mv in moves:
        fid = int(mv["id"])
        mtype = str(mv.get("move_type") or "")
        state = str(mv.get("state") or "")
        pr = mv.get("partner_id")
        pid = int(pr[0]) if isinstance(pr, list) and pr else None
        pnom = str(pr[1]) if isinstance(pr, list) and len(pr) > 1 else "Inconnu"
        ref = str(mv.get("ref") or mv.get("name") or f"#{fid}")
        inv_date = _parse_date(mv.get("invoice_date"))
        due_date = _parse_date(mv.get("invoice_date_due")) or inv_date
        # Reste dû, comme dans la balance âgée : Odoo en a retiré les règlements et les avoirs lettrés.
        reste = round(float(mv["amount_residual"] if state == "posted" else mv["amount_total"]), 2)
        pay_state = str(mv.get("payment_state") or "not_paid")
        iban = iban_par_partner.get(pid, "") if pid else ""

        verdict = verdicts_par_fid.get(fid, {})
        couleur = str(verdict.get("couleur") or ("vert" if state == "posted" else "orange"))
        champs = verdict.get("champs_extraits") or {}
        acquittee = bool(champs.get("acquittee", False))
        escompte_txt = champs.get("escompte")

        if mtype == "in_refund":
            rev = mv.get("reversed_entry_id")
            if state == "posted" and rev:
                lignes.append(
                    {
                        "fournisseur": pnom,
                        "facture": ref,
                        "type": "AVOIR",
                        "echeance": due_date.isoformat() if due_date else "",
                        "montant": -reste if reste else 0.0,
                        "iban": iban,
                        "statut": "INCLUSE",
                        "motif": "Avoir comptabilisé déduit du fournisseur"
                        if reste
                        else "Avoir déjà déduit du reste dû de la facture d'origine",
                        "escompte_date_limite": "",
                        "escompte_economie": 0.0,
                    }
                )
            else:
                lignes.append(
                    {
                        "fournisseur": pnom,
                        "facture": ref,
                        "type": "AVOIR",
                        "echeance": due_date.isoformat() if due_date else "",
                        "montant": -reste if reste else 0.0,
                        "iban": iban,
                        "statut": "EXCLUE",
                        "motif": "Avoir non imputé ou non comptabilisé",
                        "escompte_date_limite": "",
                        "escompte_economie": 0.0,
                    }
                )
            continue

        # Facture fournisseur (in_invoice)
        motif_exclusion = ""
        if couleur in {"orange", "rouge"}:
            motif_exclusion = f"Verdict {couleur} (non comptabilisée automatiquement)"
        elif state != "posted":
            motif_exclusion = f"Non comptabilisée (état={state})"
        elif pay_state == "paid":
            motif_exclusion = "Déjà réglée dans Odoo"
        elif reste == 0:
            motif_exclusion = "Soldée par un avoir"
        elif acquittee:
            motif_exclusion = "Facture marquée acquittée (déjà payée)"
        elif due_date is None or due_date > horizon:
            motif_exclusion = f"Échéance au-delà de {horizon.isoformat()}"

        esc_date, esc_eco = _extraire_escompte(escompte_txt, inv_date, reste)
        if motif_exclusion:
            lignes.append(
                {
                    "fournisseur": pnom,
                    "facture": ref,
                    "type": "FACTURE",
                    "echeance": due_date.isoformat() if due_date else "",
                    "montant": reste,
                    "iban": iban,
                    "statut": "EXCLUE",
                    "motif": motif_exclusion,
                    "escompte_date_limite": esc_date,
                    "escompte_economie": esc_eco,
                }
            )
        else:
            motif_incl = "Facture comptabilisée à échéance <= J+30"
            if esc_eco > 0:
                motif_incl += f" (escompte {esc_eco:.2f} € avant le {esc_date})"
            lignes.append(
                {
                    "fournisseur": pnom,
                    "facture": ref,
                    "type": "FACTURE",
                    "echeance": due_date.isoformat() if due_date else "",
                    "montant": reste,
                    "iban": iban,
                    "statut": "INCLUSE",
                    "motif": motif_incl,
                    "escompte_date_limite": esc_date,
                    "escompte_economie": esc_eco,
                }
            )

    incluses = [ln for ln in lignes if ln["statut"] == "INCLUSE"]
    exclues = [ln for ln in lignes if ln["statut"] == "EXCLUE"]
    total_a_payer = round(sum(float(ln["montant"]) for ln in incluses), 2)
    total_escompte = round(sum(float(ln["escompte_economie"]) for ln in incluses), 2)

    # Écriture CSV
    csv_path = dossier_cloture / "proposition_reglement.csv"
    colonnes = [
        "fournisseur",
        "facture",
        "type",
        "echeance",
        "montant",
        "iban",
        "statut",
        "motif",
        "escompte_date_limite",
        "escompte_economie",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        fh.write(f"# {ENTETE_PROPOSITION}\n")
        writer = csv.DictWriter(fh, fieldnames=colonnes)
        writer.writeheader()
        for ln in lignes:
            writer.writerow(ln)

    # Écriture Markdown
    md_path = dossier_cloture / "proposition_reglement.md"
    md_lines = [
        f"# {ENTETE_PROPOSITION}",
        "",
        f"- Date de référence : `{today.isoformat()}` (horizon : `{horizon.isoformat()}`)",
        f"- Pièces incluses : **{len(incluses)}** · Exclues : **{len(exclues)}**",
        f"- Montant net proposé : **{total_a_payer:.2f} €**",
        f"- Économie potentielle d'escompte : **{total_escompte:.2f} €**",
        "",
        "| Fournisseur | Pièce | Type | Échéance | Montant (€) | IBAN (fiche) | Statut | Motif | Escompte |",
        "|---|---|---|---|---:|---|---|---|---|",
    ]
    for ln in lignes:
        esc_str = (
            f"{ln['escompte_economie']:.2f} € (avant {ln['escompte_date_limite']})"
            if ln["escompte_economie"] > 0
            else "—"
        )
        md_lines.append(
            f"| {ln['fournisseur']} | {ln['facture']} | {ln['type']} | {ln['echeance']} | "
            f"{ln['montant']:.2f} | `{ln['iban']}` | {ln['statut']} | {ln['motif']} | {esc_str} |"
        )
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    resume = {
        "date_reference": today.isoformat(),
        "horizon": horizon.isoformat(),
        "nb_incluses": len(incluses),
        "nb_exclues": len(exclues),
        "total_a_payer_eur": total_a_payer,
        "total_escompte_eur": total_escompte,
        "csv": str(csv_path),
        "md": str(md_path),
        "lignes": lignes,
    }
    journal.enregistrer(
        noeud="cloture.paiement",
        type_evt="cloture_paiement",
        contenu={
            "nb_incluses": len(incluses),
            "nb_exclues": len(exclues),
            "total_a_payer_eur": total_a_payer,
            "total_escompte_eur": total_escompte,
        },
    )
    return resume
