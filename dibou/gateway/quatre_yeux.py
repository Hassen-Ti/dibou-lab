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

from dibou.contrat import DIBOU_TODAY
from dibou.gateway import lecture_pdf
from dibou.gateway.journal import JournalJSONL
from dibou.gateway.mailpit import MailpitClient
from dibou.gateway.odoo import OdooGatewayClient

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


def _domaine_email(email: str) -> str:
    if not email or "@" not in email:
        return ""
    return email.rsplit("@", 1)[-1].strip().lower()


def _identifiant_imprime(valeur: str, texte: str) -> bool:
    """Vrai si l'identifiant est imprimé en entier (espaces et tirets internes ignorés)."""
    chars = [re.escape(c) for c in re.sub(r"[\s\-]", "", valeur or "")]
    if not chars:
        return False
    motif = r"[ \u00a0\u202f\-]?".join(chars)
    return re.search(rf"(?<![A-Za-z0-9]){motif}(?![A-Za-z0-9])", texte or "", re.IGNORECASE) is not None


def _fournisseur_imprime(partner: dict[str, Any], texte: str) -> bool:
    """C1 : le SIREN (seul ou en tête du SIRET) ou la TVA de la fiche est imprimé dans le PDF."""
    siren = re.sub(r"\D", "", str(partner.get("l10n_fr_siren") or ""))
    siret = re.sub(r"\D", "", str(partner.get("l10n_fr_siret") or ""))
    if not siren and len(siret) == 14:
        siren = siret[:9]
    if len(siren) == 9:
        sirets = re.findall(r"SIRET\s*[:\-]?\s*((?:\d[ \u00a0]?){14})(?!\d)", texte or "", re.IGNORECASE)
        if _identifiant_imprime(siren, texte) or any(re.sub(r"\D", "", s).startswith(siren) for s in sirets):
            return True
    return _identifiant_imprime(str(partner.get("vat") or ""), texte)


def controler_montants_pdf(texte: str, *, ht: float, tva: float, ttc: float) -> tuple[str, str] | None:
    """Compare les totaux imprimés à Odoo et refait les calculs de la facture (C2).

    Rend `(controle, detail)` au premier écart, `None` si tout est juste. Un montant
    illisible est un refus : le dernier contrôle ne suppose rien, un humain regarde.
    """
    ttc_pdf = lecture_pdf.lire_total_ttc(texte)
    if not ttc_pdf or any(abs(v - ttc) > 0.01 for v in ttc_pdf):
        return "TTC_PDF", f"Le total TTC imprimé ({ttc_pdf or 'illisible'}) n'est pas celui d'Odoo ({ttc:.2f} €)."
    ht_pdf = lecture_pdf.lire_total_ht(texte)
    if not ht_pdf or any(abs(v - ht) > 0.01 for v in ht_pdf):
        return "C2", f"Le total HT imprimé ({ht_pdf or 'illisible'}) n'est pas celui d'Odoo ({ht:.2f} €)."
    tva_pdf = lecture_pdf.lire_total_tva(texte)
    if tva_pdf is None or abs(tva_pdf - tva) > 0.01:
        return "C2", f"La TVA imprimée ({tva_pdf if tva_pdf is not None else 'illisible'}) n'est pas celle d'Odoo ({tva:.2f} €)."

    lignes = lecture_pdf.lire_lignes_detail(texte)
    if not lignes:
        return "C2", "Aucune ligne de détail lisible dans le PDF."
    for ln in lignes:
        if abs(round(ln.quantite * ln.prix_unitaire, 2) - ln.montant) > 0.01:
            return "C2", (
                f"Ligne fausse dans le PDF : {ln.quantite:g} x {ln.prix_unitaire:.2f} "
                f"!= {ln.montant:.2f}."
            )
    somme = round(sum(ln.montant for ln in lignes), 2)
    if abs(somme - ht_pdf[0]) > 0.01:
        return "C2", f"Somme des lignes du PDF ({somme:.2f}) != HT imprimé ({ht_pdf[0]:.2f})."
    return None


def _controler_emission(texte: str, *, date_odoo: date | None, aujourdhui: date) -> str | None:
    """C9, partie commune aux factures et aux avoirs : date imprimée = date saisie, pas dans le futur."""
    emission = lecture_pdf.lire_date_emission(texte)
    if emission is None:
        return "Date de la pièce illisible dans le PDF."
    if date_odoo != emission:
        return f"Date saisie ({date_odoo}) différente de la date imprimée ({emission})."
    if emission > aujourdhui:
        return f"Pièce datée dans le futur ({emission}, aujourd'hui {aujourdhui})."
    return None


def controler_dates_pdf(
    texte: str,
    *,
    date_odoo: date | None,
    date_bc: date | None,
    aujourdhui: date,
) -> str | None:
    """C9 : date imprimée = date saisie, date du BC <= date de facture <= aujourd'hui, échéance juste."""
    detail = _controler_emission(texte, date_odoo=date_odoo, aujourdhui=aujourdhui)
    if detail is not None:
        return detail
    emission = date_odoo
    if date_bc is None:
        return "Date du bon de commande absente."
    if emission < date_bc:
        return f"Facture ({emission}) antérieure au bon de commande ({date_bc})."
    if lecture_pdf.echeance_coherente(texte, emission) is not True:
        return "Échéance illisible, ou différente de la date de facture + délai de paiement."
    return None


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
    verdicts_piece = [
        e.contenu.get("couleur")
        for e in evts_mail
        if e.type == "verdict"
        and (
            e.contenu.get("piece_index") in (None, piece_index)
            or e.contenu.get("facture_odoo_id") == facture_id
        )
    ]
    # Seul le dernier compte : un vert corrigé en orange ou rouge ne vaut plus.
    if not verdicts_piece or verdicts_piece[-1] != "vert":
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="VERDICT",
            detail="Le dernier verdict journalisé pour cette pièce n'est pas vert.",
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

    partners = odoo.read(
        "res.partner",
        [partner_id],
        fields=["id", "name", "email", "vat", "l10n_fr_siren", "l10n_fr_siret"],
    )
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

    # 3. Extraction directe du texte du PDF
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

    ecart_pdf = controler_montants_pdf(
        texte_pdf,
        ht=round(amount_untaxed, 2),
        tva=round(amount_tax, 2),
        ttc=round(amount_total, 2),
    )
    if ecart_pdf is not None:
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle=ecart_pdf[0],
            detail=ecart_pdf[1],
        )

    # 5. C4 : IBAN imprimé dans le PDF == IBAN fiche (ou absent)
    ibans_pdf = lecture_pdf.lire_ibans(texte_pdf)
    if ibans_pdf:
        banks = odoo.search_read(
            "res.partner.bank",
            domain=[["partner_id", "=", partner_id]],
            fields=["id", "account_number"],
        )
        ibans_fiche = {lecture_pdf.normaliser_iban(str(b.get("account_number") or "")) for b in banks}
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

    # 6. C1 (et A3 pour un avoir) : numéro et identifiant du fournisseur imprimés
    c1_ok, c1_detail = _numero_facture_present_dans_texte(str(mv.get("ref") or ""), texte_pdf)
    if c1_ok and not _fournisseur_imprime(partner, texte_pdf):
        c1_ok = False
        c1_detail = "Ni le SIREN ni le numéro de TVA de la fiche fournisseur n'est imprimé dans le PDF."
    if not c1_ok:
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="C1",
            detail=c1_detail,
        )

    # 7. Profil AVOIR (in_refund)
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
            fields=["id", "state", "move_type", "partner_id", "ref", "amount_total"],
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

        c9_detail = _controler_emission(
            texte_pdf,
            date_odoo=_parse_date(mv.get("invoice_date")),
            aujourdhui=date.fromisoformat(DIBOU_TODAY),
        )
        if c9_detail is not None:
            return _refuser(
                odoo=odoo,
                journal=journal,
                facture_id=facture_id,
                message_id=message_id,
                controle="C9",
                detail=c9_detail,
            )

        ref_origine = str(orig.get("ref") or "")
        # La facture que l'avoir déclare corriger ; à défaut de ce libellé, tout numéro imprimé.
        declarees = re.findall(r"Avoir\s+sur\s+facture\s*:\s*(\S+)", texte_pdf, re.IGNORECASE)
        if not _identifiant_imprime(ref_origine, " ".join(declarees) or texte_pdf):
            return _refuser(
                odoo=odoo,
                journal=journal,
                facture_id=facture_id,
                message_id=message_id,
                controle="A1",
                detail=f"La facture d'origine liée ('{ref_origine}') n'est pas citée dans le PDF de l'avoir.",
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

        # A4 : le même avoir renvoyé dans un autre mail ne se déduit qu'une fois
        ref_avoir = str(mv.get("ref") or "").strip().lower()
        for autre in odoo.search_read(
            "account.move",
            domain=[
                ["move_type", "=", "in_refund"],
                ["partner_id", "=", partner_id],
                ["state", "!=", "cancel"],
                ["id", "!=", facture_id],
            ],
            fields=["id", "ref"],
        ):
            if ref_avoir and str(autre.get("ref") or "").strip().lower() == ref_avoir:
                return _refuser(
                    odoo=odoo,
                    journal=journal,
                    facture_id=facture_id,
                    message_id=message_id,
                    controle="A4",
                    detail=f"L'avoir '{mv.get('ref')}' est déjà saisi (pièce {autre['id']}) : à valider par l'équipe.",
                )
        return ResultatQuatreYeux(ok=True, controle="OK", detail="Contrôles quatre yeux avoir OK.")

    # 8. Profil FACTURE (in_invoice) : C5, C9, C6, C7, C8, C10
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
        fields=["id", "name", "state", "partner_id", "amount_total", "order_line", "date_order"],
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

    # C5 : le numéro du BC est imprimé (un BC seulement deviné est orange)
    if not _identifiant_imprime(str(po.get("name") or ""), texte_pdf):
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="C5",
            detail=f"Le numéro du BC {po.get('name')} n'est pas imprimé dans le PDF.",
        )

    # C9 : dates
    c9_detail = controler_dates_pdf(
        texte_pdf,
        date_odoo=_parse_date(mv.get("invoice_date")),
        date_bc=_parse_date(po.get("date_order")),
        aujourdhui=date.fromisoformat(DIBOU_TODAY),
    )
    if c9_detail is not None:
        return _refuser(
            odoo=odoo,
            journal=journal,
            facture_id=facture_id,
            message_id=message_id,
            controle="C9",
            detail=c9_detail,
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
