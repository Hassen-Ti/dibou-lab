"""Base Odoo jetable des tests d'intégration : la base de travail n'est jamais modifiée.

`reference.dump` est restauré dans une base à part, servie par le même Odoo, puis supprimée
avec ses fichiers. Une seule session à la fois ; les bases d'une session tuée sont balayées au départ.
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from dibou.drapeaux import lire_fichier_env
from dibou.gateway.odoo import DEFAULT_ENV_PATH

DUMP_REFERENCE = Path(__file__).resolve().parents[2] / "odoo" / "snapshots" / "reference.dump"
CONTENEUR_BASE = "odoo20-db"
CONTENEUR_ODOO = "odoo20-web"
UTILISATEUR_BASE = "odoo"
_HOTES_LOCAUX = {"127.0.0.1", "localhost", "::1"}
_NOM_JETABLE_RE = re.compile(r"smart_token_tests_(\d+)")
_AGE_ABANDON_S = 600  # une série dure moins de deux minutes


def _docker(*args: str, entree: bytes | None = None, codes: tuple[int, ...] = (0,)) -> str:
    proc = subprocess.run(["docker", *args], input=entree, capture_output=True, check=False)
    if proc.returncode not in codes:
        erreur = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"docker {' '.join(args[:4])}… a échoué ({proc.returncode}) : {erreur}")
    return proc.stdout.decode("utf-8", errors="replace").strip()


def sql(base: str, requete: str) -> str:
    return _docker("exec", CONTENEUR_BASE, "psql", "-U", UTILISATEUR_BASE, "-d", base, "-Atc", requete)


def verifier_environnement() -> None:
    """Échoue avec la marche à suivre : lancer ces tests est un choix, les sauter tromperait."""
    fichier = lire_fichier_env(DEFAULT_ENV_PATH)
    for variable in ("ODOO_URL", "MAILPIT_API_URL"):
        url = os.environ.get(variable) or fichier.get(variable) or "http://127.0.0.1"
        hote = urlsplit(url).hostname
        if hote not in _HOTES_LOCAUX:
            pytest.fail(f"{variable} vise {hote} : les tests d'intégration n'écrivent que sur un hôte local.")
    if not DUMP_REFERENCE.exists():
        pytest.fail(
            f"{DUMP_REFERENCE.name} absent : sur une base sans facture, lancer "
            "`python odoo/scripts/snapshot_odoo.py save --nom reference`."
        )
    for conteneur in (CONTENEUR_BASE, CONTENEUR_ODOO):
        try:
            demarre = _docker("inspect", "-f", "{{.State.Running}}", conteneur) == "true"
        except (RuntimeError, FileNotFoundError):
            demarre = False
        if not demarre:
            pytest.fail(f"Conteneur {conteneur} arrêté : `cd odoo` puis `docker compose up -d`.")


def supprimer_base(nom: str) -> None:
    """Seul endroit des tests qui détruit une base : refuse tout autre nom qu'une base jetable."""
    if not _NOM_JETABLE_RE.fullmatch(nom):
        raise ValueError(f"Suppression refusée : {nom!r} n'est pas une base jetable.")
    _montrer_a_odoo(nom, True)  # PostgreSQL refuse de supprimer une base « modèle »
    _docker("exec", CONTENEUR_ODOO, "odoo", "db", "drop", nom)


def _montrer_a_odoo(nom: str, visible: bool) -> None:
    """Odoo ignore les bases « modèle » : ses tâches planifiées n'y tournent pas."""
    sql("postgres", f"ALTER DATABASE {nom} IS_TEMPLATE {'false' if visible else 'true'}")


def balayer_bases_abandonnees() -> None:
    for nom in sql("postgres", "SELECT datname FROM pg_database").splitlines():
        if not (jetable := _NOM_JETABLE_RE.fullmatch(nom)):
            continue
        age = time.time() - int(jetable.group(1))
        if age < _AGE_ABANDON_S:
            pytest.fail(
                f"{nom} date de {age:.0f} s : une autre session de tests tourne, ou vient d'être tuée. "
                f"Attendre sa fin, ou {_AGE_ABANDON_S // 60} minutes."
            )
        supprimer_base(nom)


@contextmanager
def base_jetable() -> Iterator[str]:
    verifier_environnement()
    balayer_bases_abandonnees()
    # Nom neuf à chaque fois : Odoo garde en mémoire le registre des bases déjà servies.
    nom = f"smart_token_tests_{int(time.time())}"
    _docker("exec", CONTENEUR_BASE, "createdb", "-U", UTILISATEUR_BASE, nom)
    try:
        _montrer_a_odoo(nom, False)
        _docker(
            "exec", "-i", CONTENEUR_BASE, "pg_restore", "-U", UTILISATEUR_BASE, "-d", nom, "--no-owner",
            entree=DUMP_REFERENCE.read_bytes(),
            codes=(0, 1),  # 1 = avertissements, comme dans snapshot_odoo.py
        )
        factures, commandes = sql(
            nom, "SELECT (SELECT count(*) FROM account_move), (SELECT count(*) FROM purchase_order)"
        ).split("|")
        if factures != "0" or commandes == "0":
            pytest.fail(f"{DUMP_REFERENCE.name} : {factures} factures (0 attendue) et {commandes} BC. À refaire.")
        sql(nom, "UPDATE ir_cron SET active = false")
        _montrer_a_odoo(nom, True)
        yield nom
    finally:
        supprimer_base(nom)
