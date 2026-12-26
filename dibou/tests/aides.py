"""Textes de PDF conformes pour les tests, au format produit par `facture_pdf/`."""

from __future__ import annotations

IBAN_NORDIS = "FR7630006000011234567890189"


def _fr(montant: float) -> str:
    return f"{montant:.2f}".replace(".", ",")


def texte_facture(
    numero: str = "FA-001-2025-0001",
    *,
    titre: str = "FACTURE",
    siren: str = "SIREN 123456789",
    bc: str = "Bon de commande : BC-001-2025-0001",
    emission: str = "10/04/2025",
    echeance: str = "10/05/2025",
    ligne: str | None = None,
    ht: float = 100.0,
    tva: float = 20.0,
    ttc: float | str | None = None,
    iban: str = IBAN_NORDIS,
) -> str:
    """Facture conforme par défaut ; chaque argument permet d'y glisser une seule anomalie."""
    ttc_txt = ttc if isinstance(ttc, str) else _fr(ht + tva if ttc is None else ttc)
    lignes = [
        "Nordis Solutions",
        siren,
        f"IBAN {iban} — BIC AGRIFRPP" if iban else "",
        titre,
        f"N° {numero}",
        f"Émission : {emission}",
        bc,
        "Désignation Qté Unité P.U. HT TVA Montant HT",
        ligne or f"Prestation IT 1 forfait {_fr(ht)} € 20,0 % {_fr(ht)} €",
        f"Total HT {_fr(ht)} €",
        f"TVA 20,0 % (base {_fr(ht)} €) {_fr(tva)} €",
        f"Total TTC {ttc_txt} €",
        f"Échéance : {echeance}",
        "Conditions : Paiement à 30 jours date de facture",
    ]
    return "\n".join(ln for ln in lignes if ln)
