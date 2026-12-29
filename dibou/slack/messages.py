"""Texte et boutons envoyés à Slack. Jamais d'IBAN ; tout texte extérieur est échappé."""

from __future__ import annotations

import html
import json
import re
from typing import Any

from dibou.gateway.lecture_pdf import contient_iban
from dibou.validation import PieceAValider

_MOTIFS = {
    "DOUBLON": "déjà reçue",
    "DOUBLON_SUSPECT": "ressemble à une pièce déjà reçue",
    "IBAN_DIFFERENT": "IBAN différent de la fiche fournisseur",
    "FRAUDE_SUSPECTEE": "fraude suspectée",
    "INJECTION_SUSPECTEE": "consigne cachée adressée à l'IA",
    "ECART_MONTANT": "montant différent du bon de commande",
    "SANS_BC": "aucun bon de commande",
    "BC_DEJA_FACTURE": "bon de commande déjà facturé",
    "BC_SANS_NUMERO": "numéro de bon de commande absent",
    "FOURNISSEUR_INCONNU": "fournisseur inconnu",
    "FOURNISSEUR_APPROCHANT": "nom de fournisseur approchant",
    "NON_RECEVABLE": "mention obligatoire manquante",
    "CALCUL_FAUX": "erreur de calcul",
    "TVA_DIFFERENTE": "TVA différente du bon de commande",
    "TVA_ILLEGALE": "taux de TVA illégal",
    "DATE_INCOHERENTE": "date incohérente",
    "HORS_PERIMETRE": "montant hors du périmètre de Dibou",
    "EXTRACTION_DOUTEUSE": "lecture du PDF douteuse",
    "AVOIR_SANS_FACTURE": "facture d'origine introuvable",
    "AVOIR_SUPERIEUR": "avoir supérieur à la facture",
    "OK": "aucune anomalie, en attente de ton accord",
}
# Dibou propose de refuser ; le reste demande une vérification.
_A_REFUSER = {"DOUBLON", "IBAN_DIFFERENT", "FRAUDE_SUSPECTEE", "INJECTION_SUSPECTEE", "TVA_ILLEGALE", "CALCUL_FAUX"}
_LIGNE_RE = re.compile(r"[^\n]+")
_MISE_EN_FORME_RE = re.compile(r"[*_`~.]")


def _montre_iban(texte: str) -> bool:
    """Vrai aussi pour un IBAN mis en forme : `FR76 **3000 6000…**`, `FR76.3000.6000…`."""
    return contient_iban(texte) or contient_iban(_MISE_EN_FORME_RE.sub("", texte))


def masquer_iban(texte: str) -> str:
    texte = _LIGNE_RE.sub(lambda m: "[ligne masquée : IBAN]" if _montre_iban(m.group()) else m.group(), texte)
    return "[texte masqué : IBAN]" if _montre_iban(texte) else texte  # IBAN coupé par un retour à la ligne


def propre(texte: str, limite: int = 1500) -> str:
    """Retire tout ce qui ressemble à un IBAN et neutralise mentions et liens Slack. Idempotent."""
    texte = masquer_iban(html.unescape(texte))
    texte = texte.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return texte if len(texte) <= limite else texte[: limite - 1] + "…"


def euros(montant: float) -> str:
    return f"{montant:,.2f} €".replace(",", " ").replace(".", ",")


def titre(p: PieceAValider) -> str:
    return propre(f"{p.type_piece} {p.ref} — {p.fournisseur} — {euros(p.montant)}", 300)


def proposition(p: PieceAValider) -> str:
    code = p.verdict.verdict_principal
    if code == "OK" and not p.refus:
        return "valider"
    return "refuser" if code in _A_REFUSER else "vérifier avant de valider"


def explication(p: PieceAValider) -> str:
    """Réponse au bouton « Pourquoi ? » : les critères relevés, sans appel au LLM."""
    lignes = [p.verdict.explication] if p.verdict.explication else []
    lignes += [
        f"• {code} ({c.statut}) : {c.preuve}"
        for code, c in p.verdict.criteres.items()
        if c.statut in {"orange", "rouge"}
    ]
    if p.refus:
        lignes.append(f"• Contrôle automatique {p.refus}")
    return propre("\n".join(lignes) or "Dibou n'a relevé aucune anomalie : il attend ton accord.", 2900)


def _bouton(texte: str, action: str, valeur: str, **options: Any) -> dict[str, Any]:
    return {
        "type": "button",
        "action_id": action,
        "text": {"type": "plain_text", "text": texte},
        "value": valeur,
        **options,
    }


def _confirmation(question: str, oui: str) -> dict[str, Any]:
    return {
        "title": {"type": "plain_text", "text": "Confirmer"},
        "text": {"type": "plain_text", "text": question},
        "confirm": {"type": "plain_text", "text": oui},
        "deny": {"type": "plain_text", "text": "Annuler"},
    }


def blocs_piece(p: PieceAValider, run_id: str, url_odoo: str) -> list[dict[str, Any]]:
    motifs = ", ".join(_MOTIFS.get(v, v) for v in p.verdict.verdicts)
    if p.refus and p.verdict.verdict_principal == "OK":
        motifs = f"bloquée par le contrôle {p.refus}"
    valeur = json.dumps({"run": run_id, "piece": p.facture_id, "montant": round(p.montant, 2)})
    lien = f"{url_odoo}/odoo/action-account.action_move_in_invoice_type/{p.facture_id}"
    texte = f"*{titre(p)}*\nRaison : {propre(motifs, 600)}\nDibou propose : *{proposition(p)}*\n<{lien}|Ouvrir dans Odoo>"
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": texte}},
        {
            "type": "actions",
            "elements": [
                _bouton(
                    "Valider", "valider", valeur, style="primary",
                    confirm=_confirmation("La pièce sera comptabilisée dans Odoo. Aucun paiement n'est fait.", "Valider"),
                ),
                _bouton(
                    "Refuser", "refuser", valeur, style="danger",
                    confirm=_confirmation("Le brouillon sera annulé dans Odoo.", "Refuser"),
                ),
                _bouton("Pourquoi ?", "pourquoi", valeur),
            ],
        },
    ]


def blocs_decides(titre_piece: str, decision: str, utilisateur: str, quand: str) -> list[dict[str, Any]]:
    verbe = "✅ Validée" if decision == "valider" else "❌ Refusée"
    texte = f"*{titre_piece}*\n{verbe} par <@{utilisateur}> le {quand}"
    return [{"type": "section", "text": {"type": "mrkdwn", "text": texte}}]
