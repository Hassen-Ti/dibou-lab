"""Client Mailpit sans Mailpit : pièces jointes que pypdf ne sait pas lire."""

from __future__ import annotations

import pytest
from pypdf.errors import PyPdfError

from dibou.gateway.mailpit import MailpitClient


@pytest.mark.xfail(strict=True, raises=PyPdfError, reason="Une pièce illisible (logo, PDF tronqué) arrête tout le run")
@pytest.mark.parametrize("octets", [b"\x89PNG\r\n\x1a\n", b"%PDF-1.7\n1 0 obj", b""], ids=["image", "tronque", "vide"])
def test_piece_illisible_rendue_comme_texte_vide(monkeypatch: pytest.MonkeyPatch, octets: bytes) -> None:
    client = MailpitClient(api_url="http://127.0.0.1:8025")
    monkeypatch.setattr(client, "telecharger_piece_bytes", lambda *_: ("piece.bin", octets))
    assert client.extraire_texte_piece("<x@test>", 0)["texte_vide"] is True
