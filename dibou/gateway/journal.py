"""Journalisation JSONL structurée de tous les événements de la gateway et de l'agent."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from dibou.contrat import Evenement, cle_message_id


class JournalJSONL:
    """Écrit et relit les `Evenement` d'un run en JSON Lines."""

    def __init__(self, chemin: Path | str, run_id: str) -> None:
        self.chemin = Path(chemin)
        self.run_id = run_id
        self._lock = threading.Lock()
        self.chemin.parent.mkdir(parents=True, exist_ok=True)

    def enregistrer(
        self,
        *,
        noeud: str,
        type_evt: str,
        contenu: dict[str, Any] | None = None,
        message_id: str | None = None,
        duree_ms: float = 0.0,
        tokens_entree: int = 0,
        tokens_sortie: int = 0,
        tokens_cache: int = 0,
        cout_usd: float = 0.0,
    ) -> Evenement:
        evt = Evenement(
            run_id=self.run_id,
            message_id=message_id,
            noeud=noeud,
            type=type_evt,
            contenu=contenu or {},
            duree_ms=max(0.0, float(duree_ms)),
            tokens_entree=max(0, int(tokens_entree)),
            tokens_sortie=max(0, int(tokens_sortie)),
            tokens_cache=max(0, int(tokens_cache)),
            cout_usd=max(0.0, float(cout_usd)),
        )
        ligne = evt.model_dump_json() + "\n"
        with self._lock, self.chemin.open("a", encoding="utf-8") as fh:
            fh.write(ligne)
        return evt

    def lire_evenements(
        self,
        *,
        message_id: str | None = None,
        type_evt: str | None = None,
        noeud: str | None = None,
    ) -> list[Evenement]:
        if not self.chemin.exists():
            return []
        result: list[Evenement] = []
        with self._lock:
            lignes = self.chemin.read_text(encoding="utf-8").splitlines()
        # Écarte sans l'analyser une ligne qui ne cite pas ce mail : le journal fait des milliers de lignes.
        cherche = None if message_id is None else cle_message_id(message_id)
        cle = json.dumps(cherche or "", ensure_ascii=False)[1:-1]
        for raw in lignes:
            raw = raw.strip()
            if not raw or cle not in raw.lower():
                continue
            evt = Evenement.model_validate_json(raw)
            if cherche is not None and (evt.message_id is None or cle_message_id(evt.message_id) != cherche):
                continue
            if type_evt is not None and evt.type != type_evt:
                continue
            if noeud is not None and evt.noeud != noeud:
                continue
            result.append(evt)
        return result
