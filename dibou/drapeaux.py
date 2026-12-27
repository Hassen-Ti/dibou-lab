"""Feature flags de sécurité de Dibou (`feature_flags.md`), lus et jamais écrits.

- `DIBOU_MODE` : `green` (défaut, Dibou propose) ou `blue` (Dibou comptabilise seul).
- `DIBOU_KILL_SWITCH` : arrêt d'urgence, relu avant chaque écriture dans Odoo.

Une valeur absente ou invalide donne toujours le comportement sûr.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

ROOT_DIR = Path(__file__).resolve().parents[1]
CHEMIN_ENV = ROOT_DIR / "odoo" / ".env"


class ArretRunError(Exception):
    """Arrêt volontaire du run. Hors `RuntimeError` : aucun `except` de panne ne doit l'avaler."""


class ArretUrgenceError(ArretRunError):
    """`DIBOU_KILL_SWITCH` est levé : le run s'arrête, sans écrire dans Odoo."""


def lire_fichier_env(chemin: Path) -> dict[str, str]:
    """Couples clé/valeur d'un fichier `.env`, sans toucher à `os.environ`."""
    valeurs: dict[str, str] = {}
    if not chemin.exists():
        return valeurs
    for brute in chemin.read_text(encoding="utf-8").splitlines():
        ligne = brute.strip()
        if not ligne or ligne.startswith("#") or "=" not in ligne:
            continue
        cle, valeur = ligne.split("=", 1)
        if cle.strip():
            valeurs[cle.strip()] = valeur.strip().strip('"').strip("'")
    return valeurs


def arret_urgence() -> bool:
    """Vrai si l'environnement OU `odoo/.env` lève l'arrêt d'urgence.

    Le fichier est relu à chaque appel : le modifier suffit à arrêter un run en cours.
    Toute valeur autre que vide ou `0` arrête (une faute de frappe ne laisse pas passer).
    """
    valeurs = (
        os.environ.get("DIBOU_KILL_SWITCH", ""),
        lire_fichier_env(CHEMIN_ENV).get("DIBOU_KILL_SWITCH", ""),
    )
    return any(v.strip() not in {"", "0"} for v in valeurs)


def mode_dibou() -> Literal["green", "blue"]:
    """`blue` seulement si c'est écrit exactement, et sans arrêt d'urgence."""
    blue = os.environ.get("DIBOU_MODE", "").strip().lower() == "blue"
    return "blue" if blue and not arret_urgence() else "green"
