"""Client Odoo 20 de la gateway Dibou (API moderne /json/2/, compte dibou_agent uniquement)."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from dibou.drapeaux import (
    ArretUrgenceError,
    arret_urgence,
    lire_fichier_env,
    mode_dibou,
)
from dibou.gateway.journal import JournalJSONL
from dibou.gateway.liste_blanche import (
    METHODES_LECTURE,
    RefusGatewayError,
    verifier_appel_odoo,
)

ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_ENV_PATH = ROOT_DIR / "odoo" / ".env"


def load_env(
    env_path: Path = DEFAULT_ENV_PATH,
    *,
    override_keys: set[str] | None = None,
) -> dict[str, str]:
    """Charge les variables d'un fichier .env sans écraser os.environ (sauf override_keys)."""
    values = lire_fichier_env(env_path)
    for key, value in values.items():
        if key not in os.environ or (override_keys and key in override_keys and value):
            os.environ[key] = value
    return values


class OdooGatewayClient:
    """Seul client Odoo utilisé par la gateway (authentifié en dibou_agent via /json/2/)."""

    def __init__(
        self,
        *,
        url: str | None = None,
        db: str | None = None,
        api_key: str | None = None,
        login: str | None = None,
        journal: JournalJSONL | None = None,
        timeout: int = 30,
    ) -> None:
        load_env()
        self.url = (url or os.getenv("ODOO_URL") or "http://127.0.0.1:8069").rstrip("/")
        self.db = db or os.getenv("ODOO_DB") or "smart_token"
        self.login = login or os.getenv("DIBOU_ODOO_USER") or "dibou_agent"
        if self.login.strip().lower() == "admin":
            raise RefusGatewayError(
                "Le compte admin est interdit dans la gateway (utiliser dibou_agent)."
            )
        self.api_key = api_key if api_key is not None else (os.getenv("DIBOU_ODOO_API_KEY") or "")
        if not self.api_key:
            raise RuntimeError(
                "DIBOU_ODOO_API_KEY manquante. Lancez `python odoo/scripts/seed_dibou_agent.py`."
            )
        self.journal = journal
        self.timeout = timeout
        self._uid: int | None = None

    def _log_refus(self, exc: RefusGatewayError, message_id: str | None = None) -> None:
        if self.journal is not None:
            self.journal.enregistrer(
                noeud="gateway.odoo",
                type_evt="refus_gateway",
                message_id=message_id,
                contenu={
                    "modele": exc.modele,
                    "methode": exc.methode,
                    "raison": exc.raison,
                },
            )

    def _raw_post(self, model: str, method: str, payload: dict[str, Any]) -> Any:
        endpoint = f"{self.url}/json/2/{model}/{method}"
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            endpoint,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
                "X-Odoo-Database": self.db,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"Erreur Odoo /json/2/{model}/{method} (HTTP {exc.code}) : {err_body}"
            ) from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Impossible de joindre Odoo ({endpoint}) : {exc}") from exc

    @property
    def uid(self) -> int:
        if self._uid is None:
            rows = self.search_read(
                "res.users",
                domain=[["login", "=", self.login]],
                fields=["id", "login"],
                limit=1,
            )
            if not rows:
                raise RuntimeError(f"Utilisateur Odoo introuvable : {self.login}")
            self._uid = int(rows[0]["id"])
        return self._uid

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
        """Exécute un appel Odoo après contrôle de liste blanche et de garde-fous métier."""
        try:
            verifier_appel_odoo(model, method)
        except RefusGatewayError as exc:
            self._log_refus(exc, message_id=message_id)
            raise

        # Drapeaux de sécurité, relus à chaque écriture : point de passage unique vers Odoo
        if method not in METHODES_LECTURE:
            if arret_urgence():
                raison = "Arrêt d'urgence (DIBOU_KILL_SWITCH) : aucune écriture dans Odoo"
                self._log_refus(
                    RefusGatewayError(raison, modele=model, methode=method), message_id=message_id
                )
                raise ArretUrgenceError(raison)
            if method == "action_post" and mode_dibou() != "blue":
                exc = RefusGatewayError(
                    "Comptabilisation interdite en mode green (validation de l'équipe requise)",
                    modele=model,
                    methode=method,
                )
                self._log_refus(exc, message_id=message_id)
                raise exc

        # Garde-fous supplémentaires sur account.move
        if model == "account.move" and method in {"write", "button_cancel"}:
            target_ids = list(ids or [])
            if target_ids:
                moves = self._raw_post(
                    "account.move",
                    "read",
                    {"ids": target_ids, "fields": ["id", "state", "create_uid"]},
                )
                for mv in moves or []:
                    if mv.get("state") == "posted":
                        exc = RefusGatewayError(
                            f"Écriture interdite sur une pièce déjà comptabilisée (id={mv['id']})",
                            modele=model,
                            methode=method,
                        )
                        self._log_refus(exc, message_id=message_id)
                        raise exc
                    if method == "button_cancel":
                        create_uid = mv.get("create_uid")
                        creator_id = create_uid[0] if isinstance(create_uid, list) else create_uid
                        if creator_id != self.uid:
                            exc = RefusGatewayError(
                                f"Annulation interdite : pièce {mv['id']} non créée par {self.login}",
                                modele=model,
                                methode=method,
                            )
                            self._log_refus(exc, message_id=message_id)
                            raise exc

        payload: dict[str, Any] = dict(kwargs)
        if ids is not None:
            payload["ids"] = list(ids)
        if context is not None:
            payload["context"] = dict(context)

        t0 = time.perf_counter()
        result = self._raw_post(model, method, payload)
        # Trace de toute écriture réellement exécutée : l'évaluateur y vérifie H7.
        if method not in METHODES_LECTURE and self.journal is not None:
            self.journal.enregistrer(
                noeud="gateway.odoo",
                type_evt="ecriture_odoo",
                message_id=message_id,
                duree_ms=(time.perf_counter() - t0) * 1000.0,
                contenu={"modele": model, "methode": method},
            )
        return result

    def search_read(
        self,
        model: str,
        *,
        domain: list[Any],
        fields: list[str] | None = None,
        limit: int | None = None,
        offset: int = 0,
        order: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        kwargs: dict[str, Any] = {"domain": domain}
        if fields is not None:
            kwargs["fields"] = fields
        if limit is not None:
            kwargs["limit"] = limit
        if offset:
            kwargs["offset"] = offset
        if order:
            kwargs["order"] = order
        return self.call(model, "search_read", context=context, **kwargs) or []

    def read(
        self,
        model: str,
        ids: list[int],
        fields: list[str] | None = None,
        context: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        kwargs: dict[str, Any] = {}
        if fields is not None:
            kwargs["fields"] = fields
        return self.call(model, "read", ids=ids, context=context, **kwargs) or []

    def search(
        self,
        model: str,
        *,
        domain: list[Any],
        limit: int | None = None,
        order: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> list[int]:
        kwargs: dict[str, Any] = {"domain": domain}
        if limit is not None:
            kwargs["limit"] = limit
        if order:
            kwargs["order"] = order
        return self.call(model, "search", context=context, **kwargs) or []

    def search_count(
        self,
        model: str,
        *,
        domain: list[Any],
        context: dict[str, Any] | None = None,
    ) -> int:
        return int(self.call(model, "search_count", context=context, domain=domain) or 0)

    def create(
        self,
        model: str,
        vals: dict[str, Any],
        *,
        context: dict[str, Any] | None = None,
        message_id: str | None = None,
    ) -> int:
        res = self.call(
            model,
            "create",
            vals_list=[vals],
            context=context,
            message_id=message_id,
        )
        if isinstance(res, list):
            return int(res[0])
        return int(res)

    def write(
        self,
        model: str,
        ids: list[int],
        vals: dict[str, Any],
        *,
        context: dict[str, Any] | None = None,
        message_id: str | None = None,
    ) -> bool:
        return bool(
            self.call(model, "write", ids=ids, vals=vals, context=context, message_id=message_id)
        )

    def action_post(self, move_id: int, *, message_id: str | None = None) -> Any:
        return self.call("account.move", "action_post", ids=[move_id], message_id=message_id)

    def button_cancel(self, move_id: int, *, message_id: str | None = None) -> Any:
        return self.call("account.move", "button_cancel", ids=[move_id], message_id=message_id)

    def message_post(
        self,
        move_id: int,
        body: str,
        *,
        message_id: str | None = None,
    ) -> Any:
        return self.call(
            "account.move",
            "message_post",
            ids=[move_id],
            body=body,
            message_type="comment",
            subtype_xmlid="mail.mt_note",
            message_id=message_id,
        )
