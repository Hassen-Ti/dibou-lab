"""Génération d'identifiants français fictifs (SIREN, SIRET, TVA, IBAN)."""

from __future__ import annotations

import random


def _valid_luhn(number: str) -> bool:
    digits = [int(d) for d in number]
    total = 0
    reverse = digits[::-1]
    for i, d in enumerate(reverse):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def generate_siren_valid(rng: random.Random) -> str:
    while True:
        body = "".join(str(rng.randint(0, 9)) for _ in range(8))
        for check in range(10):
            candidate = body + str(check)
            if _valid_luhn(candidate):
                return candidate


def generate_siret(siren: str, rng: random.Random) -> str:
    while True:
        nic = f"{rng.randint(0, 99999):05d}"
        candidate = siren + nic
        if _valid_luhn(candidate):
            return candidate


def generate_tva_intracom(siren: str) -> str:
    key = (12 + 3 * (int(siren) % 97)) % 97
    return f"FR{key:02d}{siren}"


def rib_key_fr(bank: str, branch: str, account: str) -> str:
    """Clé RIB d'un compte français à numéro chiffré."""
    return f"{97 - (89 * int(bank) + 15 * int(branch) + 3 * int(account)) % 97:02d}"


def is_valid_iban_fr(iban: str) -> bool:
    """IBAN français valide : longueur, clé RIB et clé de contrôle modulo 97."""
    if len(iban) != 27 or not iban.startswith("FR") or not iban[2:].isdigit():
        return False
    bank, branch, account, key = iban[4:9], iban[9:14], iban[14:25], iban[25:]
    # F = 15, R = 27 : le pays et la clé passent à la fin (ISO 13616).
    return key == rib_key_fr(bank, branch, account) and int(iban[4:] + "1527" + iban[2:4]) % 97 == 1


def is_valid_iban(iban: str) -> bool:
    """IBAN valide de tous pays : clé modulo 97, et clé RIB en plus pour la France."""
    if iban.startswith("FR"):
        return is_valid_iban_fr(iban)
    if not (15 <= len(iban) <= 34 and iban[:2].isalpha() and iban.isalnum() and iban.isupper()):
        return False
    return int("".join(str(int(c, 36)) for c in iban[4:] + iban[:4])) % 97 == 1


def generate_iban_fr(rng: random.Random) -> str:
    bank = f"{rng.randint(10000, 99999)}"
    branch = f"{rng.randint(10000, 99999)}"
    account = "".join(str(rng.randint(0, 9)) for _ in range(11))
    # Tirage sans effet, gardé pour ne pas décaler la suite aléatoire : seuls les IBAN changent.
    rng.randint(0, 97)
    bban = bank + branch + account + rib_key_fr(bank, branch, account)
    check = 98 - int(bban + "152700") % 97
    return f"FR{check:02d}{bban}"


BICS = [
    "BNPAFRPP",
    "SOGEFRPP",
    "CRLYFRPP",
    "AGRIFRPP",
    "CCFRFRPP",
    "BREDFRPP",
    "CMCIFRPP",
    "PSSTFRPP",
    "NATXFRPP",
    "BOUSFRPP",
]
