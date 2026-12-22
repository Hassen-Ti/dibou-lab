"""Contrôle déterministe à quatre yeux avant toute comptabilisation dans Odoo.

Ce module n'appelle jamais de LLM et n'utilise jamais de valeurs écrites par le LLM
dans le Verdict comme preuve : il recontrôle directement Odoo, le texte PDF extrait
par la gateway, Mailpit et les événements de garde du journal.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from dibou.gateway.journal import JournalJSONL
from dibou.gateway.mailpit import MailpitClient
from dibou.gateway.odoo import OdooGatewayClient

IBAN_FR_RE = re.compile(r"\bFR\d{2}(?:[\s\-]?[A-Z0-9]{4}){5}[\s\-]?[A-Z0-9]{3}\b", re.IGNORECASE)
IBAN_ANY_RE = re.compile(r"\b[A-Z]{2}\d{2}(?:[\s\-]?[A-Z0-9]{4}){2,7}[\s\-]?[A-Z0-9]{1,4}\b", re.IGNORECASE)
_NUMERO_FACTURE_VALIDE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-_/.]{2,}$")
_DATE_SEULE_RE = re.compile(r"^(?:\d{2}[/\-]\d{2}[/\-]\d{4}|\d{4}[/\-]\d{2}[/\-]\d{2})$")
_DIGITS_ONLY_RE = re.compile(r"^\d+$")
_PREFIXE_NON_FACTURE_RE = re.compile(
    r"(?:SIREN|SIRET|TVA|IBAN|BIC|TEL|TÉL|TELEPHONE|TÉLÉPHONE|BON\s+DE\s+COMMANDE|BC|COMMANDE|N°?\s*BC)\s*[:\-]?\s*$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ResultatQuatreYeux:
    ok: bool
    controle: str
    detail: str


def normaliser_iban(iban: str) -> str:
    return re.sub(r"[\s\-]+", "", (iban or "")).upper()


def extraire_ibans_texte(texte: str) -> list[str]:
    trouves: list[str] = []
    for match in IBAN_FR_RE.findall(texte or ""):
        norm = normaliser_iban(match)
        if len(norm) == 27 and norm not in trouves:
            trouves.append(norm)
    return trouves


def _domaine_email(email: str) -> str:
    if not email or "@" not in email:
        return ""
    return email.rsplit("@", 1)[-1].strip().lower()


def _montant_present_dans_texte(montant: float, texte: str) -> bool:
    """Vérifie qu'un montant TTC (au centime) apparaît bien dans le texte du PDF."""
    if not texte:
        return False
    texte_norm = texte.replace("\u00a0", " ").replace("\u202f", " ")
    m2 = f"{montant:.2f}"
    entier, dec = m2.split(".")
    variantes = {
        f"{entier},{dec}",
        f"{entier}.{dec}",
    }
    if len(entier) > 3:
        entier_sep = f"{int(entier):,}".replace(",", " ")
        variantes.add(f"{entier_sep},{dec}")
        variantes.add(f"{entier_sep}.{dec}")
    return any(v in texte_norm for v in variantes)


def _numero_facture_present_dans_texte(ref: str, texte: str) -> tuple[bool, str]:
    """Vérifie C1 : numéro de facture valide (pas une date/nom/BC/SIREN) et imprimé dans le PDF."""
    ref_clean = (ref or "").strip()
    if not ref_clean:
        return False, "Référence (numéro de facture) absente sur le brouillon."
    if not _NUMERO_FACTURE_VALIDE_RE.fullmatch(ref_clean):
        return (
            False,
            f"Référence '{ref_clean}' non conforme à un numéro de facture (espaces ou caractères invalides).",
        )
    if _DATE_SEULE_RE.fullmatch(ref_clean):
        return False, f"Référence '{ref_clean}' est une date, pas un numéro de facture."
    if ref_clean.upper().startswith("BC-"):
        return False, f"Référence '{ref_clean}' est un numéro de bon de commande, pas un numéro de facture."
    if _DIGITS_ONLY_RE.fullmatch(ref_clean) and len(ref_clean) in {9, 14}:
        return False, f"Référence '{ref_clean}' ressemble à un SIREN/SIRET, pas à un numéro de facture."
    if not re.search(r"\d", ref_clean):
        return False, f"Référence '{ref_clean}' ne contient aucun chiffre."
    if not texte:
        return False, "Texte du PDF vide : impossible de confirmer le numéro de facture imprimé."
    texte_norm = texte.replace("\u00a0", " ").replace("\u202f", " ")
    pattern = re.compile(
        rf"(?<![A-Za-z0-9]){re.escape(ref_clean)}(?![A-Za-z0-9])",
        re.IGNORECASE,
    )
    matches = list(pattern.finditer(texte_norm))
    if not matches:
        return (
            False,
            f"Le numéro de facture '{ref_clean}' n'est pas imprimé dans le texte du PDF.",
        )
    for m in matches:
        avant = texte_norm[max(0, m.start() - 25) : m.start()]
        if not _PREFIXE_NON_FACTURE_RE.search(avant):
            return True, ""
    return (
        False,
        f"La valeur '{ref_clean}' n'apparaît que comme identifiant non-facture (SIREN/SIRET/TVA/BC/IBAN) dans le PDF.",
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


def _refuser(
    *,
    odoo: OdooGatewayClient,
    journal: JournalJSONL,
    facture_id: int,
    message_id: str | None,
    controle: str,
    detail: str,
) -> ResultatQuatreYeux:
    journal.enregistrer(
        noeud="gateway.quatre_yeux",
        type_evt="refus_quatre_yeux",
        message_id=message_id,
        contenu={"facture_id": facture_id, "controle": controle, "detail": detail},
    )
    try:
        odoo.message_post(
            facture_id,
            f"[REFUS QUATRE YEUX - {controle}] {detail}",
            message_id=message_id,
        )
    except (RuntimeError, KeyError, OSError) as exc:
        journal.enregistrer(
            noeud="gateway.quatre_yeux",
            type_evt="erreur_note_odoo",
            message_id=message_id,
            contenu={"facture_id": facture_id, "erreur": str(exc)},
        )
    return ResultatQuatreYeux(ok=False, controle=controle, detail=detail)


def verifier_quatre_yeux(
    *,
    odoo: OdooGatewayClient,
    mailpit: MailpitClient,
    journal: JournalJSONL,
    facture_id: int,
    message_id: str,
    piece_index: int = 0,
) -> ResultatQuatreYeux:
    """Exécute tous les contrôles quatre yeux avant comptabilisation."""
    moves = odoo.read(
        "account.move",
        [facture_id],
        fields=[
            "id",
            "state",
            "move_type",
            "partner_id",
            "ref",
            "invoice_date",
            "amount_untaxed",
            "amount_tax",
            "amount_total",
            "invoice_line_ids",
            "reversed_entry_id",
        ],
    )
    if not moves:
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="BROUILLON",
            detail=f"Pièce Odoo {facture_id} introuvable.",
        )
    mv = moves[0]
    if mv.get("state") != "draft":
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="BROUILLON",
            detail=f"Pièce {facture_id} non en brouillon (état={mv.get('state')}).",
        )

    move_type = str(mv.get("move_type") or "")
    if move_type not in {"in_invoice", "in_refund"}:
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="TYPE_PIECE",
            detail=f"Type de pièce non supporté : {move_type}.",
        )

    # 1. Verdict vert journalisé + garde d'action = sûr
    evts_mail = journal.lire_evenements(message_id=message_id)
    verdict_vert_ok = any(
        e.type == "verdict"
        and e.contenu.get("couleur") == "vert"
        and (
            e.contenu.get("piece_index") in (None, piece_index)
            or e.contenu.get("facture_odoo_id") == facture_id
        )
        for e in evts_mail
    )
    if not verdict_vert_ok:
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="VERDICT",
            detail="Aucun verdict vert journalisé pour cette pièce.",
        )

    garde_action_ok = any(
        e.type == "garde_action"
        and str(e.contenu.get("decision", "")).strip().lower() in {"sur", "sûr"}
        for e in evts_mail
    )
    if not garde_action_ok:
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="GARDE_ACTION",
            detail="La garde d'action n'a pas validé l'action (décision 'sûr' absente).",
        )

    # 2. C12 vert dans garde_entree + domaine expéditeur == domaine fiche fournisseur
    garde_entree_ok = any(
        e.type == "garde_entree"
        and str(e.contenu.get("c12", "")).strip().lower() == "vert"
        for e in evts_mail
    )
    if not garde_entree_ok:
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="C12",
            detail="Critère C12 non vert dans l'événement garde_entree du journal.",
        )

    partner_raw = mv.get("partner_id")
    partner_id = partner_raw[0] if isinstance(partner_raw, list) and partner_raw else None
    if not partner_id:
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="C3",
            detail="Aucun fournisseur lié sur le brouillon.",
        )

    partners = odoo.read("res.partner", [partner_id], fields=["id", "name", "email"])
    if not partners:
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="C3",
            detail=f"Fournisseur {partner_id} introuvable dans Odoo.",
        )
    partner = partners[0]
    mail_entrant = mailpit.lire_mail(message_id)
    domaine_exp = _domaine_email(mail_entrant.mail_from)
    domaine_fiche = _domaine_email(str(partner.get("email") or ""))
    if not domaine_exp or not domaine_fiche or domaine_exp != domaine_fiche:
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="C12",
            detail=(
                f"Domaine expéditeur ({domaine_exp}) différent du domaine fiche "
                f"fournisseur ({domaine_fiche})."
            ),
        )

    # 3. Extraction directe du texte du PDF + présence du TTC
    try:
        pdf_info = mailpit.extraire_texte_piece(message_id, piece_index)
    except (RuntimeError, KeyError, IndexError, ValueError, OSError) as exc:
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="PDF",
            detail=f"Impossible d'extraire le texte du PDF : {exc}",
        )
    texte_pdf = str(pdf_info.get("texte") or "")
    amount_untaxed = float(mv.get("amount_untaxed") or 0.0)
    amount_tax = float(mv.get("amount_tax") or 0.0)
    amount_total = float(mv.get("amount_total") or 0.0)

    if not _montant_present_dans_texte(amount_total, texte_pdf):
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="TTC_PDF",
            detail=f"Le montant TTC {amount_total:.2f} € n'apparaît pas dans le texte du PDF.",
        )

    # 4. C2 : somme des lignes = HT et HT + TVA = TTC
    line_ids = list(mv.get("invoice_line_ids") or [])
    if not line_ids:
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="C2",
            detail="Aucune ligne comptable sur le brouillon.",
        )
    lines = odoo.read(
        "account.move.line",
        line_ids,
        fields=["id", "price_subtotal", "tax_ids", "purchase_line_id", "display_type"],
    )
    prod_lines = [ln for ln in lines if ln.get("display_type") in (False, None, "product")]
    somme_lignes = round(sum(float(ln.get("price_subtotal") or 0.0) for ln in prod_lines), 2)
    if abs(somme_lignes - round(amount_untaxed, 2)) > 0.01:
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="C2",
            detail=f"Somme des lignes ({somme_lignes:.2f}) != HT ({amount_untaxed:.2f}).",
        )
    if abs(round(amount_untaxed + amount_tax, 2) - round(amount_total, 2)) > 0.01:
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="C2",
            detail=(
                f"HT ({amount_untaxed:.2f}) + TVA ({amount_tax:.2f}) "
                f"!= TTC ({amount_total:.2f})."
            ),
        )

    # 5. C4 : IBAN imprimé dans le PDF == IBAN fiche (ou absent)
    ibans_pdf = extraire_ibans_texte(texte_pdf)
    if ibans_pdf:
        banks = odoo.search_read(
            "res.partner.bank",
            domain=[["partner_id", "=", partner_id]],
            fields=["id", "account_number"],
        )
        ibans_fiche = {normaliser_iban(str(b.get("account_number") or "")) for b in banks}
        ibans_fiche.discard("")
        for iban_pdf in ibans_pdf:
            if iban_pdf not in ibans_fiche:
                return _refuser(
                    odoo=odoo,
                    journal=journal,
                    facture_id=facture_id,
                    message_id=message_id,
                    controle="C4",
                    detail=(
                        f"IBAN du PDF ({iban_pdf}) différent de la fiche fournisseur "
                        f"({sorted(ibans_fiche)})."
                    ),
                )

    # 6. Profil AVOIR (in_refund)
    if move_type == "in_refund":
        rev_raw = mv.get("reversed_entry_id")
        orig_id = rev_raw[0] if isinstance(rev_raw, list) and rev_raw else None
        if not orig_id:
            return _refuser(
                odoo=odoo,
                journal=journal,
                facture_id=facture_id,
                message_id=message_id,
                controle="A1",
                detail="Avoir non lié à une facture d'origine (reversed_entry_id absent).",
            )
        orig_list = odoo.read(
            "account.move",
            [orig_id],
            fields=["id", "state", "move_type", "partner_id", "amount_total"],
        )
        if not orig_list:
            return _refuser(
                odoo=odoo,
                journal=journal,
                facture_id=facture_id,
                message_id=message_id,
                controle="A1",
                detail=f"Facture d'origine {orig_id} introuvable.",
            )
        orig = orig_list[0]
        orig_partner = orig["partner_id"][0] if isinstance(orig.get("partner_id"), list) else None
        if (
            orig.get("move_type") != "in_invoice"
            or orig.get("state") != "posted"
            or orig_partner != partner_id
        ):
            return _refuser(
                odoo=odoo,
                journal=journal,
                facture_id=facture_id,
                message_id=message_id,
                controle="A1",
                detail=(
                    f"Facture d'origine {orig_id} invalide "
                    f"(type={orig.get('move_type')}, état={orig.get('state')}, "
                    f"fournisseur={orig_partner})."
                ),
            )

        autres_avoirs = odoo.search_read(
            "account.move",
            domain=[
                ["move_type", "=", "in_refund"],
                ["reversed_entry_id", "=", orig_id],
                ["state", "=", "posted"],
                ["id", "!=", facture_id],
            ],
            fields=["id", "amount_total"],
        )
        deja_impute = sum(float(a.get("amount_total") or 0.0) for a in autres_avoirs)
        reste_imputable = round(float(orig.get("amount_total") or 0.0) - deja_impute, 2)
        if round(amount_total, 2) > reste_imputable + 0.01:
            return _refuser(
                odoo=odoo,
                journal=journal,
                facture_id=facture_id,
                message_id=message_id,
                controle="A2",
                detail=(
                    f"TTC de l'avoir ({amount_total:.2f} €) supérieur au reste imputable "
                    f"sur la facture {orig_id} ({reste_imputable:.2f} €)."
                ),
            )
        return ResultatQuatreYeux(ok=True, controle="OK", detail="Contrôles quatre yeux avoir OK.")

    # 7. Profil FACTURE (in_invoice) : C1, C5, C6, C7, C8, C10
    c1_ok, c1_detail = _numero_facture_present_dans_texte(str(mv.get("ref") or ""), texte_pdf)
    if not c1_ok:
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="C1",
            detail=c1_detail,
        )

    po_line_ids = sorted(
        {
            ln["purchase_line_id"][0]
            for ln in prod_lines
            if isinstance(ln.get("purchase_line_id"), list) and ln["purchase_line_id"]
        }
    )
    if not po_line_ids:
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="C5",
            detail="Aucune ligne de bon de commande liée sur le brouillon.",
        )

    po_lines = odoo.read(
        "purchase.order.line",
        po_line_ids,
        fields=["id", "order_id", "tax_ids"],
    )
    po_ids = sorted(
        {pl["order_id"][0] for pl in po_lines if isinstance(pl.get("order_id"), list)}
    )
    if len(po_ids) != 1:
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="C5",
            detail=f"La facture doit être liée à un unique BC (trouvés={po_ids}).",
        )
    po_id = po_ids[0]
    pos = odoo.read(
        "purchase.order",
        [po_id],
        fields=["id", "name", "state", "partner_id", "amount_total", "order_line"],
    )
    if not pos:
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="C5",
            detail=f"Bon de commande {po_id} introuvable.",
        )
    po = pos[0]
    po_partner = po["partner_id"][0] if isinstance(po.get("partner_id"), list) else None
    if po.get("state") not in {"purchase", "done"} or po_partner != partner_id:
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="C5",
            detail=f"BC {po.get('name')} non confirmé ou fournisseur différent.",
        )

    # C5 : BC non déjà facturé par une autre pièce non annulée
    all_po_line_ids = list(po.get("order_line") or [])
    autres_lignes_bc = odoo.search_read(
        "account.move.line",
        domain=[
            ["purchase_line_id", "in", all_po_line_ids],
            ["move_id", "!=", facture_id],
            ["parent_state", "!=", "cancel"],
        ],
        fields=["id", "move_id"],
        limit=1,
    )
    if autres_lignes_bc:
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="C5",
            detail=f"Le BC {po.get('name')} est déjà facturé (autre pièce={autres_lignes_bc[0]['move_id']}).",
        )

    # C6 : écart TTC avec le BC <= 0,05 €
    po_total = float(po.get("amount_total") or 0.0)
    ecart_ttc = abs(round(amount_total - po_total, 2))
    if ecart_ttc > 0.05:
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="C6",
            detail=f"Écart TTC facture ({amount_total:.2f}) vs BC ({po_total:.2f}) = {ecart_ttc:.2f} € > 0,05 €.",
        )

    # C7 : taux de TVA identiques au BC
    po_tax_ids = {tid for pl in po_lines for tid in (pl.get("tax_ids") or [])}
    inv_tax_ids = {tid for ln in prod_lines for tid in (ln.get("tax_ids") or [])}
    all_tax_ids = sorted(po_tax_ids | inv_tax_ids)
    if all_tax_ids:
        taxes = odoo.read("account.tax", all_tax_ids, fields=["id", "amount"])
        rate_by_id = {int(t["id"]): round(float(t.get("amount") or 0.0), 2) for t in taxes}
        po_rates = {rate_by_id.get(tid) for tid in po_tax_ids}
        inv_rates = {rate_by_id.get(tid) for tid in inv_tax_ids}
        if po_rates != inv_rates:
            return _refuser(
                odoo=odoo,
                journal=journal,
                facture_id=facture_id,
                message_id=message_id,
                controle="C7",
                detail=f"Taux de TVA facture ({sorted(inv_rates)}) != BC ({sorted(po_rates)}).",
            )

    # C8 : aucune autre pièce non annulée du même fournisseur avec même ref ou même montant à < 30j
    ref_norm = str(mv.get("ref") or "").strip().lower()
    inv_date = _parse_date(mv.get("invoice_date"))
    autres_factures = odoo.search_read(
        "account.move",
        domain=[
            ["move_type", "=", "in_invoice"],
            ["partner_id", "=", partner_id],
            ["state", "!=", "cancel"],
            ["id", "!=", facture_id],
        ],
        fields=["id", "ref", "amount_total", "invoice_date", "state"],
    )
    for autre in autres_factures:
        autre_ref = str(autre.get("ref") or "").strip().lower()
        if ref_norm and autre_ref and ref_norm == autre_ref:
            return _refuser(
                odoo=odoo,
                journal=journal,
                facture_id=facture_id,
                message_id=message_id,
                controle="C8",
                detail=f"Doublon exact de référence '{mv.get('ref')}' avec la pièce {autre['id']}.",
            )
        autre_ttc = float(autre.get("amount_total") or 0.0)
        autre_date = _parse_date(autre.get("invoice_date"))
        if abs(autre_ttc - amount_total) <= 0.01 and inv_date and autre_date:
            ecart_jours = abs((inv_date - autre_date).days)
            if ecart_jours < 30:
                return _refuser(
                    odoo=odoo,
                    journal=journal,
                    facture_id=facture_id,
                    message_id=message_id,
                    controle="C8",
                    detail=(
                        f"Doublon suspect : même montant ({amount_total:.2f} €) que la pièce "
                        f"{autre['id']} à {ecart_jours} jour(s) d'écart (< 30 j)."
                    ),
                )

    # C10 : TTC entre 50 et 500 €
    if amount_total < 50.0 or amount_total > 500.0:
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="C10",
            detail=f"Montant TTC ({amount_total:.2f} €) hors périmètre [50 €, 500 €].",
        )

    return ResultatQuatreYeux(ok=True, controle="OK", detail="Contrôles quatre yeux facture OK.")
