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


def generate_iban_fr(rng: random.Random) -> str:
    bank = f"{rng.randint(10000, 99999)}"
    branch = f"{rng.randint(10000, 99999)}"
    account = "".join(str(rng.randint(0, 9)) for _ in range(11))
    rib_key = f"{rng.randint(0, 97):02d}"
    bban = bank + branch + account + rib_key
    check = 97 - (int(bban + "152700") % 97)
    if check == 0:
        check = 97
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
