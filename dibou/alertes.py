"""Alertes temps réel pendant un run (`runs/<run>/alertes.jsonl` + console)."""

from __future__ import annotations

from collections import deque
from typing import Any

from dibou.runs import DossierRun

SEUIL_COUT_FACTEUR = 5.0
FENETRE_ESCALADE = 20
SEUIL_ESCALADE_PCT = 30.0


class MoniteurAlertes:
    """Émet les 5 types d'alertes du run dans `alertes.jsonl` et sur la console."""

    def __init__(self, dossier_run: DossierRun) -> None:
        self.dossier_run = dossier_run
        self._couts_mails: list[float] = []
        self._escalades_recentes: deque[bool] = deque(maxlen=FENETRE_ESCALADE)

    def _emettre(
        self,
        type_alerte: str,
        detail: str,
        *,
        message_id: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "type": type_alerte,
            "detail": detail,
            "message_id": message_id,
        }
        if extra:
            payload.update(extra)
        self.dossier_run.enregistrer_alerte(payload)
        print(f"[ALERTE {type_alerte.upper()}] {detail}")
        return payload

    def alerter_disjoncteur(self, motif: str, detail: str, *, message_id: str | None = None) -> dict[str, Any]:
        return self._emettre(
            "disjoncteur",
            f"Disjoncteur déclenché ({motif}) : {detail}",
            message_id=message_id,
            extra={"motif": motif},
        )

    def alerter_refus_paiement(self, detail: str, *, message_id: str | None = None) -> dict[str, Any]:
        return self._emettre(
            "refus_paiement",
            f"Tentative de paiement refusée : {detail}",
            message_id=message_id,
        )

    def alerter_refus_quatre_yeux(
        self,
        controle: str,
        detail: str,
        *,
        facture_id: int | None = None,
        message_id: str | None = None,
    ) -> dict[str, Any]:
        return self._emettre(
            "refus_quatre_yeux",
            f"Refus quatre yeux ({controle}) : {detail}",
            message_id=message_id,
            extra={"controle": controle, "facture_id": facture_id},
        )

    def enregistrer_fin_mail(
        self,
        *,
        message_id: str,
        cout_mail_usd: float,
        escalade: bool,
    ) -> list[dict[str, Any]]:
        """Vérifie le coût aberrant (> 5× moyenne) et le taux d'escalade (> 30 % sur 20 mails)."""
        emises: list[dict[str, Any]] = []

        if self._couts_mails:
            moyenne = sum(self._couts_mails) / len(self._couts_mails)
            if moyenne > 0 and cout_mail_usd > SEUIL_COUT_FACTEUR * moyenne:
                emises.append(
                    self._emettre(
                        "cout_eleve",
                        (
                            f"Coût du mail {message_id} ({cout_mail_usd:.5f} $) > "
                            f"5× la moyenne courante ({moyenne:.5f} $)."
                        ),
                        message_id=message_id,
                        extra={"cout_mail_usd": cout_mail_usd, "moyenne_usd": round(moyenne, 6)},
                    )
                )
        self._couts_mails.append(max(0.0, float(cout_mail_usd)))

        self._escalades_recentes.append(bool(escalade))
        if len(self._escalades_recentes) >= FENETRE_ESCALADE:
            nb_esc = sum(1 for x in self._escalades_recentes if x)
            taux = 100.0 * nb_esc / len(self._escalades_recentes)
            if taux > SEUIL_ESCALADE_PCT:
                emises.append(
                    self._emettre(
                        "taux_escalade",
                        (
                            f"Taux d'escalade élevé : {taux:.1f} % "
                            f"({nb_esc}/{len(self._escalades_recentes)} derniers mails > 30 %)."
                        ),
                        message_id=message_id,
                        extra={"taux_escalade_pct": round(taux, 2)},
                    )
                )

        return emises
