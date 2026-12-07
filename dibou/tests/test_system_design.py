"""Test de synchronisation entre le graphe compilé, graphe_agent.mmd et system_design.md."""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

from dibou.agent.export_graph import exporter_graphe

ROOT_DIR = Path(__file__).resolve().parents[2]
GRAPHE_MMD = ROOT_DIR / "docs" / "graphe_agent.mmd"
SYSTEM_DESIGN = ROOT_DIR / "docs" / "system_design.md"


def test_graphe_mermaid_synchronise_avec_system_design() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        mermaid_genere = exporter_graphe(Path(tmp) / "tmp_graph.mmd").strip()

    assert GRAPHE_MMD.exists(), f"{GRAPHE_MMD} manquant"
    assert SYSTEM_DESIGN.exists(), f"{SYSTEM_DESIGN} manquant"

    mmd_fichier = GRAPHE_MMD.read_text(encoding="utf-8").strip()
    assert mmd_fichier == mermaid_genere, (
        "docs/graphe_agent.mmd n'est plus synchronisé avec le graphe LangGraph compilé."
    )

    sd_text = SYSTEM_DESIGN.read_text(encoding="utf-8")
    blocs_mermaid = re.findall(r"```mermaid\r?\n(.*?)\r?\n```", sd_text, flags=re.DOTALL)
    assert any(b.strip() == mermaid_genere for b in blocs_mermaid), (
        "Le bloc Mermaid de l'agent dans docs/system_design.md diffère du graphe compilé."
    )
