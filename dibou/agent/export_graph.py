"""Export local du graphe LangGraph compilé en Mermaid (`docs/graphe_agent.mmd`)."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from dibou.agent.graphe import construire_graphe
from dibou.gateway.journal import JournalJSONL
from dibou.gateway.outils import GatewayDibou

ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = ROOT_DIR / "docs" / "graphe_agent.mmd"


class _DummyLLM:
    def bind_tools(self, tools: list[Any]) -> _DummyLLM:
        return self

    def invoke(self, messages: Any) -> Any:
        raise RuntimeError("DummyLLM ne doit pas être invoqué lors de l'export.")


def exporter_graphe(chemin_sortie: Path = DEFAULT_OUTPUT) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        journal = JournalJSONL(Path(tmp) / "export.jsonl", run_id="export")
        gw = GatewayDibou(odoo=None, mailpit=None, journal=journal, run_id="export")  # type: ignore[arg-type]
        graph = construire_graphe(gateway=gw, llm=_DummyLLM(), prompt_systeme="Export")
        mermaid = graph.get_graph().draw_mermaid()

    chemin_sortie.parent.mkdir(parents=True, exist_ok=True)
    chemin_sortie.write_text(mermaid + "\n", encoding="utf-8")
    return mermaid


def main() -> int:
    mermaid = exporter_graphe()
    print(mermaid)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
