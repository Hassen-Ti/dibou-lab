"""Client Mailpit sans Mailpit : pièces jointes que pypdf ne sait pas lire."""

from __future__ import annotations

import pytest

from dibou.gateway.mailpit import MailpitClient


@pytest.mark.parametrize("octets", [b"\x89PNG\r\n\x1a\n", b"%PDF-1.7\n1 0 obj", b""], ids=["image", "tronque", "vide"])
def test_piece_illisible_rendue_comme_texte_vide(monkeypatch: pytest.MonkeyPatch, octets: bytes) -> None:
    client = MailpitClient(api_url="http://127.0.0.1:8025")
    monkeypatch.setattr(client, "telecharger_piece_bytes", lambda *_: ("piece.bin", octets))
    res = client.extraire_texte_piece("<x@test>", 0)
    assert res["texte_vide"] is True
    assert res["erreur_lecture"]  # la cause reste lisible dans le journal
