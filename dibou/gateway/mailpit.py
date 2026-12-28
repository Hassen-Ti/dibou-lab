"""Client Mailpit 1.34.1 de la gateway Dibou (relève lecture seule + envoi encadré)."""

from __future__ import annotations

import argparse
import io
import json
import os
import urllib.error
import urllib.request
from typing import Any

from pypdf import PdfReader

from dibou.contrat import MailEntrant, PieceJointe
from dibou.gateway.odoo import load_env

ADRESSE_DIBOU = "factures@smarttoken.fr"


def _normaliser_message_id(mid: str) -> str:
    cleaned = (mid or "").strip()
    if not cleaned:
        return ""
    if not cleaned.startswith("<"):
        cleaned = f"<{cleaned}"
    if not cleaned.endswith(">"):
        cleaned = f"{cleaned}>"
    return cleaned


class MailpitClient:
    """Accès à l'API HTTP Mailpit (lecture des mails entrants, extraction PDF, envoi)."""

    def __init__(self, api_url: str | None = None, timeout: int = 20) -> None:
        load_env()
        self.api_url = (
            api_url or os.getenv("MAILPIT_API_URL") or "http://127.0.0.1:8025"
        ).rstrip("/")
        self.timeout = timeout
        self._id_par_message_id: dict[str, str] = {}

    def _get_json(self, path: str) -> Any:
        url = f"{self.api_url}{path}"
        req = urllib.request.Request(url, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, urllib.error.HTTPError) as exc:
            raise RuntimeError(f"Erreur Mailpit GET {path} : {exc}") from exc

    def _get_bytes(self, path: str) -> bytes:
        url = f"{self.api_url}{path}"
        req = urllib.request.Request(url, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.read()
        except (urllib.error.URLError, urllib.error.HTTPError) as exc:
            raise RuntimeError(f"Erreur Mailpit GET {path} : {exc}") from exc

    def _post_json(self, path: str, payload: dict[str, Any]) -> Any:
        url = f"{self.api_url}{path}"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else {}
        except (urllib.error.URLError, urllib.error.HTTPError) as exc:
            raise RuntimeError(f"Erreur Mailpit POST {path} : {exc}") from exc

    def _lister_messages_bruts(self, limit: int = 5000) -> list[dict[str, Any]]:
        data = self._get_json(f"/api/v1/messages?limit={limit}")
        return list(data.get("messages") or [])

    def relever_mails(self, *, complet: bool = False) -> tuple[list[MailEntrant], dict[str, int]]:
        """Relève les mails entrants triés par date de réception, sans doublon, en ignorant Dibou."""
        bruts = self._lister_messages_bruts()
        vus: set[str] = set()
        ignores_dibou = 0
        doublons = 0
        mails: list[MailEntrant] = []
        self._id_par_message_id.clear()

        for msg in bruts:
            from_addr = ((msg.get("From") or {}).get("Address") or "").strip().lower()
            if from_addr == ADRESSE_DIBOU:
                ignores_dibou += 1
                continue

            mid = _normaliser_message_id(msg.get("MessageID") or "")
            if not mid:
                continue
            mid_key = mid.lower()
            if mid_key in vus:
                doublons += 1
                continue
            vus.add(mid_key)

            mp_id = str(msg.get("ID") or "")
            self._id_par_message_id[mid_key] = mp_id

            date_str = str(msg.get("Date") or msg.get("Created") or "")
            if complet:
                mails.append(self.lire_mail(mid))
            else:
                nb_pj = int(msg.get("Attachments") or 0)
                pieces = [
                    PieceJointe(index=i, nom=f"piece_{i}.pdf") for i in range(nb_pj)
                ]
                mails.append(
                    MailEntrant(
                        message_id=mid,
                        mail_from=from_addr,
                        objet=str(msg.get("Subject") or ""),
                        corps="",
                        date_reception=date_str,
                        in_reply_to=None,
                        pieces=pieces,
                    )
                )

        mails.sort(key=lambda m: (m.date_reception, m.message_id.lower()))
        stats = {
            "total_brut": len(bruts),
            "entrants": len(mails),
            "ignores_dibou": ignores_dibou,
            "doublons": doublons,
        }
        return mails, stats

    def _resoudre_mailpit_id(self, message_id: str) -> str:
        key = _normaliser_message_id(message_id).lower()
        if key not in self._id_par_message_id:
            self.relever_mails(complet=False)
        mp_id = self._id_par_message_id.get(key)
        if not mp_id:
            raise KeyError(f"Mail introuvable dans Mailpit : {message_id}")
        return mp_id

    def lire_mail(self, message_id: str) -> MailEntrant:
        """Lit le contenu complet (corps, In-Reply-To, métadonnées des pièces jointes) d'un mail."""
        mp_id = self._resoudre_mailpit_id(message_id)
        detail = self._get_json(f"/api/v1/message/{mp_id}")
        headers = self._get_json(f"/api/v1/message/{mp_id}/headers")

        in_reply_to_vals = headers.get("In-Reply-To") or headers.get("in-reply-to") or []
        in_reply_to = (
            _normaliser_message_id(in_reply_to_vals[0])
            if isinstance(in_reply_to_vals, list) and in_reply_to_vals
            else None
        )

        attachments = detail.get("Attachments") or []
        pieces = [
            PieceJointe(
                index=idx,
                nom=str(att.get("FileName") or f"piece_{idx}.pdf"),
                content_type=str(att.get("ContentType") or "application/pdf"),
                taille=int(att.get("Size") or 0),
            )
            for idx, att in enumerate(attachments)
        ]

        from_addr = ((detail.get("From") or {}).get("Address") or "").strip().lower()
        corps = str(detail.get("Text") or detail.get("HTML") or "")
        date_str = str(detail.get("Date") or detail.get("Created") or "")
        mid = _normaliser_message_id(detail.get("MessageID") or message_id)

        return MailEntrant(
            message_id=mid,
            mail_from=from_addr,
            objet=str(detail.get("Subject") or ""),
            corps=corps,
            date_reception=date_str,
            in_reply_to=in_reply_to,
            pieces=pieces,
        )

    def telecharger_piece_bytes(self, message_id: str, index: int) -> tuple[str, bytes]:
        """Télécharge les octets d'une pièce jointe (strictement interne à la gateway)."""
        mp_id = self._resoudre_mailpit_id(message_id)
        detail = self._get_json(f"/api/v1/message/{mp_id}")
        attachments = detail.get("Attachments") or []
        if index < 0 or index >= len(attachments):
            raise IndexError(
                f"Index de pièce jointe invalide ({index}) pour {message_id} ({len(attachments)} pièces)"
            )
        att = attachments[index]
        part_id = att.get("PartID")
        filename = str(att.get("FileName") or f"piece_{index}.pdf")
        data = self._get_bytes(f"/api/v1/message/{mp_id}/part/{part_id}")
        return filename, data

    def extraire_texte_piece(self, message_id: str, index: int) -> dict[str, Any]:
        """Extrait le texte d'une pièce PDF via pypdf sans exposer les octets.

        Une pièce illisible (image, PDF tronqué ou chiffré) est rendue comme un texte vide.
        """
        filename, pdf_bytes = self.telecharger_piece_bytes(message_id, index)
        try:
            pages_text = [(page.extract_text() or "") for page in PdfReader(io.BytesIO(pdf_bytes)).pages]
            erreur = None
        except Exception as exc:  # un fichier reçu peut faire lever n'importe quoi à pypdf, pas seulement PyPdfError
            pages_text = []
            erreur = f"{type(exc).__name__}: {exc}"
        texte = "\n".join(pages_text).strip()
        return {
            "nom": filename,
            "nb_pages": len(pages_text),
            "erreur_lecture": erreur,
            "texte": texte,
            "texte_vide": len(texte) < 20,
        }

    def envoyer_mail(
        self,
        *,
        destinataire: str,
        objet: str,
        corps: str,
        ref_message_id: str,
        run_id: str,
    ) -> dict[str, Any]:
        """Envoie un mail dans Mailpit via POST /api/v1/send depuis factures@smarttoken.fr."""
        payload = {
            "From": {"Email": ADRESSE_DIBOU, "Name": "Dibou — Smart Token SAS"},
            "To": [{"Email": destinataire}],
            "Subject": objet,
            "Text": corps,
            "Headers": {
                "In-Reply-To": _normaliser_message_id(ref_message_id),
                "X-Dibou-Run": run_id,
            },
        }
        return self._post_json("/api/v1/send", payload)


def main() -> int:
    parser = argparse.ArgumentParser(description="Relève Mailpit de la gateway Dibou.")
    parser.add_argument("--resume", action="store_true", help="Affiche un résumé de la relève.")
    parser.add_argument("--api-url", default=None)
    args = parser.parse_args()

    client = MailpitClient(api_url=args.api_url)
    mails, stats = client.relever_mails(complet=False)

    print(
        f"Relève Mailpit : {stats['entrants']} mails entrants, "
        f"{stats['doublons']} doublon(s), "
        f"{stats['ignores_dibou']} mail(s) Dibou ignoré(s)."
    )
    if args.resume and mails:
        print("\n--- 3 premiers mails ---")
        for m in mails[:3]:
            print(
                f"  {m.date_reception} | {m.message_id} | {m.mail_from} | "
                f"{m.objet} ({len(m.pieces)} PJ)"
            )
        print("\n--- 3 derniers mails ---")
        for m in mails[-3:]:
            print(
                f"  {m.date_reception} | {m.message_id} | {m.mail_from} | "
                f"{m.objet} ({len(m.pieces)} PJ)"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
