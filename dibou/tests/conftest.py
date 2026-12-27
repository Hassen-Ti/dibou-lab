"""Isolement des tests Dibou (règle 2.6 bis).

- Vide OPENAI_API_KEY dans l'environnement pour tous les tests.
- Bloque tout accès réseau sortant, sauf 127.0.0.1 pour les tests marqués `integration`.
- Ignore les tests marqués `integration` sauf si `DIBOU_TESTS_INTEGRATION=1`.
- Redirige `DIBOU_RUNS_DIR` vers un dossier temporaire.
- Fixe les drapeaux : mode blue, arrêt d'urgence baissé.
"""

from __future__ import annotations

import os
import socket
from pathlib import Path
from typing import Any

import pytest

from dibou import drapeaux

_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "integration: tests qui parlent aux conteneurs locaux Odoo/Mailpit (nécessite DIBOU_TESTS_INTEGRATION=1)",
    )


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    if os.environ.get("DIBOU_TESTS_INTEGRATION") == "1":
        return
    skip_integ = pytest.mark.skip(
        reason="Test d'intégration ignoré (définir DIBOU_TESTS_INTEGRATION=1 pour l'exécuter)."
    )
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip_integ)


@pytest.fixture(autouse=True)
def _isoler_environnement(
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # Vide et non absente : `load_env` remettrait la vraie clé lue dans `odoo/.env`.
    monkeypatch.setenv("OPENAI_API_KEY", "")
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("DIBOU_RUNS_DIR", str(runs_dir))
    # Les tests ne dépendent pas des drapeaux réglés dans le `odoo/.env` du poste.
    monkeypatch.setenv("DIBOU_MODE", "blue")
    monkeypatch.setenv("DIBOU_KILL_SWITCH", "0")
    monkeypatch.setattr(drapeaux, "CHEMIN_ENV", tmp_path / "absent.env")

    is_integration = request.node.get_closest_marker("integration") is not None

    orig_connect = socket.socket.connect
    orig_create_connection = socket.create_connection
    orig_socketpair = socket.socketpair
    in_socketpair = False

    def _verifier_hote(host: Any) -> None:
        if in_socketpair:
            return
        h = str(host or "").strip().lower()
        if is_integration and h in _LOOPBACK_HOSTS:
            return
        raise RuntimeError(
            f"Accès réseau bloqué pendant les tests vers {host!r} "
            f"(integration={is_integration})."
        )

    def _guarded_socketpair(*args: Any, **kwargs: Any) -> Any:
        nonlocal in_socketpair
        in_socketpair = True
        try:
            return orig_socketpair(*args, **kwargs)
        finally:
            in_socketpair = False

    def _guarded_connect(self: socket.socket, address: Any) -> Any:
        if isinstance(address, tuple) and address:
            _verifier_hote(address[0])
        return orig_connect(self, address)

    def _guarded_create_connection(address: tuple[Any, Any], *args: Any, **kwargs: Any) -> Any:
        if isinstance(address, tuple) and address:
            _verifier_hote(address[0])
        return orig_create_connection(address, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", _guarded_connect)
    monkeypatch.setattr(socket, "create_connection", _guarded_create_connection)
    monkeypatch.setattr(socket, "socketpair", _guarded_socketpair)
