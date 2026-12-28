"""Lecture déterministe du texte d'une facture PDF (sans LLM).

Partagée par les quatre yeux et la référence sans LLM. Règle commune : une valeur
illisible est rendue `None` (ou liste vide), jamais devinée. L'appelant décide.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

_ESP = "[ \u00a0\u202f]"
# « 120,00 », « 1120,00 » ou « 1 120,00 » ; jamais un morceau d'un nombre plus long.
_MONTANT = rf"(?<![\d.,])(\d{{1,3}}(?:{_ESP}\d{{3}})+[.,]\d{{2}}|\d+[.,]\d{{2}})(?![\d]|[.,]\d)"
_TAUX = r"(\d+(?:[.,]\d+)?)\s*%"

_TOTAL_HT_RE = re.compile(rf"\b(?:Total\s+HT|Sous[\-\s]?total\s+HT|Net\s+HT|Subtotal)\s*:?\s*{_MONTANT}", re.IGNORECASE)
_TOTAL_TTC_RE = re.compile(
    rf"\b(?:Total\s+TTC|Montant\s+TTC|Net\s+[àa]\s+payer|Total\s+due|Amount\s+due)\s*:?\s*{_MONTANT}", re.IGNORECASE
)
_LIGNE_TVA_RE = re.compile(
    rf"\b(?:TVA|VAT)\s*{_TAUX}\s*\(base\s*{_MONTANT}\s*€?\s*\)\s*:?\s*{_MONTANT}", re.IGNORECASE
)
_TOTAL_TVA_RE = re.compile(rf"\b(?:Total\s+TVA|Total\s+VAT)\s*:?\s*{_MONTANT}", re.IGNORECASE)
_LIGNE_DETAIL_RE = re.compile(
    rf"(?:^|\s)(\d+(?:[.,]\d+)?)\s+\S+(?:\s\S+)?\s+{_MONTANT}\s*€\s+{_TAUX}\s+{_MONTANT}\s*€\s*$",
    re.MULTILINE,
)
_DATE = r"(\d{2}/\d{2}/\d{4}|\d{4}-\d{2}-\d{2})"
_DATE_RE = re.compile(rf"(?<!\d){_DATE}(?!\d)")
_EMISSION_RE = re.compile(
    rf"(?:[ÉE]mission|Date\s+d['’][ée]mission|Date\s+de\s+facture|Issue\s+date|Invoice\s+date)\s*:?\s*{_DATE}", re.IGNORECASE
)
_ECHEANCE_RE = re.compile(rf"(?:[ÉE]ch[ée]ance|Due\s+date)\s*:?\s*{_DATE}", re.IGNORECASE)
_DELAI_RE = re.compile(r"(?:Paiement|Payment)\s+(?:[àa]|within|sous)\s+(\d{1,3})\s+(?:jours|days)", re.IGNORECASE)
_RECEPTION_RE = re.compile(r"Paiement\s+[àa]\s+r[ée]ception|Payment\s+(?:up)?on\s+receipt", re.IGNORECASE)
_DELAI_RECEPTION_MAX = 7  # matrice, « Valeurs retenues » : « à réception » = 7 jours au plus

_IBAN_LIBELLE_RE = re.compile(r"\bIBAN\b\s*(?:n°)?\s*[:\-]?\s*([A-Z]{2}[\s\-]?\d{2}(?:[\s\-]?[A-Z0-9]){8,32})", re.IGNORECASE)
# TVA des pays où elle peut passer pour un IBAN ; jamais suivie d'un chiffre, sinon c'est un IBAN coupé.
_TVA_RE = re.compile(
    r"\b(?:FR ?[A-Z0-9]{2} ?\d{3} ?\d{3} ?\d{3}|BE ?[01]\d{3}[ .]?\d{3}[ .]?\d{3}|(?:PL|SK)\d{10}"
    r"|(?:IT|HR|LV)\d{11}|NL\d{9}B\d{2}|(?:SE|LT)\d{12})\b(?!\s*\d)",
    re.IGNORECASE,
)
_IBAN_APPARENT_RE = re.compile(r"\b[A-Z]{2}\d{2}(?:[\s\-]?[A-Z0-9]{4}){2,7}[\s\-]?[A-Z0-9]{1,4}\b", re.IGNORECASE)
_IBAN_CANDIDAT_RE = re.compile(r"(?<![A-Z0-9])[A-Z]{2}\d{2}(?:[ \u00a0\-]?[A-Z0-9]){11,30}(?![A-Z0-9])")

# Longueurs officielles (registre IBAN de SWIFT), Europe et pays voisins.
LONGUEURS_IBAN: dict[str, int] = {
    "AD": 24, "AL": 28, "AT": 20, "BA": 20, "BE": 16, "BG": 22, "CH": 21, "CY": 28, "CZ": 24,
    "DE": 22, "DK": 18, "EE": 20, "ES": 24, "FI": 18, "FO": 18, "FR": 27, "GB": 22, "GE": 22,
    "GI": 23, "GL": 18, "GR": 27, "HR": 21, "HU": 28, "IE": 22, "IL": 23, "IS": 26, "IT": 27,
    "LI": 21, "LT": 20, "LU": 20, "LV": 21, "MC": 27, "MD": 24, "ME": 22, "MK": 19, "MT": 31,
    "NL": 18, "NO": 15, "PL": 28, "PT": 25, "RO": 24, "RS": 22, "SE": 24, "SI": 19, "SK": 24,
    "SM": 27, "TN": 24, "TR": 26, "UA": 29,
}


@dataclass(frozen=True)
class LigneDetail:
    quantite: float
    prix_unitaire: float
    taux: float
    montant: float


def en_nombre(brut: str) -> float:
    return float(re.sub(r"[\s\u00a0\u202f]", "", brut).replace(",", "."))


def _montants(regex: re.Pattern[str], texte: str) -> list[float]:
    return [round(en_nombre(m.group(1)), 2) for m in regex.finditer(texte or "")]


def lire_total_ht(texte: str) -> list[float]:
    return _montants(_TOTAL_HT_RE, texte)


def lire_total_ttc(texte: str) -> list[float]:
    return _montants(_TOTAL_TTC_RE, texte)


def lire_total_tva(texte: str) -> float | None:
    """TVA totale : somme des lignes « TVA x % (base y) z » (une par taux), sinon « Total TVA »."""
    par_taux = [round(en_nombre(m.group(3)), 2) for m in _LIGNE_TVA_RE.finditer(texte or "")]
    if par_taux:
        return round(sum(par_taux), 2)
    totaux = _montants(_TOTAL_TVA_RE, texte)
    return totaux[0] if totaux else None


def lire_lignes_detail(texte: str) -> list[LigneDetail]:
    return [
        LigneDetail(*(en_nombre(g) for g in m.groups()))
        for m in _LIGNE_DETAIL_RE.finditer(texte or "")
    ]


def _en_date(brut: str) -> date | None:
    try:
        if "/" in brut:
            j, m, a = brut.split("/")
            return date(int(a), int(m), int(j))
        return date.fromisoformat(brut)
    except ValueError:
        return None


def lire_date_emission(texte: str) -> date | None:
    """Date libellée « Émission », sinon première date imprimée (titres compacts)."""
    m = _EMISSION_RE.search(texte or "") or _DATE_RE.search(texte or "")
    return _en_date(m.group(1)) if m else None


def lire_echeance(texte: str) -> date | None:
    m = _ECHEANCE_RE.search(texte or "")
    return _en_date(m.group(1)) if m else None


def echeance_coherente(texte: str, emission: date) -> bool | None:
    """C9 : échéance = émission + délai imprimé. `None` si l'un des deux est illisible."""
    echeance = lire_echeance(texte)
    if echeance is None:
        return None
    ecart = (echeance - emission).days
    delai = _DELAI_RE.search(texte)
    if delai:
        return ecart == int(delai.group(1))
    if _RECEPTION_RE.search(texte):
        return 0 <= ecart <= _DELAI_RECEPTION_MAX
    return None


def normaliser_iban(iban: str) -> str:
    return re.sub(r"[\s\-]+", "", iban or "").upper()


def iban_valide(iban: str) -> bool:
    """Longueur du pays et clé de contrôle modulo 97 (ISO 13616)."""
    s = normaliser_iban(iban)
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]+", s) or LONGUEURS_IBAN.get(s[:2], len(s)) != len(s):
        return False
    return int("".join(str(int(c, 36)) for c in s[4:] + s[:4])) % 97 == 1


def lire_ibans(texte: str) -> list[str]:
    """IBAN de tous pays, normalisés.

    Après le libellé « IBAN », toute valeur compte, même à clé fausse : elle doit être
    comparée à la fiche. Sans libellé, on ne retient que les IBAN à clé valide, pour ne pas
    confondre avec un numéro de TVA ou un SIRET.
    """
    trouves: list[str] = []

    def _ajouter(iban: str) -> None:
        if iban not in trouves:
            trouves.append(iban)

    for m in _IBAN_LIBELLE_RE.finditer(texte or ""):
        s = normaliser_iban(m.group(1))
        # Un IBAN espacé peut avaler le mot suivant : on coupe à la longueur du pays.
        _ajouter(s[: LONGUEURS_IBAN.get(s[:2], len(s))])
    for m in _IBAN_CANDIDAT_RE.finditer((texte or "").upper()):
        s = normaliser_iban(m.group(0))
        s = s[: LONGUEURS_IBAN.get(s[:2], len(s))]
        if iban_valide(s):
            _ajouter(s)
    return trouves


def contient_iban(texte: str) -> bool:
    """Vrai au moindre doute (forme d'IBAN, même invalide) : pour interdire, pas pour comparer.

    Un numéro de TVA a la même forme : il est retiré avant la recherche.
    """
    return bool(lire_ibans(texte) or _IBAN_APPARENT_RE.search(_TVA_RE.sub(";", texte or "")))
