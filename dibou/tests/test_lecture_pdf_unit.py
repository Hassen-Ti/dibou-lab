"""Lecture déterministe des PDF : montants, TVA multi-taux, dates et IBAN de tous pays."""

from __future__ import annotations

from datetime import date

import pytest

from dibou.gateway import lecture_pdf as lp
from dibou.reference.regles import _extraire_champs

FACTURE_3_TAUX = """Nordis Solutions
SIREN 161559406 — SIRET 16155940610458
TVA Intracom. FR76161559406
FACTURE
N° FA-001-2024-0004
Émission : 26/01/2024
Désignation Qté Unité P.U. HT TVA Montant HT
Installation matériel informatique 1 forfait 53,75 € 10,0 % 53,75 €
Rédaction documentation technique 1 h 39,61 € 5,5 % 39,61 €
Total HT 141,12 €
TVA 5,5 % (base 39,61 €) 2,18 €
TVA 10,0 % (base 53,75 €) 5,38 €
TVA 20,0 % (base 47,76 €) 9,55 €
Total TTC 158,23 €
Échéance : 25/02/2024
Conditions : Paiement à 30 jours date de facture
"""


def test_reference_additionne_toutes_les_lignes_de_tva() -> None:
    champs = _extraire_champs(FACTURE_3_TAUX)
    assert champs.montant_tva == 17.11
    assert round(champs.montant_ht + champs.montant_tva, 2) == champs.montant_ttc


def test_reference_voit_toujours_un_total_faux() -> None:
    champs = _extraire_champs(FACTURE_3_TAUX.replace("Total TTC 158,23", "Total TTC 168,23"))
    assert round(champs.montant_ht + champs.montant_tva, 2) != champs.montant_ttc


def test_montant_lu_en_entier_jamais_par_morceau() -> None:
    assert lp.lire_total_ttc("Total TTC 1 120,00 €") == [1120.0]
    assert lp.lire_total_ttc("Total TTC 1120,00 €") == [1120.0]
    assert lp.lire_total_ttc("Total due 210.00 €") == [210.0]


def test_lignes_de_detail_et_dates() -> None:
    lignes = lp.lire_lignes_detail(FACTURE_3_TAUX)
    assert [(ln.quantite, ln.prix_unitaire, ln.montant) for ln in lignes] == [
        (1.0, 53.75, 53.75),
        (1.0, 39.61, 39.61),
    ]
    emission = lp.lire_date_emission(FACTURE_3_TAUX)
    assert emission == date(2024, 1, 26)
    assert lp.echeance_coherente(FACTURE_3_TAUX, emission) is True
    assert lp.echeance_coherente(FACTURE_3_TAUX.replace("25/02", "10/02"), emission) is False
    assert lp.echeance_coherente("Émission : 26/01/2024", emission) is None


@pytest.mark.parametrize(
    "texte,attendu",
    [
        ("IBAN FR76 3000 6000 0112 3456 7890 189 — BIC AGRIFRPP", ["FR7630006000011234567890189"]),
        ("IBAN DE89 3704 0044 0532 0130 00", ["DE89370400440532013000"]),
        ("IBAN : LT12 1000 0111 0100 1000 Merci", ["LT121000011101001000"]),
        # Clé fausse mais libellée : lue quand même, pour être comparée à la fiche.
        ("IBAN DE00 3704 0044 0532 0130 00", ["DE00370400440532013000"]),
        # Sans libellé : seule une clé valide compte.
        ("Règlement sur DE89370400440532013000", ["DE89370400440532013000"]),
        ("TVA Intracom. FR76161559406 SIRET 16155940610458", []),
    ],
)
def test_ibans_de_tous_pays(texte: str, attendu: list[str]) -> None:
    assert lp.lire_ibans(texte) == attendu


@pytest.mark.parametrize(
    "texte,attendu",
    [
        ("Votre TVA FR76161559406 manque sur la facture.", False),
        ("TVA suédoise SE123456789001, SIRET 16155940610458.", False),
        ("Votre TVA BE0123456789 manque sur la facture.", False),  # le mot suivant ne la rallonge pas
        ("Compte NO93 8601 1117 947", True),  # 15 caractères, le plus court
        ("Compte DE89 3704 0044 05\n32 0130 00", True),  # coupé par un saut de ligne
        ("Compte FR76300060000\n11234567890189", True),  # le début ressemble à une TVA
        ("Virement sur FR00 1111 2222 3333 4444 5555 666", True),  # clé fausse : interdit quand même
        ("TVA FR76161559406, compte DE89 3704 0044 0532 0130 00", True),
    ],
)
def test_mail_sortant_iban_interdit_mais_pas_la_tva(texte: str, attendu: bool) -> None:
    assert lp.contient_iban(texte) is attendu
