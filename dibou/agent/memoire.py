"""Mémoire longue de Dibou sur SqliteStore (notes structurées uniquement, jamais de texte brut)."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langgraph.store.sqlite import SqliteStore

NAMESPACE_MEMOIRE = ("dibou", "fournisseurs")


class MemoireLongue:
    """Façade synchrone sur `langgraph.store.sqlite.SqliteStore`."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,
            isolation_level=None,
        )
        self._store = SqliteStore(self._conn)
        self._store.setup()

    def close(self) -> None:
        self._conn.close()

    def lire(self, cle: str) -> dict[str, Any] | None:
        item = self._store.get(NAMESPACE_MEMOIRE, cle)
        if item is None:
            return None
        return dict(item.value)

    def ecrire(
        self,
        cle: str,
        note: str | dict[str, Any],
        *,
        type_note: str = "note",
        reference: str = "",
    ) -> dict[str, Any]:
        if isinstance(note, dict):
            payload = {
                "type": str(note.get("type") or type_note),
                "date": str(note.get("date") or datetime.now(UTC).date().isoformat()),
                "reference": str(note.get("reference") or reference),
                "motif": str(note.get("motif") or note.get("resume") or "")[:300],
            }
        else:
            payload = {
                "type": type_note,
                "date": datetime.now(UTC).date().isoformat(),
                "reference": reference,
                "motif": str(note)[:300],
            }
        self._store.put(NAMESPACE_MEMOIRE, cle, payload)
        return payload

    def lister(self) -> dict[str, dict[str, Any]]:
        items = self._store.search(NAMESPACE_MEMOIRE, limit=500)
        return {it.key: dict(it.value) for it in items}

    # Interface dict-like minimale pour compatibilité avec GatewayDibou
    def get(self, cle: str, default: Any = None) -> Any:
        val = self.lire(cle)
        return json.dumps(val, ensure_ascii=False) if val is not None else default

    def __setitem__(self, cle: str, note: str) -> None:
        self.ecrire(cle, note)
