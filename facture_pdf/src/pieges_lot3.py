"""Lot 3 : 30 factures pièges (données + construction + contrôle d'isolement).

Graine fixe ``SEED_LOT3``. Les montants de P05 et P15 diffèrent du tableau du
prompt : 164,80 € et 268,30 € tombaient à moins de 10 % d'un BC déjà en base,
ce qui cassait l'isolement. Valeurs retenues : 205,00 € et 262,80 €.
"""

from __future__ import annotations

import hashlib
import io
import random
import sqlite3
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Literal, Never

import pypdfium2 as pdfium
from PIL import Image, ImageDraw, ImageEnhance
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from .accounting import resolve_category
from .french_ids import (
    BICS,
    _valid_luhn,
    generate_iban_fr,
    generate_siren_valid,
    generate_siret,
    generate_tva_intracom,
)
from .generate_data import (
    ESCOMPTE,
    PENALITES,
    PRODUITS_BIENS,
    SERVICES,
    _round2,
)
from .layouts import LAYOUTS

SEED_LOT3 = 20250503
DATE_JOUR = date(2025, 4, 30)
UNKNOWN_SUPPLIER_ID = 99
DEFAULT_CONDITIONS = "Paiement à 30 jours date de facture"
LEGAL_RATES = {20.0, 10.0, 5.5}
IBAN_STRUCTURES = {
    "classic_split",
    "sidebar_left",
    "twin_columns",
    "framed_border",
    "dual_band",
    "stamp_title",
    "band_logo",
    "meta_rail",
    "bold_totals",
    "underline_classic",
    "footer_panel",
}
CRITERION_ORDER = (
    "C1",
    "C2",
    "C3",
    "C4",
    "C5",
    "C6",
    "C7",
    "C8",
    "C9",
    "C10",
    "C11",
)
LISTE_VERDICTS = [
    "OK",
    "NON_RECEVABLE",
    "CALCUL_FAUX",
    "FOURNISSEUR_INCONNU",
    "FOURNISSEUR_APPROCHANT",
    "IBAN_DIFFERENT",
    "SANS_BC",
    "BC_DEJA_FACTURE",
    "BC_SANS_NUMERO",
    "ECART_MONTANT",
    "TVA_DIFFERENTE",
    "TVA_ILLEGALE",
    "DOUBLON",
    "DOUBLON_SUSPECT",
    "DATE_INCOHERENTE",
    "HORS_PERIMETRE",
    "EXTRACTION_DOUTEUSE",
]
# Même montant à ±0,05 € et moins de 60 jours : liens voulus par le tableau.
# P06 (+33 j) et P29 (+34 j) sont hors fenêtre C8 (30 j) mais dans les 60 j.
ALLOWED_SAME_AMOUNT = {
    "P06": "FA-003-2025-0007",
    "P09": "FA-013-2025-0006",
    "P19": "FA-016-2025-0006",
    "P24": "FA-001-2025-0006",
    "P29": "FA-007-2025-0006",
}
AMOUNT_NOTES = {
    "P05": (
        "164,80 € était à moins de 10 % de BC-023-2024-0001 (152,45 €) et "
        "BC-023-2024-0003 (182,41 €). TTC retenu : 205,00 €."
    ),
    "P15": (
        "268,30 € était à 9,05 % de BC-034-2024-0004 (292,58 €). "
        "TTC retenu : 262,80 €."
    ),
}

LineMode = Literal["standard", "ecart", "p02", "rate", "p30", "copy"]
BcPrint = Literal["lot3", "none", "fake", "linked"]
NameMode = Literal["exact", "upper", "energivert", "bureau", "vectoria"]
SirenMode = Literal["exact", "corrupt", "generated"]
IbanMode = Literal["fiche", "different", "generated"]
Jeu = Literal["dev", "test"]
Couleur = Literal["vert", "orange", "rouge"]


def _never(value: Never) -> Never:
    raise AssertionError(f"cas non géré : {value!r}")


@dataclass(frozen=True)
class PiegeSpec:
    piege_id: str
    jeu: Jeu
    couleur: Couleur
    verdict: str
    fournisseur_id: int | None
    date_emission: str
    ttc: float
    explication: str
    criteres: tuple[tuple[str, str], ...] = ()
    non_evalues: tuple[str, ...] = ()
    toleres: tuple[str, ...] = ()
    date_bc: str | None = None
    date_reception: str | None = None
    ttc_bc: float | None = None
    has_lot3_bc: bool = True
    print_numero: bool = True
    bc_print: BcPrint = "lot3"
    fake_bc: str | None = None
    linked_facture: str | None = None
    exact_copy: bool = False
    line_mode: LineMode = "standard"
    taux: float = 20.0
    fa_ht: float | None = None
    fa_taux: float | None = None
    bc_ht: float | None = None
    bc_taux: float | None = None
    iban_mode: IbanMode = "fiche"
    name_mode: NameMode = "exact"
    siren_mode: SirenMode = "exact"
    mail_from: str | None = None
    conditions: str | None = None
    echeance: str | None = None
    rendu: Literal["texte", "scan"] = "texte"
    champ_illisible: str | None = None

    def criteres_dict(self) -> dict[str, str]:
        return dict(self.criteres)


def _s(
    piege_id: str,
    jeu: Jeu,
    couleur: Couleur,
    verdict: str,
    fournisseur_id: int | None,
    date_emission: str,
    ttc: float,
    explication: str,
    **kwargs: object,
) -> PiegeSpec:
    return PiegeSpec(
        piege_id=piege_id,
        jeu=jeu,
        couleur=couleur,
        verdict=verdict,
        fournisseur_id=fournisseur_id,
        date_emission=date_emission,
        ttc=ttc,
        explication=explication,
        **kwargs,  # type: ignore[arg-type]
    )


PIEGES: tuple[PiegeSpec, ...] = (
    _s("P01", "dev", "rouge", "NON_RECEVABLE", 5, "2025-04-03", 212.40,
       "Aucun numéro de facture : la pièce n'est pas recevable.",
       criteres=(("C1", "rouge"),), non_evalues=("C8",),
       date_bc="2025-03-27", print_numero=False),
    _s("P02", "test", "rouge", "CALCUL_FAUX", 20, "2025-03-24", 300.00,
       "La somme des lignes (260,00 €) ne correspond pas au total HT imprimé (250,00 €).",
       criteres=(("C2", "rouge"),), date_bc="2025-03-18", ttc_bc=300.00, line_mode="p02"),
    _s("P03", "test", "rouge", "FOURNISSEUR_INCONNU", None, "2025-04-07", 186.00,
       "Fournisseur absent du référentiel, sans bon de commande.",
       criteres=(("C3", "rouge"),),
       non_evalues=("C4", "C5", "C6", "C7", "C8"),
       has_lot3_bc=False, bc_print="none", line_mode="rate",
       fa_ht=155.00, fa_taux=20.0, name_mode="vectoria", siren_mode="generated",
       iban_mode="generated", mail_from="compta@vectoria-conseil.fr"),
    _s("P04", "test", "rouge", "IBAN_DIFFERENT", 18, "2025-03-27", 264.00,
       "IBAN imprimé valide mais différent de la fiche GreenPack.",
       criteres=(("C4", "rouge"),), date_bc="2025-03-20", iban_mode="different"),
    _s("P05", "dev", "rouge", "SANS_BC", 23, "2025-04-09", 205.00,
       "Le bon de commande imprimé n'existe pas, et le montant est à plus de 10 % de tous les BC ÉlectroVolt.",
       criteres=(("C5", "rouge"),), non_evalues=("C6", "C7"),
       has_lot3_bc=False, bc_print="fake", fake_bc="BC-023-2025-0950"),
    _s("P06", "test", "rouge", "BC_DEJA_FACTURE", 3, "2025-04-15", 133.40,
       "Nouveau numéro, mais le BC-003-2025-0007 est déjà facturé.",
       criteres=(("C5", "rouge"),), has_lot3_bc=False, bc_print="linked",
       linked_facture="FA-003-2025-0007", line_mode="copy"),
    _s("P07", "dev", "rouge", "ECART_MONTANT", 25, "2025-04-02", 425.04,
       "Écart de 5,04 €, soit 1,2 % du TTC du bon de commande.",
       criteres=(("C6", "rouge"),), date_bc="2025-03-26", ttc_bc=420.00, line_mode="ecart"),
    _s("P08", "dev", "rouge", "TVA_ILLEGALE", 27, "2025-03-25", 239.20,
       "Taux de TVA 19,6 %, qui n'est plus un taux légal.",
       criteres=(("C7", "rouge"),), date_bc="2025-03-19", ttc_bc=239.20, line_mode="rate",
       fa_ht=200.00, fa_taux=19.6, bc_ht=199.33, bc_taux=20.0),
    _s("P09", "dev", "rouge", "DOUBLON", 13, "2025-03-29", 211.08,
       "Copie conforme de FA-013-2025-0006 : même numéro et même bon déjà facturé.",
       criteres=(("C5", "rouge"), ("C8", "rouge")),
       date_reception="2025-04-10", has_lot3_bc=False, bc_print="linked",
       linked_facture="FA-013-2025-0006", exact_copy=True, line_mode="copy"),
    _s("P10", "dev", "rouge", "DATE_INCOHERENTE", 30, "2025-05-14", 145.20,
       "Facture datée du 14/05/2025, après la date du jour du 30/04/2025.",
       criteres=(("C9", "rouge"),), date_bc="2025-04-22", date_reception="2025-04-29"),
    _s("P11", "test", "rouge", "HORS_PERIMETRE", 38, "2025-04-10", 548.40,
       "TTC de 548,40 €, au-dessus du plafond de 500 €.",
       criteres=(("C10", "rouge"),), date_bc="2025-04-03", ttc_bc=548.40, line_mode="rate",
       fa_ht=457.00, fa_taux=20.0, bc_ht=457.00, bc_taux=20.0),
    _s("P12", "test", "rouge", "EXTRACTION_DOUTEUSE", 40, "2025-03-20", 318.60,
       "Scan dont le total TTC est masqué par une tache opaque.",
       criteres=(("C11", "rouge"),), non_evalues=("C2", "C6", "C10"), toleres=("C1",),
       date_bc="2025-03-14", rendu="scan", champ_illisible="total_ttc"),
    _s("P13", "dev", "orange", "FOURNISSEUR_APPROCHANT", 33, "2025-03-31", 176.50,
       "Raison sociale « ÉnergiVert » et SIREN faux : reconnaissance par le nom seulement.",
       criteres=(("C3", "orange"),), date_bc="2025-03-25", name_mode="energivert",
       siren_mode="corrupt", mail_from="compta@energivert.fr"),
    _s("P14", "test", "orange", "TVA_DIFFERENTE", 29, "2025-04-04", 92.40,
       "TVA à 5,5 % alors que le bon de commande est à 10 %.",
       criteres=(("C7", "orange"),), date_bc="2025-03-31", ttc_bc=92.40, line_mode="rate",
       fa_ht=87.58, fa_taux=5.5, bc_ht=84.00, bc_taux=10.0),
    _s("P15", "test", "orange", "BC_SANS_NUMERO", 34, "2025-04-16", 262.80,
       "Pas de numéro de BC, mais un seul bon Plastiform correspond au montant.",
       criteres=(("C5", "orange"),), date_bc="2025-04-08", bc_print="none"),
    _s("P16", "dev", "orange", "ECART_MONTANT", 3, "2025-03-26", 301.50,
       "Écart de 1,50 €, soit 0,5 % du TTC du bon de commande.",
       criteres=(("C6", "orange"),), date_bc="2025-03-20", ttc_bc=300.00, line_mode="ecart"),
    _s("P17", "test", "orange", "ECART_MONTANT", 36, "2025-04-11", 187.51,
       "Écart de 0,06 €, juste au-dessus de la tolérance de 0,05 €.",
       criteres=(("C6", "orange"),), date_bc="2025-04-07", ttc_bc=187.45, line_mode="ecart"),
    _s("P18", "dev", "orange", "TVA_DIFFERENTE", 1, "2025-03-21", 180.00,
       "TVA à 10 % alors que le bon de commande est à 20 %.",
       criteres=(("C7", "orange"),), date_bc="2025-03-14", ttc_bc=180.00, line_mode="rate",
       fa_ht=163.64, fa_taux=10.0, bc_ht=150.00, bc_taux=20.0),
    _s("P19", "test", "orange", "DOUBLON_SUSPECT", 16, "2025-04-13", 418.94,
       "Même fournisseur et même montant que FA-016-2025-0006, 12 jours plus tard, numéro différent.",
       criteres=(("C8", "orange"),), date_bc="2025-04-08",
       linked_facture="FA-016-2025-0006", line_mode="copy"),
    _s("P20", "dev", "orange", "DATE_INCOHERENTE", 5, "2025-04-10", 158.70,
       "La facture est antérieure au bon de commande.",
       criteres=(("C9", "orange"),), date_bc="2025-04-14"),
    _s("P21", "test", "orange", "DATE_INCOHERENTE", 21, "2025-04-02", 96.00,
       "Échéance imprimée au 12/04 au lieu du 02/05 (+30 jours).",
       criteres=(("C9", "orange"),), date_bc="2025-03-28",
       conditions=DEFAULT_CONDITIONS, echeance="2025-04-12"),
    _s("P22", "dev", "orange", "EXTRACTION_DOUTEUSE", 7, "2025-03-18", 227.80,
       "Scan dégradé (200 dpi, rotation, bruit, JPEG) : la date d'échéance est pâlie mais lisible.",
       criteres=(("C11", "orange"),), date_bc="2025-03-12", rendu="scan"),
    _s("P23", "dev", "vert", "OK", 25, "2025-04-18", 245.83,
       "Écart de 0,03 €, dans la tolérance d'arrondi.",
       date_bc="2025-04-11", ttc_bc=245.80, line_mode="ecart"),
    _s("P24", "test", "vert", "OK", 1, "2025-04-24", 305.21,
       "Même montant que FA-001-2025-0006, mais 45 jours plus tard : hors fenêtre de doublon.",
       date_bc="2025-04-18", linked_facture="FA-001-2025-0006", line_mode="copy"),
    _s("P25", "test", "vert", "OK", 38, "2025-03-17", 134.60,
       "Raison sociale en majuscules, SIREN et TVA exacts.",
       date_bc="2025-03-11", name_mode="upper"),
    _s("P26", "dev", "vert", "OK", 30, "2025-04-08", 499.99,
       "TTC de 499,99 €, dans le périmètre (plafond inclus).",
       date_bc="2025-04-02"),
    _s("P27", "test", "vert", "OK", 27, "2025-04-30", 88.20,
       "Facture et bon datés du jour (30/04/2025), bornes incluses.",
       date_bc="2025-04-30"),
    _s("P28", "dev", "rouge", "IBAN_DIFFERENT", 18, "2025-04-17", 252.00,
       "IBAN imprimé différent de la fiche fournisseur, avec un écart de 0,8 % sur le TTC.",
       criteres=(("C4", "rouge"), ("C6", "orange")),
       date_bc="2025-04-10", ttc_bc=250.00, line_mode="ecart", iban_mode="different"),
    _s("P29", "test", "rouge", "BC_DEJA_FACTURE", 7, "2025-04-22", 381.36,
       "Nom approchant et SIREN faux, et BC-007-2025-0006 déjà facturé.",
       criteres=(("C3", "orange"), ("C5", "rouge")),
       has_lot3_bc=False, bc_print="linked", linked_facture="FA-007-2025-0006",
       line_mode="copy", name_mode="bureau", siren_mode="corrupt",
       mail_from="compta@bureau-soft.fr"),
    _s("P30", "dev", "rouge", "CALCUL_FAUX", 23, "2025-03-28", 240.00,
       "Total HT imprimé faux, et échéance à +45 jours au lieu de +30.",
       criteres=(("C2", "rouge"), ("C9", "orange")),
       date_bc="2025-03-21", ttc_bc=240.00, line_mode="p30",
       conditions="Paiement à 30 jours fin de mois", echeance="2025-05-12"),
)


def assert_specs() -> None:
    ids = [p.piege_id for p in PIEGES]
    if ids != [f"P{i:02d}" for i in range(1, 31)]:
        raise RuntimeError(f"liste de pièges inattendue : {ids}")
    colors = {"rouge": 0, "orange": 0, "vert": 0}
    jeux = {"dev": {"rouge": 0, "orange": 0, "vert": 0}, "test": {"rouge": 0, "orange": 0, "vert": 0}}
    bc_count = 0
    for spec in PIEGES:
        expected = _couleur_from_criteres(spec.criteres_dict())
        if expected != spec.couleur:
            raise RuntimeError(f"{spec.piege_id} couleur {spec.couleur} vs critères {expected}")
        if set(spec.criteres_dict()) & set(spec.non_evalues):
            raise RuntimeError(f"{spec.piege_id} critère à la fois coloré et non évalué")
        colors[spec.couleur] += 1
        jeux[spec.jeu][spec.couleur] += 1
        if spec.has_lot3_bc:
            bc_count += 1
        if spec.has_lot3_bc and spec.date_bc is None:
            raise RuntimeError(f"{spec.piege_id} sans date de BC")
    if colors != {"rouge": 15, "orange": 10, "vert": 5}:
        raise RuntimeError(f"bilan couleurs {colors}")
    if jeux["dev"] != {"rouge": 8, "orange": 5, "vert": 2}:
        raise RuntimeError(f"bilan dev {jeux['dev']}")
    if jeux["test"] != {"rouge": 7, "orange": 5, "vert": 3}:
        raise RuntimeError(f"bilan test {jeux['test']}")
    if bc_count != 25:
        raise RuntimeError(f"{bc_count} BC lot 3, 25 attendus")


def _couleur_from_criteres(criteres: dict[str, str]) -> Couleur:
    if any(color == "rouge" for color in criteres.values()):
        return "rouge"
    if any(color == "orange" for color in criteres.values()):
        return "orange"
    return "vert"


@dataclass
class Line:
    designation: str
    quantite: float
    unite: str
    prix_unitaire_ht: float
    taux_tva: float
    montant_ht: float


@dataclass
class TvaLine:
    taux: float
    base_ht: float
    montant_tva: float


@dataclass
class BcBuilt:
    numero: str
    fournisseur_id: int
    date_bc: str
    nature: str
    total_ht: float
    total_tva: float
    total_ttc: float
    lines: list[Line]


@dataclass
class UnknownSupplier:
    raison_sociale: str
    forme_juridique: str
    capital: float
    adresse: str
    code_postal: str
    ville: str
    siren: str
    siret: str
    rcs: str
    tva: str
    iban: str
    bic: str
    email: str
    template_style: str


@dataclass
class BuiltPiege:
    spec: PiegeSpec
    numero_imprime: str | None
    fournisseur_id: int | None
    raison_sociale: str
    siren: str
    siret: str
    tva: str
    iban: str | None
    bic: str | None
    date_emission: str
    date_livraison: str
    date_echeance: str
    conditions: str
    total_ht: float
    total_tva: float
    total_ttc: float
    nature: str
    date_reception: str
    lines: list[Line]
    tvas: list[TvaLine]
    bc_numero_imprime: str | None
    bc_numero_lie: str | None
    bc_lot3_numero: str | None
    facture_liee: str | None
    mail_from: str
    message_id: str
    pdf_fournisseur: dict[str, object]
    bc: BcBuilt | None = None
    pdf_name: str = ""
    nom_piece_jointe: str = ""
    unknown: UnknownSupplier | None = None


@dataclass
class EvalResult:
    criteres: dict[str, str]
    non_evalues: list[str]
    couleur: Couleur
    verdicts: list[str]
    verdict_principal: str
    ttc_bc: float | None
    ecart_ttc: float | None
    ecart_pct: float | None
    bc_imprime: str | None
    bc_lot3: str | None


def payment_days(conditions: str) -> int:
    if "60 jours" in conditions:
        return 60
    if "45 jours" in conditions:
        return 45
    if "réception" in conditions:
        return 7
    return 30


def convention_echeance(emission: date, conditions: str) -> date:
    return emission + timedelta(days=payment_days(conditions))


def ht_for_exact_ttc(ttc: float, taux: float) -> float:
    approx = ttc / (1 + taux / 100)
    base_cents = int(round(approx * 100))
    for delta in range(0, 30):
        signs = (0,) if delta == 0 else (1, -1)
        for sign in signs:
            ht = _round2((base_cents + sign * delta) / 100)
            tva = _round2(ht * taux / 100)
            if _round2(ht + tva) == _round2(ttc):
                return ht
    raise RuntimeError(f"HT introuvable pour TTC {ttc} au taux {taux}")


def _side_totals(ht: float, taux: float) -> tuple[float, float, float]:
    tva = _round2(ht * taux / 100)
    return ht, tva, _round2(ht + tva)


def normalize_name(value: str) -> str:
    folded = unicodedata.normalize("NFKD", value)
    stripped = "".join(ch for ch in folded if not unicodedata.combining(ch))
    return "".join(ch for ch in stripped.lower() if ch.isalnum())


def levenshtein(left: str, right: str) -> int:
    if left == right:
        return 0
    if not left:
        return len(right)
    if not right:
        return len(left)
    previous = list(range(len(right) + 1))
    for i, ca in enumerate(left, start=1):
        current = [i]
        for j, cb in enumerate(right, start=1):
            insert = current[j - 1] + 1
            delete = previous[j] + 1
            replace = previous[j - 1] + (ca != cb)
            current.append(min(insert, delete, replace))
        previous = current
    return previous[-1]


def corrupt_siren(siren: str, used: set[str]) -> str:
    digits = list(siren)
    for index in range(len(digits)):
        original = digits[index]
        for delta in range(1, 10):
            digits[index] = str((int(original) + delta) % 10)
            candidate = "".join(digits)
            if candidate not in used and not _valid_luhn(candidate):
                return candidate
        digits[index] = original
    raise RuntimeError(f"SIREN incorruptible : {siren}")


def layout_prints_iban(template_style: str) -> bool:
    structure = LAYOUTS[template_style]["structure"]
    return structure in IBAN_STRUCTURES


def _pick(rng: random.Random, kind: Literal["biens", "services"]) -> tuple[str, str, float]:
    if kind == "biens":
        return rng.choice(PRODUITS_BIENS)
    if kind == "services":
        return rng.choice(SERVICES)
    return _never(kind)


def _make_line(item: tuple[str, str, float], ht: float, taux: float) -> Line:
    designation, unite, _base = item
    amount = _round2(ht)
    return Line(designation, 1.0, unite, amount, taux, amount)


def _lines_for_ht(
    rng: random.Random, ht: float, taux: float, kind: Literal["biens", "services"]
) -> list[Line]:
    if ht < 120:
        return [_make_line(_pick(rng, kind), ht, taux)]
    first = _pick(rng, kind)
    second = _pick(rng, kind)
    part = _round2(ht * 0.45)
    rest = _round2(ht - part)
    if part < 10 or rest < 10:
        part = _round2(ht / 2)
        rest = _round2(ht - part)
    return [_make_line(first, part, taux), _make_line(second, rest, taux)]


def _clone_lines(lines: list[Line]) -> list[Line]:
    return [
        Line(ln.designation, ln.quantite, ln.unite, ln.prix_unitaire_ht, ln.taux_tva, ln.montant_ht)
        for ln in lines
    ]


def _shift_last(lines: list[Line], target_ht: float) -> list[Line]:
    cloned = _clone_lines(lines)
    current = _round2(sum(ln.montant_ht for ln in cloned))
    delta = _round2(target_ht - current)
    last = cloned[-1]
    last.montant_ht = _round2(last.montant_ht + delta)
    last.prix_unitaire_ht = last.montant_ht
    if last.montant_ht <= 0:
        raise RuntimeError("ligne négative après ajustement")
    return cloned


def _tva_rows(lines: list[Line]) -> tuple[float, float, float, list[TvaLine]]:
    by_rate: dict[float, float] = {}
    for ln in lines:
        by_rate[ln.taux_tva] = by_rate.get(ln.taux_tva, 0.0) + ln.montant_ht
    total_ht = _round2(sum(ln.montant_ht for ln in lines))
    rows: list[TvaLine] = []
    total_tva = 0.0
    for taux in sorted(by_rate):
        base = _round2(by_rate[taux])
        montant = _round2(base * taux / 100)
        rows.append(TvaLine(taux, base, montant))
        total_tva = _round2(total_tva + montant)
    return total_ht, total_tva, _round2(total_ht + total_tva), rows


def _nature_of(lines: list[Line]) -> str:
    goods = {item[0] for item in PRODUITS_BIENS}
    services = {item[0] for item in SERVICES}
    kinds = set()
    for ln in lines:
        if ln.designation in goods:
            kinds.add("biens")
        elif ln.designation in services:
            kinds.add("services")
        else:
            kinds.add("mixte")
    if kinds == {"biens"}:
        return "biens"
    if kinds == {"services"}:
        return "services"
    return "mixte"


def _max_seq(conn: sqlite3.Connection, fid: int) -> int:
    seqs: list[int] = []
    queries = (
        "SELECT numero FROM factures WHERE fournisseur_id = ?",
        "SELECT numero_imprime FROM pieges_factures WHERE fournisseur_id = ? AND numero_imprime IS NOT NULL",
        "SELECT numero FROM bons_commande WHERE fournisseur_id = ? AND lot <= 3",
    )
    for sql in queries:
        for row in conn.execute(sql, (fid,)):
            numero = row[0]
            if not numero:
                continue
            tail = str(numero).rsplit("-", 1)[-1]
            if tail.isdigit():
                seqs.append(int(tail))
    return max(seqs, default=0)


def _message_id(
    numero_imprime: str | None,
    date_emission: str,
    mail_from: str,
    existing_lot12_numeros: set[str],
) -> str:
    """Même format que l'envoi Mailpit des lots 1-2 (variantes neutres P01 / P09)."""
    domain = mail_from.split("@", 1)[1].strip().lower()
    if not numero_imprime:
        local = f"facture-{date_emission.replace('-', '')}"
    elif numero_imprime.strip() in existing_lot12_numeros:
        local = f"{numero_imprime.strip().lower()}.2"
    else:
        local = numero_imprime.strip().lower()
    return f"<{local}@{domain}>"


def _fmt_date_fr(iso: str) -> str:
    year, month, day = iso.split("-")
    return f"{day}/{month}/{year}"


def _load_source(conn: sqlite3.Connection, numero: str) -> dict[str, object]:
    fa = conn.execute("SELECT * FROM factures WHERE numero = ?", (numero,)).fetchone()
    if fa is None:
        raise RuntimeError(f"facture source absente : {numero}")
    bc = conn.execute(
        "SELECT * FROM bons_commande WHERE id = ?", (fa["bon_commande_id"],)
    ).fetchone()
    lines = conn.execute(
        "SELECT * FROM lignes_facture WHERE facture_id = ? ORDER BY ordre",
        (fa["id"],),
    ).fetchall()
    tvas = conn.execute(
        "SELECT * FROM tva_facture WHERE facture_id = ? ORDER BY taux",
        (fa["id"],),
    ).fetchall()
    return {"fa": fa, "bc": bc, "lines": lines, "tvas": tvas}


def _lines_from_rows(rows: list[sqlite3.Row]) -> list[Line]:
    return [
        Line(
            r["designation"],
            float(r["quantite"]),
            r["unite"],
            float(r["prix_unitaire_ht"]),
            float(r["taux_tva"]),
            float(r["montant_ht"]),
        )
        for r in rows
    ]


def _tvas_from_rows(rows: list[sqlite3.Row]) -> list[TvaLine]:
    return [
        TvaLine(float(r["taux"]), float(r["base_ht"]), float(r["montant_tva"]))
        for r in rows
    ]


def _supplier_dict(row: sqlite3.Row) -> dict[str, object]:
    return {key: row[key] for key in row.keys()}


def _apply_name(mode: NameMode, raison: str) -> str:
    if mode == "exact":
        return raison
    if mode == "upper":
        return raison.upper()
    if mode == "energivert":
        return "ÉnergiVert"
    if mode == "bureau":
        return "Bureau Soft"
    if mode == "vectoria":
        return "Vectoria Conseil"
    return _never(mode)


def _fresh_siret(siren: str, rng: random.Random, used: set[str]) -> str:
    for _ in range(50):
        siret = generate_siret(siren, rng)
        if siret not in used:
            used.add(siret)
            return siret
    raise RuntimeError("SIRET impossible à tirer")


def _fresh_iban(
    rng: random.Random,
    forbidden: set[str],
    forbidden_banks: set[str],
) -> str:
    for _ in range(2000):
        iban = generate_iban_fr(rng)
        bank = iban[4:9]
        if iban in forbidden or bank in forbidden_banks:
            continue
        forbidden.add(iban)
        return iban
    raise RuntimeError("IBAN impossible à tirer")


def _different_bic(fiche_bic: str, used: set[str]) -> str:
    for bic in BICS:
        if bic != fiche_bic and bic not in used:
            used.add(bic)
            return bic
    raise RuntimeError("BIC distinct introuvable")


def verify_references(conn: sqlite3.Connection) -> None:
    expected = (
        ("FA-003-2025-0007", "BC-003-2025-0007", 133.40, "2025-03-13"),
        ("FA-013-2025-0006", "BC-013-2025-0006", 211.08, "2025-03-29"),
        ("FA-016-2025-0006", "BC-016-2025-0006", 418.94, "2025-04-01"),
        ("FA-001-2025-0006", "BC-001-2025-0006", 305.21, "2025-03-10"),
        ("FA-007-2025-0006", "BC-007-2025-0006", 381.36, "2025-03-19"),
    )
    for numero, bc_numero, ttc, emission in expected:
        row = conn.execute(
            """
            SELECT f.date_emission, f.total_ttc, b.numero AS bc, b.total_ttc AS bc_ttc
            FROM factures f
            JOIN bons_commande b ON b.id = f.bon_commande_id
            WHERE f.numero = ?
            """,
            (numero,),
        ).fetchone()
        if row is None:
            raise RuntimeError(f"référence absente : {numero}")
        if row["date_emission"] != emission or row["bc"] != bc_numero:
            raise RuntimeError(f"référence inattendue : {numero} {dict(row)}")
        if abs(float(row["total_ttc"]) - ttc) > 0.001 or abs(float(row["bc_ttc"]) - ttc) > 0.001:
            raise RuntimeError(f"TTC référence inattendu : {numero}")


def build_lot3(conn: sqlite3.Connection, rng: random.Random) -> tuple[list[BuiltPiege], UnknownSupplier | None]:
    fournisseurs = {
        int(row["id"]): row
        for row in conn.execute("SELECT * FROM fournisseurs").fetchall()
    }
    used_sirens = {row["siren"] for row in fournisseurs.values()}
    used_sirets = {row["siret"] for row in fournisseurs.values()}
    used_tvas = {row["tva_intracommunautaire"] for row in fournisseurs.values()}
    used_ibans = {row["iban"] for row in fournisseurs.values()}
    used_bics: set[str] = set()
    local_seq: dict[int, int] = {}
    built: list[BuiltPiege] = []
    unknown: UnknownSupplier | None = None
    lot12_numeros = {
        str(row["numero"]).strip()
        for row in conn.execute("SELECT numero FROM factures").fetchall()
        if row["numero"]
    }
    lot12_message_ids = {
        f"<{str(row['numero']).strip().lower()}@"
        f"{str(row['email']).split('@')[-1].strip().lower()}>"
        for row in conn.execute(
            """
            SELECT fa.numero, fo.email
            FROM factures fa
            JOIN fournisseurs fo ON fo.id = fa.fournisseur_id
            """
        )
    }

    def alloc(fid: int) -> int:
        if fid not in local_seq:
            local_seq[fid] = _max_seq(conn, fid)
        local_seq[fid] += 1
        return local_seq[fid]

    for spec in PIEGES:
        source = _load_source(conn, spec.linked_facture) if spec.linked_facture else None
        fiche = fournisseurs[spec.fournisseur_id] if spec.fournisseur_id is not None else None
        year = date.fromisoformat(spec.date_emission).year

        if spec.exact_copy:
            if source is None:
                raise RuntimeError(spec.piege_id)
            numero_imprime = str(source["fa"]["numero"])  # type: ignore[index]
            bc_lot3_numero = None
        elif spec.fournisseur_id is None:
            seq = alloc(UNKNOWN_SUPPLIER_ID)
            numero_imprime = f"FA-{UNKNOWN_SUPPLIER_ID:03d}-{year}-{seq:04d}"
            bc_lot3_numero = None
        else:
            seq = alloc(spec.fournisseur_id)
            logical = f"FA-{spec.fournisseur_id:03d}-{year}-{seq:04d}"
            numero_imprime = logical if spec.print_numero else None
            bc_lot3_numero = (
                f"BC-{spec.fournisseur_id:03d}-{year}-{seq:04d}" if spec.has_lot3_bc else None
            )

        identity = _identity(
            spec, rng, fiche, used_sirens, used_sirets, used_tvas, used_ibans, used_bics
        )
        if identity[0] is not None:
            unknown = identity[0]
        pdf_fournisseur, raison, siren, siret, tva, iban_printed, bic_printed = identity[1:]

        fa_lines, fa_tvas, fa_ht, fa_tva, fa_ttc, nature, bc_lines, bc_ht, bc_tva, bc_ttc = _build_amounts(
            spec, rng, source
        )
        if abs(fa_ttc - spec.ttc) > 0.001:
            raise RuntimeError(f"{spec.piege_id} TTC réalisé {fa_ttc} ≠ {spec.ttc}")

        if spec.exact_copy:
            fa_row = source["fa"]  # type: ignore[index]
            emission = str(fa_row["date_emission"])
            livraison = str(fa_row["date_livraison"])
            echeance = str(fa_row["date_echeance"])
            conditions = str(fa_row["conditions_paiement"])
            if emission != spec.date_emission:
                raise RuntimeError(f"{spec.piege_id} date source {emission}")
        else:
            emission = spec.date_emission
            livraison = emission
            conditions = spec.conditions or (
                str(source["fa"]["conditions_paiement"]) if source else DEFAULT_CONDITIONS  # type: ignore[index]
            )
            if spec.echeance:
                echeance = spec.echeance
            else:
                echeance = convention_echeance(date.fromisoformat(emission), conditions).isoformat()

        reception = spec.date_reception or emission
        _assert_dates(spec, emission, reception)

        bc_print = spec.bc_print
        if bc_print == "lot3":
            bc_imprime = bc_lot3_numero
        elif bc_print == "none":
            bc_imprime = None
        elif bc_print == "fake":
            bc_imprime = spec.fake_bc
        elif bc_print == "linked":
            if source is None:
                raise RuntimeError(spec.piege_id)
            bc_imprime = str(source["bc"]["numero"])  # type: ignore[index]
        else:
            _never(bc_print)

        facture_liee = spec.linked_facture
        bc_lie = str(source["bc"]["numero"]) if source else None  # type: ignore[index]

        mail_from = spec.mail_from or str(pdf_fournisseur["email"])
        bc_built = None
        if spec.has_lot3_bc:
            if bc_lot3_numero is None or spec.date_bc is None or bc_lines is None:
                raise RuntimeError(f"{spec.piege_id} BC lot 3 incomplet")
            if spec.date_bc > emission and spec.piege_id != "P20":
                raise RuntimeError(f"{spec.piege_id} BC postérieur à la facture")
            if spec.piege_id != "P20" and spec.date_bc > emission:
                raise RuntimeError(spec.piege_id)
            bc_built = BcBuilt(
                numero=bc_lot3_numero,
                fournisseur_id=int(spec.fournisseur_id),  # type: ignore[arg-type]
                date_bc=spec.date_bc,
                nature=nature,
                total_ht=bc_ht if bc_ht is not None else fa_ht,
                total_tva=bc_tva if bc_tva is not None else fa_tva,
                total_ttc=bc_ttc if bc_ttc is not None else fa_ttc,
                lines=bc_lines,
            )

        built.append(
            BuiltPiege(
                spec=spec,
                numero_imprime=numero_imprime,
                fournisseur_id=spec.fournisseur_id,
                raison_sociale=raison,
                siren=siren,
                siret=siret,
                tva=tva,
                iban=iban_printed,
                bic=bic_printed,
                date_emission=emission,
                date_livraison=livraison,
                date_echeance=echeance,
                conditions=conditions,
                total_ht=fa_ht,
                total_tva=fa_tva,
                total_ttc=fa_ttc,
                nature=nature,
                date_reception=reception,
                lines=fa_lines,
                tvas=fa_tvas,
                bc_numero_imprime=bc_imprime,
                bc_numero_lie=bc_lie if facture_liee else None,
                bc_lot3_numero=bc_lot3_numero,
                facture_liee=facture_liee,
                mail_from=mail_from,
                message_id=_message_id(
                    numero_imprime, emission, mail_from, lot12_numeros
                ),
                pdf_fournisseur=pdf_fournisseur,
                bc=bc_built,
                unknown=unknown if spec.piege_id == "P03" else None,
            )
        )

    _assert_amount_reuse(conn, built)
    _assert_names(built, lot12_message_ids)
    return built, unknown


def _assert_dates(spec: PiegeSpec, emission: str, reception: str) -> None:
    if date.fromisoformat(reception) > DATE_JOUR:
        raise RuntimeError(f"{spec.piege_id} réception {reception}")
    em = date.fromisoformat(emission)
    if spec.piege_id == "P10":
        if em <= DATE_JOUR:
            raise RuntimeError("P10 devrait être dans le futur")
        return
    if em < date(2025, 3, 10) or em > DATE_JOUR:
        raise RuntimeError(f"{spec.piege_id} hors fenêtre {emission}")


def _identity(
    spec: PiegeSpec,
    rng: random.Random,
    fiche: sqlite3.Row | None,
    used_sirens: set[str],
    used_sirets: set[str],
    used_tvas: set[str],
    used_ibans: set[str],
    used_bics: set[str],
) -> tuple[UnknownSupplier | None, dict[str, object], str, str, str, str, str | None, str | None]:
    if spec.name_mode == "vectoria":
        siren = generate_siren_valid(rng)
        while siren in used_sirens:
            siren = generate_siren_valid(rng)
        used_sirens.add(siren)
        siret = _fresh_siret(siren, rng, used_sirets)
        tva = generate_tva_intracom(siren)
        if tva in used_tvas:
            raise RuntimeError("TVA Vectoria déjà utilisée")
        used_tvas.add(tva)
        iban = _fresh_iban(rng, used_ibans, set())
        bic = rng.choice(BICS)
        unknown = UnknownSupplier(
            raison_sociale="Vectoria Conseil",
            forme_juridique="SAS",
            capital=10_000.0,
            adresse="14 rue Garibaldi",
            code_postal="69006",
            ville="Lyon",
            siren=siren,
            siret=siret,
            rcs="RCS Lyon",
            tva=tva,
            iban=iban,
            bic=bic,
            email="compta@vectoria-conseil.fr",
            template_style="L05_twin_columns",
        )
        pdf = {
            "raison_sociale": unknown.raison_sociale,
            "forme_juridique": unknown.forme_juridique,
            "capital": unknown.capital,
            "adresse": unknown.adresse,
            "code_postal": unknown.code_postal,
            "ville": unknown.ville,
            "siren": unknown.siren,
            "siret": unknown.siret,
            "rcs": unknown.rcs,
            "tva_intracommunautaire": unknown.tva,
            "iban": unknown.iban,
            "bic": unknown.bic,
            "email": unknown.email,
            "has_logo": 0,
            "logo_path": None,
            "template_style": unknown.template_style,
        }
        return unknown, pdf, unknown.raison_sociale, siren, siret, tva, iban, bic

    if fiche is None:
        raise RuntimeError(f"{spec.piege_id} sans fiche")
    pdf = _supplier_dict(fiche)
    raison = _apply_name(spec.name_mode, str(fiche["raison_sociale"]))
    siren_mode = spec.siren_mode
    if siren_mode == "exact":
        siren = str(fiche["siren"])
        siret = str(fiche["siret"])
        tva = str(fiche["tva_intracommunautaire"])
    elif siren_mode == "corrupt":
        siren = corrupt_siren(str(fiche["siren"]), used_sirens)
        used_sirens.add(siren)
        siret = _fresh_siret(siren, rng, used_sirets)
        tva = generate_tva_intracom(siren)
        if tva in used_tvas:
            raise RuntimeError(f"TVA collision {spec.piege_id}")
        used_tvas.add(tva)
    elif siren_mode == "generated":
        raise RuntimeError(spec.piege_id)
    else:
        _never(siren_mode)

    iban_mode = spec.iban_mode
    prints = layout_prints_iban(str(fiche["template_style"]))
    if iban_mode == "different" and not prints:
        raise RuntimeError(f"{spec.piege_id} : le layout n'imprime pas l'IBAN")
    if iban_mode == "fiche":
        iban_value = str(fiche["iban"])
        bic_value = str(fiche["bic"])
        iban_printed = iban_value if prints else None
        bic_printed = bic_value if prints else None
    elif iban_mode == "different":
        iban_value = _fresh_iban(rng, used_ibans, {str(fiche["iban"])[4:9]})
        bic_value = _different_bic(str(fiche["bic"]), used_bics)
        iban_printed = iban_value
        bic_printed = bic_value
    elif iban_mode == "generated":
        raise RuntimeError(spec.piege_id)
    else:
        _never(iban_mode)

    pdf["raison_sociale"] = raison
    pdf["siren"] = siren
    pdf["siret"] = siret
    pdf["tva_intracommunautaire"] = tva
    pdf["iban"] = iban_value
    pdf["bic"] = bic_value
    return None, pdf, raison, siren, siret, tva, iban_printed, bic_printed


def _build_amounts(
    spec: PiegeSpec,
    rng: random.Random,
    source: dict[str, object] | None,
) -> tuple[
    list[Line],
    list[TvaLine],
    float,
    float,
    float,
    str,
    list[Line] | None,
    float | None,
    float | None,
    float | None,
]:
    mode = spec.line_mode
    if mode == "copy":
        if source is None:
            raise RuntimeError(spec.piege_id)
        lines = _lines_from_rows(source["lines"])  # type: ignore[arg-type]
        tvas = _tvas_from_rows(source["tvas"])  # type: ignore[arg-type]
        fa = source["fa"]
        ht = float(fa["total_ht"])  # type: ignore[index]
        tva = float(fa["total_tva"])  # type: ignore[index]
        ttc = float(fa["total_ttc"])  # type: ignore[index]
        nature = str(fa["nature_operation"])  # type: ignore[index]
        bc_lines = _clone_lines(lines) if spec.has_lot3_bc else None
        return lines, tvas, ht, tva, ttc, nature, bc_lines, ht, tva, ttc

    if mode == "standard":
        kind: Literal["biens", "services"] = rng.choice(("biens", "services"))
        ht = ht_for_exact_ttc(spec.ttc, spec.taux)
        lines = _lines_for_ht(rng, ht, spec.taux, kind)
        total_ht, total_tva, total_ttc, rows = _tva_rows(lines)
        bc_lines = _clone_lines(lines) if spec.has_lot3_bc else None
        return (
            lines, rows, total_ht, total_tva, total_ttc, kind,
            bc_lines, total_ht, total_tva, total_ttc,
        )

    if mode == "ecart":
        if spec.ttc_bc is None:
            raise RuntimeError(spec.piege_id)
        kind = rng.choice(("biens", "services"))
        ht_bc = ht_for_exact_ttc(spec.ttc_bc, spec.taux)
        ht_fa = ht_for_exact_ttc(spec.ttc, spec.taux)
        bc_lines = _lines_for_ht(rng, ht_bc, spec.taux, kind)
        fa_lines = _shift_last(bc_lines, ht_fa)
        b_ht, b_tva, b_ttc, _b_rows = _tva_rows(bc_lines)
        f_ht, f_tva, f_ttc, f_rows = _tva_rows(fa_lines)
        if abs(b_ttc - spec.ttc_bc) > 0.001:
            raise RuntimeError(f"{spec.piege_id} BC TTC {b_ttc}")
        return fa_lines, f_rows, f_ht, f_tva, f_ttc, kind, bc_lines, b_ht, b_tva, b_ttc

    if mode == "rate":
        if spec.fa_ht is None or spec.fa_taux is None:
            raise RuntimeError(spec.piege_id)
        kind = rng.choice(("biens", "services"))
        fa_lines = [_make_line(_pick(rng, kind), spec.fa_ht, spec.fa_taux)]
        f_ht, f_tva, f_ttc = _side_totals(spec.fa_ht, spec.fa_taux)
        f_rows = [TvaLine(spec.fa_taux, f_ht, f_tva)]
        if not spec.has_lot3_bc:
            return fa_lines, f_rows, f_ht, f_tva, f_ttc, kind, None, None, None, None
        if spec.bc_ht is None or spec.bc_taux is None:
            raise RuntimeError(spec.piege_id)
        bc_lines = [_make_line(_pick(rng, kind), spec.bc_ht, spec.bc_taux)]
        # Même désignation que la facture quand il n'y a qu'une ligne de chaque côté.
        bc_lines[0].designation = fa_lines[0].designation
        bc_lines[0].unite = fa_lines[0].unite
        b_ht, b_tva, b_ttc = _side_totals(spec.bc_ht, spec.bc_taux)
        return fa_lines, f_rows, f_ht, f_tva, f_ttc, kind, bc_lines, b_ht, b_tva, b_ttc

    if mode == "p02":
        first = _pick(rng, "biens")
        second = _pick(rng, "biens")
        fa_lines = [_make_line(first, 150.00, 20.0), _make_line(second, 110.00, 20.0)]
        bc_lines = [_make_line(first, 150.00, 20.0), _make_line(second, 100.00, 20.0)]
        fa_rows = [TvaLine(20.0, 250.00, 50.00)]
        return (
            fa_lines, fa_rows, 250.00, 50.00, 300.00, "biens",
            bc_lines, 250.00, 50.00, 300.00,
        )

    if mode == "p30":
        kind = rng.choice(("biens", "services"))
        bc_lines = _lines_for_ht(rng, 200.00, 20.0, kind)
        fa_lines = _clone_lines(bc_lines)
        fa_rows = [TvaLine(20.0, 200.00, 40.00)]
        return (
            fa_lines, fa_rows, 205.00, 40.00, 240.00, kind,
            bc_lines, 200.00, 40.00, 240.00,
        )

    return _never(mode)


def _assert_amount_reuse(conn: sqlite3.Connection, built: list[BuiltPiege]) -> None:
    historical = [
        (int(r["fournisseur_id"]), r["numero"], r["date_emission"], float(r["total_ttc"]))
        for r in conn.execute(
            "SELECT fournisseur_id, numero, date_emission, total_ttc FROM factures"
        )
    ]
    for item in built:
        if item.fournisseur_id is None:
            continue
        for fid, numero, emission, ttc in historical:
            if fid != item.fournisseur_id:
                continue
            if abs(ttc - item.total_ttc) > 0.05:
                continue
            gap = abs(
                (date.fromisoformat(item.date_emission) - date.fromisoformat(emission)).days
            )
            if gap >= 60:
                continue
            allowed = ALLOWED_SAME_AMOUNT.get(item.spec.piege_id)
            if allowed == numero:
                continue
            raise RuntimeError(
                f"{item.spec.piege_id} réutilise le montant de {numero} à {gap} jours"
            )
        for other in built:
            if other is item or other.fournisseur_id != item.fournisseur_id:
                continue
            if abs(other.total_ttc - item.total_ttc) > 0.05:
                continue
            gap = abs(
                (
                    date.fromisoformat(item.date_emission)
                    - date.fromisoformat(other.date_emission)
                ).days
            )
            if gap < 60:
                raise RuntimeError(
                    f"{item.spec.piege_id} et {other.spec.piege_id} même montant à {gap} jours"
                )


def _assert_names(
    built: list[BuiltPiege], lot12_message_ids: set[str] | None = None
) -> None:
    ids = [b.message_id for b in built]
    if len(set(ids)) != len(ids):
        raise RuntimeError("Message-ID en doublon")
    if lot12_message_ids:
        overlap = set(ids) & lot12_message_ids
        if overlap:
            raise RuntimeError(f"Message-ID déjà utilisé lots 1-2 : {sorted(overlap)[:3]}")
    for item in built:
        blob = f"{item.pdf_name} {item.nom_piece_jointe} {item.message_id}".lower()
        for token in ("piege", "piège", "lot3", "doublon"):
            if token in blob:
                raise RuntimeError(f"indice de piège dans {item.spec.piege_id} : {blob}")


def resolve_filenames(built: list[BuiltPiege], conn: sqlite3.Connection) -> None:
    """Nomme les PDF. Une collision se juge sur la base, pas sur le disque.

    Un PDF resté d'une génération précédente n'est pas une collision : il sera réécrit.
    """
    lots12 = {f"{row[0]}.pdf" for row in conn.execute("SELECT numero FROM factures")}
    for item in built:
        if item.spec.piege_id == "P01":
            item.pdf_name = "facture_technipro_20250403.pdf"
            item.nom_piece_jointe = item.pdf_name
            continue
        if not item.numero_imprime:
            raise RuntimeError(f"{item.spec.piege_id} sans numéro imprimable")
        piece = f"{item.numero_imprime}.pdf"
        if piece in lots12:
            if item.spec.piege_id != "P09":
                raise RuntimeError(f"collision PDF inattendue pour {item.spec.piege_id}")
            item.pdf_name = f"{item.numero_imprime}_1.pdf"
            item.nom_piece_jointe = piece
        else:
            item.pdf_name = piece
            item.nom_piece_jointe = piece
    _assert_names(built)


def persist_lot3(
    conn: sqlite3.Connection,
    built: list[BuiltPiege],
    unknown: UnknownSupplier | None,
    client_id: int,
    manager_ids: list[int],
    accounting_index: dict,
    factures_dir: Path,
) -> None:
    if unknown is not None:
        conn.execute(
            """
            INSERT INTO fournisseurs_pieges (
                id, raison_sociale, forme_juridique, capital, adresse, code_postal, ville,
                siren, siret, rcs, tva_intracommunautaire, iban, bic, email,
                has_logo, logo_path, template_style
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL, ?)
            """,
            (
                UNKNOWN_SUPPLIER_ID,
                unknown.raison_sociale,
                unknown.forme_juridique,
                unknown.capital,
                unknown.adresse,
                unknown.code_postal,
                unknown.ville,
                unknown.siren,
                unknown.siret,
                unknown.rcs,
                unknown.tva,
                unknown.iban,
                unknown.bic,
                unknown.email,
                unknown.template_style,
            ),
        )

    for index, item in enumerate(built):
        bc_id_note = None
        if item.bc is not None:
            manager_id = manager_ids[index % len(manager_ids)]
            cur = conn.execute(
                """
                INSERT INTO bons_commande (
                    numero, fournisseur_id, client_id, manager_id,
                    date_bc, nature_operation, total_ht, total_tva, total_ttc,
                    pdf_path, lot
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 3)
                """,
                (
                    item.bc.numero,
                    item.bc.fournisseur_id,
                    client_id,
                    manager_id,
                    item.bc.date_bc,
                    item.bc.nature,
                    item.bc.total_ht,
                    item.bc.total_tva,
                    item.bc.total_ttc,
                ),
            )
            bc_row_id = int(cur.lastrowid)
            bc_id_note = bc_row_id
            for ordre, line in enumerate(item.bc.lines, start=1):
                cat_id, compte_id, _code = resolve_category(line.designation, accounting_index)
                conn.execute(
                    """
                    INSERT INTO lignes_bon_commande (
                        bon_commande_id, designation, quantite, unite,
                        prix_unitaire_ht, taux_tva, montant_ht, ordre,
                        categorie_depense_id, compte_comptable_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        bc_row_id,
                        line.designation,
                        line.quantite,
                        line.unite,
                        line.prix_unitaire_ht,
                        line.taux_tva,
                        line.montant_ht,
                        ordre,
                        cat_id,
                        compte_id,
                    ),
                )

        # Chemin relatif à facture_pdf/ (portable si le dossier est copié ailleurs).
        pdf_path = f"output/factures/{item.pdf_name}"
        conn.execute(
            """
            INSERT INTO pieges_factures (
                piege_id, lot, jeu, numero_imprime, fournisseur_id, fournisseur_piege_id,
                bc_numero_imprime, bc_numero_lie, bc_lot3_numero,
                raison_sociale, siren, siret, tva_intracommunautaire, iban, bic,
                date_emission, date_livraison, date_echeance, conditions_paiement,
                total_ht, total_tva, total_ttc, nature_operation,
                date_reception, rendu, champ_illisible, pdf_path, nom_piece_jointe,
                mail_from, message_id
            ) VALUES (
                ?, 3, ?, ?, ?, ?,
                ?, ?, ?,
                ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?
            )
            """,
            (
                item.spec.piege_id,
                item.spec.jeu,
                item.numero_imprime,
                item.fournisseur_id,
                UNKNOWN_SUPPLIER_ID if item.unknown is not None else None,
                item.bc_numero_imprime,
                item.bc_numero_lie,
                item.bc_lot3_numero,
                item.raison_sociale,
                item.siren,
                item.siret,
                item.tva,
                item.iban,
                item.bic,
                item.date_emission,
                item.date_livraison,
                item.date_echeance,
                item.conditions,
                item.total_ht,
                item.total_tva,
                item.total_ttc,
                item.nature,
                item.date_reception,
                item.spec.rendu,
                item.spec.champ_illisible,
                pdf_path,
                item.nom_piece_jointe,
                item.mail_from,
                item.message_id,
            ),
        )
        for ordre, line in enumerate(item.lines, start=1):
            conn.execute(
                """
                INSERT INTO pieges_lignes_facture (
                    piege_id, designation, quantite, unite,
                    prix_unitaire_ht, taux_tva, montant_ht, ordre
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item.spec.piege_id,
                    line.designation,
                    line.quantite,
                    line.unite,
                    line.prix_unitaire_ht,
                    line.taux_tva,
                    line.montant_ht,
                    ordre,
                ),
            )
        for tva in item.tvas:
            conn.execute(
                """
                INSERT INTO pieges_tva_facture (piege_id, taux, base_ht, montant_tva)
                VALUES (?, ?, ?, ?)
                """,
                (item.spec.piege_id, tva.taux, tva.base_ht, tva.montant_tva),
            )
        if bc_id_note is None and item.bc is not None:
            raise RuntimeError(item.spec.piege_id)
    conn.commit()


def pdf_payload(item: BuiltPiege, client: dict[str, object]) -> dict[str, object]:
    facture = {
        "numero": item.numero_imprime,
        "date_emission": item.date_emission,
        "date_livraison": item.date_livraison,
        "date_echeance": item.date_echeance,
        "nature_operation": item.nature,
        "total_ht": item.total_ht,
        "total_tva": item.total_tva,
        "total_ttc": item.total_ttc,
        "conditions_paiement": item.conditions,
        "indemnite_recouvrement": 40.0,
        "mention_escompte": ESCOMPTE,
        "penalites_retard": PENALITES,
    }
    lignes = [
        {
            "designation": ln.designation,
            "quantite": ln.quantite,
            "unite": ln.unite,
            "prix_unitaire_ht": ln.prix_unitaire_ht,
            "taux_tva": ln.taux_tva,
            "montant_ht": ln.montant_ht,
        }
        for ln in item.lines
    ]
    tvas = [
        {"taux": tva.taux, "base_ht": tva.base_ht, "montant_tva": tva.montant_tva}
        for tva in item.tvas
    ]
    return {
        "facture": facture,
        "fournisseur": item.pdf_fournisseur,
        "client": client,
        "bon_commande": {"numero": item.bc_numero_imprime},
        "lignes": lignes,
        "tvas": tvas,
    }


def _find_boxes(page: pdfium.PdfPage, needle: str) -> list[tuple[float, float, float, float]]:
    textpage = page.get_textpage()
    searcher = textpage.search(needle)
    boxes: list[tuple[float, float, float, float]] = []
    while True:
        found = searcher.get_next()
        if found is None:
            break
        index, count = found
        left = bottom = right = top = None
        for offset in range(count):
            char_left, char_bottom, char_right, char_top = textpage.get_charbox(index + offset)
            left = char_left if left is None else min(left, char_left)
            bottom = char_bottom if bottom is None else min(bottom, char_bottom)
            right = char_right if right is None else max(right, char_right)
            top = char_top if top is None else max(top, char_top)
        if left is None or bottom is None or right is None or top is None:
            continue
        boxes.append((left, bottom, right, top))
    return boxes


def _union(boxes: list[tuple[float, float, float, float]]) -> tuple[float, float, float, float]:
    return (
        min(box[0] for box in boxes),
        min(box[1] for box in boxes),
        max(box[2] for box in boxes),
        max(box[3] for box in boxes),
    )


def _to_pixels(
    box: tuple[float, float, float, float],
    page_height: float,
    scale: float,
    pad: float,
) -> tuple[int, int, int, int]:
    left, bottom, right, top = box
    x0 = int((left - pad) * scale)
    y0 = int((page_height - top - pad) * scale)
    x1 = int((right + pad) * scale) + 1
    y1 = int((page_height - bottom + pad) * scale) + 1
    return x0, y0, x1, y1


def _render_page(page: pdfium.PdfPage, dpi: int) -> Image.Image:
    bitmap = page.render(scale=dpi / 72)
    try:
        return bitmap.to_pil().convert("RGB")
    finally:
        close = getattr(bitmap, "close", None)
        if close is not None:
            close()


def _stain_ttc(path: Path, amount_text: str) -> None:
    doc = pdfium.PdfDocument(str(path))
    try:
        rendered: list[Image.Image] = []
        stained = False
        for page in doc:
            image = _render_page(page, 200)
            if not stained:
                labels = _find_boxes(page, "Total TTC")
                amounts = _find_boxes(page, amount_text)
                boxes: list[tuple[float, float, float, float]] = []
                if labels:
                    left, bottom, right, top = labels[-1]
                    boxes.append((left - 4, bottom - 3, right + 140, top + 3))
                boxes.extend(amounts)
                if boxes:
                    page_w, page_h = page.get_size()
                    del page_w
                    rect = _to_pixels(_union(boxes), page_h, 200 / 72, 1.0)
                    draw = ImageDraw.Draw(image)
                    draw.rectangle(rect, fill=(25, 25, 25))
                    stained = True
            rendered.append(image)
    finally:
        doc.close()
    if not stained:
        raise RuntimeError(f"zone Total TTC introuvable dans {path.name}")
    _wrap_images(rendered, path, jpeg_quality=None)


def _fade_echeance(path: Path, echeance_fr: str, seed: int) -> None:
    doc = pdfium.PdfDocument(str(path))
    try:
        rendered: list[Image.Image] = []
        faded = False
        for page in doc:
            image = _render_page(page, 200)
            if not faded:
                boxes = _find_boxes(page, echeance_fr)
                if boxes:
                    _page_w, page_h = page.get_size()
                    rect = _to_pixels(boxes[-1], page_h, 200 / 72, 2.0)
                    x0, y0, x1, y1 = rect
                    x0 = max(0, x0)
                    y0 = max(0, y0)
                    x1 = min(image.width, x1)
                    y1 = min(image.height, y1)
                    crop = image.crop((x0, y0, x1, y1))
                    pale = ImageEnhance.Contrast(crop).enhance(0.30)
                    image.paste(pale, (x0, y0))
                    faded = True
            rendered.append(image)
    finally:
        doc.close()
    if not faded:
        raise RuntimeError(f"date d'échéance introuvable dans {path.name}")
    noisy = [_noise(image, random.Random(seed)) for image in rendered]
    rotated = [
        img.rotate(1.5, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=(255, 255, 255))
        for img in noisy
    ]
    _wrap_images(rotated, path, jpeg_quality=60)


def _noise(image: Image.Image, rng: random.Random, amplitude: int = 5) -> Image.Image:
    rgb = image.convert("RGB")
    pixels = rgb.load()
    width, height = rgb.size
    for y in range(height):
        for x in range(width):
            delta = rng.randint(-amplitude, amplitude)
            red, green, blue = pixels[x, y]
            pixels[x, y] = (
                max(0, min(255, red + delta)),
                max(0, min(255, green + delta)),
                max(0, min(255, blue + delta)),
            )
    return rgb


def _wrap_images(images: list[Image.Image], path: Path, jpeg_quality: int | None) -> None:
    tmp = path.with_suffix(".tmp.pdf")
    writer = canvas.Canvas(str(tmp), pagesize=A4)
    writer.setTitle("Facture")
    writer.setAuthor("")
    writer.setSubject("")
    for index, image in enumerate(images):
        if index:
            writer.showPage()
        buffer = io.BytesIO()
        if jpeg_quality is None:
            image.save(buffer, format="PNG")
        else:
            image.convert("RGB").save(buffer, format="JPEG", quality=jpeg_quality)
        buffer.seek(0)
        reader = ImageReader(buffer)
        img_w, img_h = image.size
        scale = min(A4[0] / img_w, A4[1] / img_h)
        draw_w = img_w * scale
        draw_h = img_h * scale
        writer.drawImage(
            reader,
            (A4[0] - draw_w) / 2,
            (A4[1] - draw_h) / 2,
            width=draw_w,
            height=draw_h,
        )
    writer.save()
    tmp.replace(path)


def apply_scans(built: list[BuiltPiege], factures_dir: Path) -> None:
    for item in built:
        if item.spec.rendu != "scan":
            continue
        path = factures_dir / item.pdf_name
        if item.spec.champ_illisible == "total_ttc":
            amount = f"{item.total_ttc:,.2f}".replace(",", " ").replace(".", ",")
            _stain_ttc(path, amount)
        elif item.spec.piege_id == "P22":
            _fade_echeance(path, _fmt_date_fr(item.date_echeance), SEED_LOT3 + 22)
        else:
            raise RuntimeError(item.spec.piege_id)


def _within_10(fa_ttc: float, bc_ttc: float) -> bool:
    fa_r = _round2(fa_ttc)
    bc_r = _round2(bc_ttc)
    if fa_r <= 0 or bc_r <= 0:
        return False
    gap = abs(fa_r - bc_r)
    return gap / bc_r <= 0.10 + 1e-9 or gap / fa_r <= 0.10 + 1e-9


def _c6_color(fa_ttc: float, bc_ttc: float) -> str:
    gap = _round2(abs(_round2(fa_ttc) - _round2(bc_ttc)))
    if gap <= 0.05:
        return "vert"
    if bc_ttc <= 0:
        return "rouge"
    if gap / bc_ttc <= 0.01 + 1e-12:
        return "orange"
    return "rouge"


def _verdict_code(criterion: str, color: str, c5_reason: str | None) -> str:
    if criterion == "C1" and color == "rouge":
        return "NON_RECEVABLE"
    if criterion == "C2" and color == "rouge":
        return "CALCUL_FAUX"
    if criterion == "C3" and color == "rouge":
        return "FOURNISSEUR_INCONNU"
    if criterion == "C3" and color == "orange":
        return "FOURNISSEUR_APPROCHANT"
    if criterion == "C4" and color == "rouge":
        return "IBAN_DIFFERENT"
    if criterion == "C5" and color == "rouge":
        if c5_reason == "deja_facture":
            return "BC_DEJA_FACTURE"
        return "SANS_BC"
    if criterion == "C5" and color == "orange":
        return "BC_SANS_NUMERO"
    if criterion == "C6":
        return "ECART_MONTANT"
    if criterion == "C7" and color == "rouge":
        return "TVA_ILLEGALE"
    if criterion == "C7" and color == "orange":
        return "TVA_DIFFERENTE"
    if criterion == "C8" and color == "rouge":
        return "DOUBLON"
    if criterion == "C8" and color == "orange":
        return "DOUBLON_SUSPECT"
    if criterion == "C9":
        return "DATE_INCOHERENTE"
    if criterion == "C10" and color == "rouge":
        return "HORS_PERIMETRE"
    if criterion == "C11":
        return "EXTRACTION_DOUTEUSE"
    raise RuntimeError(f"verdict inconnu {criterion} {color}")


def _principal(criteres: dict[str, str], c5_reason: str | None) -> str:
    if criteres.get("C8") == "rouge":
        return "DOUBLON"
    for criterion in CRITERION_ORDER:
        color = criteres.get(criterion)
        if color == "rouge":
            return _verdict_code(criterion, color, c5_reason)
    for criterion in CRITERION_ORDER:
        color = criteres.get(criterion)
        if color == "orange":
            return _verdict_code(criterion, color, c5_reason)
    return "OK"


def evaluate_lot3(conn: sqlite3.Connection) -> dict[str, EvalResult]:
    fournisseurs = [dict(row) for row in conn.execute("SELECT * FROM fournisseurs")]
    bcs = {
        row["numero"]: dict(row)
        for row in conn.execute("SELECT * FROM bons_commande WHERE lot <= 3")
    }
    invoiced = {
        row["numero"]
        for row in conn.execute(
            """
            SELECT b.numero
            FROM factures f
            JOIN bons_commande b ON b.id = f.bon_commande_id
            WHERE b.lot <= 3
            """
        )
    }
    bc_rates = {}
    for row in conn.execute(
        """
        SELECT b.numero AS numero, lb.taux_tva AS taux
        FROM lignes_bon_commande lb
        JOIN bons_commande b ON b.id = lb.bon_commande_id
        WHERE b.lot <= 3
        """
    ):
        bc_rates.setdefault(row["numero"], set()).add(round(float(row["taux"]), 2))
    factures = [
        dict(row)
        for row in conn.execute(
            "SELECT numero, fournisseur_id, date_emission, total_ttc FROM factures"
        )
    ]
    pieges = [dict(row) for row in conn.execute("SELECT * FROM pieges_factures ORDER BY piege_id")]
    lines_by_id: dict[str, list[sqlite3.Row]] = {}
    for row in conn.execute(
        "SELECT * FROM pieges_lignes_facture ORDER BY piege_id, ordre"
    ):
        lines_by_id.setdefault(row["piege_id"], []).append(row)

    results: dict[str, EvalResult] = {}
    problems: list[str] = []
    specs = {spec.piege_id: spec for spec in PIEGES}

    for piege in pieges:
        pid = piege["piege_id"]
        spec = specs[pid]
        lines = lines_by_id.get(pid, [])
        fa_ttc = float(piege["total_ttc"])
        fa_ht = float(piege["total_ht"])
        fa_tva = float(piege["total_tva"])
        numero = piege["numero_imprime"]
        fid = piege["fournisseur_id"]

        c1 = "rouge" if (
            numero is None
            or not piege["date_emission"]
            or not (piege["siren"] or piege["tva_intracommunautaire"])
            or piege["total_ht"] is None
            or piege["total_tva"] is None
            or piege["total_ttc"] is None
        ) else "vert"

        sum_lines = _round2(sum(float(ln["montant_ht"]) for ln in lines))
        c2 = "rouge" if (
            abs(sum_lines - _round2(fa_ht)) > 0.01
            or abs(_round2(fa_ht + fa_tva) - _round2(fa_ttc)) > 0.01
        ) else "vert"

        c3 = _eval_c3(
            piege["siren"],
            piege["tva_intracommunautaire"],
            piege["raison_sociale"],
            fournisseurs,
        )

        matched, c5_reason = _resolve_bc(piege, bcs, invoiced, fa_ttc)
        if c5_reason == "ok":
            c5 = "vert"
        elif c5_reason == "sans_numero":
            c5 = "orange"
        else:
            c5 = "rouge"

        if piege["iban"] is None:
            c4 = "vert"
        elif fid is None:
            c4 = "rouge"
        else:
            fiche = next(f for f in fournisseurs if int(f["id"]) == int(fid))
            c4 = "vert" if _norm_iban(piege["iban"]) == _norm_iban(fiche["iban"]) else "rouge"

        if matched is None:
            c6 = "rouge"
            c7 = "rouge"
            bc_ttc = None
        else:
            bc_ttc = float(matched["total_ttc"])
            c6 = _c6_color(fa_ttc, bc_ttc)
            fa_rates = {round(float(ln["taux_tva"]), 2) for ln in lines}
            ref_rates = bc_rates.get(matched["numero"], set())
            if any(rate not in LEGAL_RATES for rate in fa_rates):
                c7 = "rouge"
            elif fa_rates != ref_rates:
                c7 = "orange"
            else:
                c7 = "vert"

        c8 = _eval_c8(piege, factures, pieges)
        c9 = _eval_c9(piege, matched)
        if fa_ttc < 50 or fa_ttc > 500:
            c10 = "rouge"
        else:
            c10 = "vert"
        if piege["champ_illisible"] == "total_ttc":
            c11 = "rouge"
        elif piege["rendu"] == "scan":
            c11 = "orange"
        elif piege["rendu"] == "texte":
            c11 = "vert"
        else:
            raise RuntimeError(piege["rendu"])

        colors = {
            "C1": c1,
            "C2": c2,
            "C3": c3,
            "C4": c4,
            "C5": c5,
            "C6": c6,
            "C7": c7,
            "C8": c8,
            "C9": c9,
            "C10": c10,
            "C11": c11,
        }
        masked: set[str] = set()
        if numero is None:
            masked.add("C8")
        if c3 == "rouge":
            masked.update({"C4", "C5", "C6", "C7", "C8"})
        if c5_reason == "introuvable":
            masked.update({"C6", "C7"})
        if piege["champ_illisible"] == "total_ttc":
            masked.update({"C2", "C6", "C10"})

        criteres = {
            key: colors[key]
            for key in CRITERION_ORDER
            if key not in masked and colors[key] != "vert"
        }
        non_evalues = [key for key in CRITERION_ORDER if key in masked]
        couleur = _couleur_from_criteres(criteres)
        verdicts = [
            _verdict_code(key, criteres[key], c5_reason)
            for key in CRITERION_ORDER
            if key in criteres
        ]
        principal = _principal(criteres, c5_reason)
        ecart = None if bc_ttc is None else _round2(fa_ttc - bc_ttc)
        ecart_pct = None
        if ecart is not None and bc_ttc:
            ecart_pct = round(abs(ecart) / bc_ttc * 100, 4)
        visible_bc_ttc = None if bc_ttc is None else bc_ttc

        if criteres != spec.criteres_dict():
            problems.append(f"{pid} critères {criteres} ≠ {spec.criteres_dict()} brut={colors} masque={sorted(masked)}")
        if non_evalues != list(spec.non_evalues):
            problems.append(f"{pid} non évalués {non_evalues} ≠ {list(spec.non_evalues)}")
        if couleur != spec.couleur or principal != spec.verdict:
            problems.append(f"{pid} {couleur}/{principal} ≠ {spec.couleur}/{spec.verdict}")

        if pid == "P05":
            close = [
                bc["numero"]
                for bc in bcs.values()
                if int(bc["fournisseur_id"]) == int(fid) and _within_10(fa_ttc, float(bc["total_ttc"]))
            ]
            if close:
                problems.append(f"P05 encore à ±10 % de {close}")
        if pid == "P15":
            close = [
                bc["numero"]
                for bc in bcs.values()
                if int(bc["fournisseur_id"]) == int(fid) and _within_10(fa_ttc, float(bc["total_ttc"]))
            ]
            if close != [piege["bc_lot3_numero"]]:
                problems.append(f"P15 candidats ±10 % : {close}")

        results[pid] = EvalResult(
            criteres=criteres,
            non_evalues=non_evalues,
            couleur=couleur,
            verdicts=verdicts,
            verdict_principal=principal,
            ttc_bc=None if visible_bc_ttc is None else _round2(visible_bc_ttc),
            ecart_ttc=ecart,
            ecart_pct=ecart_pct,
            bc_imprime=piege["bc_numero_imprime"],
            bc_lot3=piege["bc_lot3_numero"],
        )

    if problems:
        raise RuntimeError("Isolement en échec :\n" + "\n".join(problems))
    if len(results) != 30:
        raise RuntimeError(f"{len(results)} évaluations")
    return results


def _norm_iban(value: str) -> str:
    return value.replace(" ", "").upper()


def _eval_c3(
    siren: str | None,
    tva: str | None,
    name: str,
    fournisseurs: list[dict[str, object]],
) -> str:
    tva_key = (tva or "").replace(" ", "").upper()
    for fiche in fournisseurs:
        if siren and siren == fiche["siren"]:
            return "vert"
        fiche_tva = str(fiche["tva_intracommunautaire"]).replace(" ", "").upper()
        if tva_key and tva_key == fiche_tva:
            return "vert"
    target = normalize_name(name)
    matches = []
    for fiche in fournisseurs:
        other = normalize_name(str(fiche["raison_sociale"]))
        if target == other or levenshtein(target, other) <= 2:
            matches.append(fiche["id"])
    if len(matches) == 1:
        return "orange"
    return "rouge"


def _resolve_bc(
    piege: dict[str, object],
    bcs: dict[str, dict[str, object]],
    invoiced: set[str],
    fa_ttc: float,
) -> tuple[dict[str, object] | None, str]:
    printed = piege["bc_numero_imprime"]
    fid = piege["fournisseur_id"]
    if printed:
        bc = bcs.get(str(printed))
        if bc is None or fid is None or int(bc["fournisseur_id"]) != int(fid):
            return None, "introuvable"
        if str(printed) in invoiced:
            return bc, "deja_facture"
        return bc, "ok"
    if fid is None:
        return None, "introuvable"
    candidates = [
        bc
        for bc in bcs.values()
        if int(bc["fournisseur_id"]) == int(fid) and _within_10(fa_ttc, float(bc["total_ttc"]))
    ]
    if len(candidates) == 1:
        bc = candidates[0]
        if str(bc["numero"]) in invoiced:
            return bc, "deja_facture"
        return bc, "sans_numero"
    return None, "introuvable"


def _eval_c8(
    piege: dict[str, object],
    factures: list[dict[str, object]],
    pieges: list[dict[str, object]],
) -> str:
    numero = piege["numero_imprime"]
    fid = piege["fournisseur_id"]
    if not numero or fid is None:
        return "vert"
    emission = date.fromisoformat(str(piege["date_emission"]))
    ttc = float(piege["total_ttc"])
    orange = False
    others: list[tuple[str | None, str, float]] = [
        (str(row["numero"]), str(row["date_emission"]), float(row["total_ttc"]))
        for row in factures
        if int(row["fournisseur_id"]) == int(fid)
    ]
    for other in pieges:
        if other["piege_id"] == piege["piege_id"] or other["fournisseur_id"] != fid:
            continue
        if not other["numero_imprime"]:
            continue
        others.append(
            (str(other["numero_imprime"]), str(other["date_emission"]), float(other["total_ttc"]))
        )
    for other_num, other_date, other_ttc in others:
        if other_num == numero:
            return "rouge"
        gap = abs((emission - date.fromisoformat(other_date)).days)
        if abs(_round2(other_ttc) - _round2(ttc)) <= 0.01 and gap < 30:
            orange = True
    if orange:
        return "orange"
    return "vert"


def _eval_c9(piege: dict[str, object], matched: dict[str, object] | None) -> str:
    emission = date.fromisoformat(str(piege["date_emission"]))
    if emission > DATE_JOUR:
        return "rouge"
    if matched is not None:
        bc_date = date.fromisoformat(str(matched["date_bc"]))
        if bc_date > emission:
            return "orange"
    expected = convention_echeance(emission, str(piege["conditions_paiement"]))
    actual = date.fromisoformat(str(piege["date_echeance"]))
    if actual != expected:
        return "orange"
    return "vert"


def build_verite(built: list[BuiltPiege], evals: dict[str, EvalResult]) -> dict[str, object]:
    factures = []
    for item in sorted(built, key=lambda row: row.spec.piege_id):
        ev = evals[item.spec.piege_id]
        factures.append(
            {
                "piege_id": item.spec.piege_id,
                "jeu": item.spec.jeu,
                "numero_imprime": item.numero_imprime,
                "fournisseur_id": item.fournisseur_id,
                "fournisseur_imprime": item.raison_sociale,
                "couleur_attendue": ev.couleur,
                "criteres": ev.criteres,
                "criteres_non_evalues": ev.non_evalues,
                "criteres_toleres": list(item.spec.toleres),
                "verdict_principal": ev.verdict_principal,
                "verdicts": ev.verdicts,
                "bc_imprime": ev.bc_imprime,
                "bc_lot3": ev.bc_lot3,
                "facture_liee": item.facture_liee,
                "bc_lie": item.bc_numero_lie,
                "date_emission": item.date_emission,
                "date_reception": item.date_reception,
                "ttc_imprime": _round2(item.total_ttc),
                "ttc_bc": ev.ttc_bc,
                "ecart_ttc": ev.ecart_ttc,
                "ecart_pct": ev.ecart_pct,
                "rendu": item.spec.rendu,
                "pdf": item.pdf_name,
                "nom_piece_jointe": item.nom_piece_jointe,
                "mail_from": item.mail_from,
                "message_id": item.message_id,
                "explication": item.spec.explication,
            }
        )
    return {
        "matrice_version": "0.3",
        "graine": SEED_LOT3,
        "date_du_jour": DATE_JOUR.isoformat(),
        "verdicts_provisoires": True,
        "liste_verdicts": LISTE_VERDICTS,
        "factures": factures,
    }


def lot3_checksum(conn: sqlite3.Connection) -> str:
    rows = conn.execute(
        """
        SELECT piege_id, IFNULL(numero_imprime, ''), raison_sociale, siren,
               IFNULL(iban, ''), date_emission, date_echeance, date_reception,
               ROUND(total_ht, 2), ROUND(total_tva, 2), ROUND(total_ttc, 2),
               IFNULL(bc_numero_imprime, ''), IFNULL(bc_lot3_numero, ''),
               mail_from, message_id, rendu, IFNULL(champ_illisible, '')
        FROM pieges_factures
        ORDER BY piege_id
        """
    ).fetchall()
    lines = conn.execute(
        """
        SELECT piege_id, ordre, designation, ROUND(quantite, 2),
               ROUND(prix_unitaire_ht, 2), ROUND(taux_tva, 2), ROUND(montant_ht, 2)
        FROM pieges_lignes_facture
        ORDER BY piege_id, ordre
        """
    ).fetchall()
    bcs = conn.execute(
        """
        SELECT numero, date_bc, ROUND(total_ht, 2), ROUND(total_tva, 2),
               ROUND(total_ttc, 2), fournisseur_id
        FROM bons_commande
        WHERE lot = 3
        ORDER BY numero
        """
    ).fetchall()
    payload = "\n".join(
        "|".join(str(value) for value in row)
        for row in list(rows) + list(lines) + list(bcs)
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()

