"""Pièces que Dibou n'a pas comptabilisées et décision humaine, sans dépendre de Slack.

La décision passe par un compte Odoo à part : Dibou ne peut pas valider son propre travail.
"""

from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass
from typing import Any, Literal

from dibou.contrat import Verdict, cle_message_id
from dibou.drapeaux import ArretUrgenceError, arret_urgence
from dibou.gateway.journal import JournalJSONL
from dibou.gateway.liste_blanche import METHODES_LECTURE, RefusGatewayError
from dibou.gateway.odoo import OdooGatewayClient, load_env
from dibou.gateway.outils import _marqueur_piece
from dibou.runs import DossierRun

Decision = Literal["valider", "refuser"]
_VERROU = threading.Lock()  # deux clics simultanés, même depuis deux `Decideur`
_CHAMPS = ["id", "state", "ref", "partner_id", "move_type", "amount_total"]


class DecisionImpossibleError(Exception):
    """La décision n'a pas été appliquée ; le message est destiné à l'utilisateur."""


@dataclass(frozen=True)
class PieceAValider:
    facture_id: int
    type_piece: str
    fournisseur: str
    ref: str
    montant: float
    verdict: Verdict
    refus: str = ""  # dernier refus des quatre yeux


class OdooValideur(OdooGatewayClient):
    """Compte Odoo de l'équipe : lit les pièces, comptabilise ou annule. Rien d'autre."""

    ECRITURES = frozenset({"action_post", "button_cancel", "message_post"})

    def __init__(self, *, login: str | None = None, api_key: str | None = None) -> None:
        load_env()
        login = login or os.getenv("VALIDEUR_ODOO_USER") or ""
        api_key = api_key or os.getenv("VALIDEUR_ODOO_API_KEY") or ""
        if not login or not api_key:
            raise RuntimeError(
                "VALIDEUR_ODOO_USER ou VALIDEUR_ODOO_API_KEY manquante. "
                "Lancez `python odoo/scripts/seed_valideur.py`."
            )
        if login.strip().lower() == (os.getenv("DIBOU_ODOO_USER") or "dibou_agent").strip().lower():
            raise RefusGatewayError("Le compte de Dibou ne peut pas valider son propre travail.")
        super().__init__(login=login, api_key=api_key)

    def call(
        self,
        model: str,
        method: str,
        *,
        ids: list[int] | None = None,
        context: dict[str, Any] | None = None,
        message_id: str | None = None,
        **kwargs: Any,
    ) -> Any:
        if model != "account.move" or method not in METHODES_LECTURE | self.ECRITURES:
            raise RefusGatewayError("Hors du rôle de validation", modele=model, methode=method)
        if method in self.ECRITURES and arret_urgence():
            raise ArretUrgenceError("Arrêt d'urgence (DIBOU_KILL_SWITCH) : aucune écriture dans Odoo")
        payload: dict[str, Any] = dict(kwargs)
        if ids is not None:
            payload["ids"] = list(ids)
        if context is not None:
            payload["context"] = dict(context)
        return self._raw_post(model, method, payload)


def lister_a_valider(run: DossierRun, odoo: OdooGatewayClient) -> list[PieceAValider]:
    """Brouillons du run encore ouverts dans Odoo, avec le dernier verdict de Dibou."""
    verdicts: dict[tuple[str, int | None], Verdict] = {}
    refus: dict[int, str] = {}
    for evt in run.journal.lire_evenements():
        if evt.type == "verdict":
            v = Verdict.model_validate(evt.contenu)
            verdicts[cle_message_id(v.message_id), v.piece_index] = v
        elif evt.type == "refus_quatre_yeux":
            refus[int(evt.contenu["facture_id"])] = f"{evt.contenu['controle']} : {evt.contenu['detail']}"
    par_facture = {int(v.facture_odoo_id): v for v in verdicts.values() if v.facture_odoo_id}
    if not par_facture:
        return []
    lues = odoo.search_read(
        "account.move",
        domain=[["id", "in", sorted(par_facture)], ["state", "=", "draft"]],
        fields=[*_CHAMPS, "narration"],
        order="id",
    )
    return [
        PieceAValider(
            facture_id=int(m["id"]),
            type_piece="Avoir" if m["move_type"] == "in_refund" else "Facture",
            fournisseur=m["partner_id"][1] if m.get("partner_id") else "Fournisseur inconnu",
            ref=str(m.get("ref") or "sans numéro"),
            montant=float(m.get("amount_total") or 0.0),
            verdict=par_facture[m["id"]],
            refus=refus.get(int(m["id"]), ""),
        )
        for m in lues
        if _est_la_piece(m, par_facture[m["id"]])
    ]


def _est_la_piece(move: dict[str, Any], v: Verdict) -> bool:
    """Après une restauration de la base, le même id peut désigner une autre pièce."""
    marqueur = re.escape(_marqueur_piece(v.message_id, v.piece_index or 0))
    return re.search(marqueur + r"(?!\d)", str(move.get("narration") or ""), re.IGNORECASE) is not None


class Decideur:
    """Applique une décision humaine et la note dans `decisions.jsonl` et dans Odoo."""

    def __init__(self, odoo: OdooValideur, journal: JournalJSONL) -> None:
        self.odoo = odoo
        self.journal = journal

    def decider(self, piece_id: int, decision: Decision, *, montant_vu: float, auteur: str) -> str:
        """Renvoie le nouvel état. `montant_vu` : ce qui était affiché au moment du clic."""
        with _VERROU:
            lues = self.odoo.read("account.move", [piece_id], fields=_CHAMPS)
            if not lues or lues[0]["state"] != "draft":
                raise DecisionImpossibleError("Cette pièce n'est plus en brouillon dans Odoo : rien n'a été fait.")
            if abs(float(lues[0]["amount_total"]) - montant_vu) > 0.005:
                raise DecisionImpossibleError(
                    "Le montant a changé dans Odoo depuis l'envoi de ce message : rien n'a été fait."
                )
            contenu = {"facture_id": piece_id, "decision": decision, "auteur": auteur, "montant": montant_vu}
            # Avant l'écriture : une décision appliquée laisse toujours une trace.
            self.journal.enregistrer(noeud="validation", type_evt="decision_demandee", contenu=contenu)
            if decision == "valider":
                self.odoo.action_post(piece_id)
            else:
                self.odoo.button_cancel(piece_id)
            etat = str(self.odoo.read("account.move", [piece_id], fields=["state"])[0]["state"])
            attendu = "posted" if decision == "valider" else "cancel"
            if etat != attendu:
                raise DecisionImpossibleError(f"Odoo a laissé la pièce à l'état « {etat} ».")
            self.journal.enregistrer(noeud="validation", type_evt="decision_appliquee", contenu=contenu)
        try:
            self.odoo.message_post(
                piece_id, f"[DÉCISION HUMAINE] {'Validée' if decision == 'valider' else 'Refusée'} par {auteur} (Slack)"
            )
        except (RuntimeError, OSError) as exc:
            self.journal.enregistrer(
                noeud="validation", type_evt="erreur_note_odoo", contenu={"facture_id": piece_id, "erreur": str(exc)}
            )
        return etat
