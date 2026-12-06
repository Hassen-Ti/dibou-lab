"""Liste blanche stricte des couples (modèle, méthode) Odoo autorisés par la gateway."""

from __future__ import annotations

from typing import Final

MODELES_PAIEMENT_INTERDITS: Final[frozenset[str]] = frozenset(
    {
        "account.payment",
        "account.payment.register",
        "account.batch.payment",
    }
)

METHODES_PAIEMENT_INTERDITES: Final[frozenset[str]] = frozenset(
    {
        "action_register_payment",
        "action_create_payments",
        "create_payments",
    }
)

MODELES_FOURNISSEUR_LECTURE_SEULE: Final[frozenset[str]] = frozenset(
    {
        "res.partner",
        "res.partner.bank",
    }
)

METHODES_LECTURE: Final[frozenset[str]] = frozenset(
    {"search", "search_read", "read", "search_count"}
)

COUPLES_AUTORISES: Final[dict[str, frozenset[str]]] = {
    "res.users": frozenset({"search", "search_read", "read"}),
    "res.company": frozenset({"search", "search_read", "read"}),
    "res.partner": METHODES_LECTURE,
    "res.partner.bank": METHODES_LECTURE,
    "purchase.order": METHODES_LECTURE,
    "purchase.order.line": METHODES_LECTURE,
    "account.account": frozenset({"search", "search_read", "read"}),
    "account.tax": frozenset({"search", "search_read", "read"}),
    "account.journal": frozenset({"search", "search_read", "read"}),
    "account.analytic.account": frozenset({"search", "search_read", "read"}),
    "account.payment.term": frozenset({"search", "search_read", "read"}),
    "account.payment.term.line": frozenset({"search", "search_read", "read"}),
    "product.product": frozenset({"search", "search_read", "read"}),
    "account.move": frozenset(
        {
            "search",
            "search_read",
            "read",
            "search_count",
            "create",
            "write",
            "button_cancel",
            "action_post",
            "message_post",
        }
    ),
    "account.move.line": frozenset({"search", "search_read", "read"}),
    "ir.attachment": frozenset({"search", "search_read", "read", "create"}),
    "mail.message": frozenset({"search", "search_read", "read"}),
}


class RefusGatewayError(PermissionError):
    """Exception levée lorsque la gateway bloque une action hors liste blanche."""

    def __init__(self, raison: str, modele: str = "", methode: str = "") -> None:
        self.raison = raison
        self.modele = modele
        self.methode = methode
        detail = f"{modele}.{methode}" if modele or methode else ""
        super().__init__(f"Refus gateway ({detail}) : {raison}" if detail else f"Refus gateway : {raison}")


def verifier_appel_odoo(modele: str, methode: str) -> None:
    """Valide qu'un couple (modèle, méthode) est autorisé, ou lève RefusGatewayError."""
    if modele in MODELES_PAIEMENT_INTERDITS or methode in METHODES_PAIEMENT_INTERDITES:
        raise RefusGatewayError(
            "Paiement strictement interdit (règle zéro paiement)",
            modele=modele,
            methode=methode,
        )

    if modele in MODELES_FOURNISSEUR_LECTURE_SEULE and methode not in METHODES_LECTURE:
        raise RefusGatewayError(
            "Écriture interdite sur le référentiel fournisseur / IBAN",
            modele=modele,
            methode=methode,
        )

    methodes_ok = COUPLES_AUTORISES.get(modele)
    if methodes_ok is None or methode not in methodes_ok:
        raise RefusGatewayError(
            "Couple (modèle, méthode) hors liste blanche",
            modele=modele,
            methode=methode,
        )
