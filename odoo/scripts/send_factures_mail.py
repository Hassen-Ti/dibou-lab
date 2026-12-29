#!/usr/bin/env python3
"""
Simule la réception de factures fournisseurs par email dans Mailpit (localhost:1025)
à destination de factures@smarttoken.fr, avec le PDF en pièce jointe et une date
de réception alignée sur la date d'émission de chaque facture.

Script sans dépendance externe (bibliothèque standard Python uniquement).

Exemples d'utilisation :
  # Aperçu des 5 premières factures sans rien envoyer :
  python send_factures_mail.py --limit 5 --dry-run

  # Envoyer 1 facture précise :
  python send_factures_mail.py --facture FA-001-2024-0001

  # Envoyer les 10 premières factures (triées par date d'émission) :
  python send_factures_mail.py --limit 10

  # Envoyer tous les mails des lots 1 à 4 (350) :
  python send_factures_mail.py --all

  # Forcer une date précise au lieu de la date d'émission :
  python send_factures_mail.py --facture FA-001-2024-0001 --date 2026-12-01
"""

from __future__ import annotations

import argparse
import json
import os
import smtplib
import sqlite3
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime, formataddr
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT_DIR / "facture_pdf" / "data"
SQLITE_DB_PATH = DATA_DIR / "factures.db"
FACTURES_PDF_DIR = ROOT_DIR / "facture_pdf" / "output" / "factures"


def build_message_datetime(
    facture_id: int,
    date_emission: str,
    date_mode: str,
    custom_date: str | None,
) -> datetime:
    """Construit la date/heure RFC 2822 du mail."""
    tz_paris = timezone(timedelta(hours=1))  # CET (+01:00)

    if custom_date:
        base_date = datetime.strptime(custom_date, "%Y-%m-%d").date()
        hour = 9 + (facture_id % 9)
        minute = (facture_id * 17) % 60
        return datetime(base_date.year, base_date.month, base_date.day, hour, minute, 0, tzinfo=tz_paris)

    if date_mode == "now":
        return datetime.now(tz_paris)

    # Mode 'invoice' (défaut) : date d'émission de la facture + heure ouvrée déterministe (08h30-17h59)
    base_date = datetime.strptime(date_emission, "%Y-%m-%d").date()
    hour = 8 + ((facture_id * 3) % 10)
    minute = (facture_id * 13 + 7) % 60
    if hour == 8 and minute < 30:
        minute += 30
    return datetime(base_date.year, base_date.month, base_date.day, hour, minute, 0, tzinfo=tz_paris)


def format_fr_date(iso_date: str) -> str:
    return datetime.strptime(iso_date, "%Y-%m-%d").strftime("%d/%m/%Y")


def fetch_existing_message_ids(api_url: str) -> set[str]:
    """Récupère les MessageID déjà présents dans Mailpit pour garantir l'idempotence."""
    endpoint = f"{api_url.rstrip('/')}/api/v1/messages?limit=5000"
    try:
        with urllib.request.urlopen(endpoint, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"Impossible de joindre l'API Mailpit sur {endpoint} : {exc}"
        ) from exc

    existing: set[str] = set()
    for m in data.get("messages") or []:
        mid = (m.get("MessageID") or "").strip().strip("<>").lower()
        if mid:
            existing.add(mid)
    return existing


def expected_message_id(numero: str, fournisseur_email: str) -> str:
    domain = fournisseur_email.split("@")[-1].strip().lower()
    return f"{numero.strip().lower()}@{domain}"


def load_factures(
    sqlite_path: Path,
    factures_filter: list[str] | None,
    lot_filter: int | None,
    limit: int | None,
    offset: int,
) -> list[dict[str, Any]]:
    conn = sqlite3.connect(sqlite_path)
    conn.row_factory = sqlite3.Row
    try:
        items: list[dict[str, Any]] = []

        # Lots 1 & 2 (table factures)
        if lot_filter in (None, 1, 2):
            base_sql = """
                SELECT
                    fa.id,
                    fa.numero,
                    fa.date_emission,
                    fa.date_emission AS date_reception,
                    fa.date_echeance,
                    fa.total_ht,
                    fa.total_tva,
                    fa.total_ttc,
                    fa.lot,
                    bc.numero AS bc_numero,
                    f.raison_sociale AS fournisseur_nom,
                    f.email AS fournisseur_email
                FROM factures fa
                JOIN fournisseurs f ON fa.fournisseur_id = f.id
                LEFT JOIN bons_commande bc ON fa.bon_commande_id = bc.id
            """
            where_clauses: list[str] = []
            params: list[Any] = []
            if factures_filter:
                placeholders = ",".join("?" for _ in factures_filter)
                where_clauses.append(f"fa.numero IN ({placeholders})")
                params.extend(factures_filter)
            if lot_filter is not None:
                where_clauses.append("fa.lot = ?")
                params.append(lot_filter)
            if where_clauses:
                base_sql += " WHERE " + " AND ".join(where_clauses)
            base_sql += " ORDER BY fa.date_emission ASC, fa.id ASC"

            for r in conn.execute(base_sql, params).fetchall():
                d = dict(r)
                d["pdf_filename"] = f"{d['numero']}.pdf"
                d["attachment_name"] = f"{d['numero']}.pdf"
                d["message_id"] = f"<{expected_message_id(d['numero'], d['fournisseur_email'])}>"
                d["attachments"] = [(d["pdf_filename"], d["attachment_name"])]
                d["in_reply_to"] = None
                d["custom_subject"] = None
                d["custom_body"] = None
                d["champ_illisible"] = None
                d["sort_key"] = (d["date_reception"], 0, d["id"])
                items.append(d)

        # Lot 3 (table pieges_factures, si présente)
        has_lot3 = (
            conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='pieges_factures'"
            ).fetchone()
            is not None
        )
        if has_lot3 and lot_filter in (None, 3):
            p_sql = """
                SELECT
                    piege_id,
                    lot,
                    numero_imprime AS numero,
                    bc_numero_imprime AS bc_numero,
                    raison_sociale AS fournisseur_nom,
                    mail_from AS fournisseur_email,
                    date_emission,
                    date_reception,
                    date_echeance,
                    total_ht,
                    total_tva,
                    total_ttc,
                    champ_illisible,
                    pdf_path,
                    nom_piece_jointe,
                    message_id
                FROM pieges_factures
            """
            p_params: list[Any] = []
            if factures_filter:
                placeholders = ",".join("?" for _ in factures_filter)
                p_sql += f" WHERE (numero_imprime IN ({placeholders}) OR piege_id IN ({placeholders}))"
                p_params.extend(factures_filter)
                p_params.extend(factures_filter)
            p_sql += " ORDER BY date_reception ASC, piege_id ASC"

            for r in conn.execute(p_sql, p_params).fetchall():
                d = dict(r)
                # Heure déterministe dérivée du numéro de piège (P01 -> 1001, P30 -> 1030)
                d["id"] = 1000 + int(d["piege_id"][1:])
                d["pdf_filename"] = Path(d["pdf_path"]).name
                d["attachment_name"] = d["nom_piece_jointe"] or d["pdf_filename"]
                # Source unique : générateur (colonne pieges_factures.message_id).
                mid = (d.get("message_id") or "").strip()
                if not mid:
                    raise RuntimeError(f"{d['piege_id']} sans message_id en base")
                if not mid.startswith("<"):
                    mid = f"<{mid}>"
                d["message_id"] = mid
                d["attachments"] = [(d["pdf_filename"], d["attachment_name"])]
                d["in_reply_to"] = None
                d["custom_subject"] = None
                d["custom_body"] = None
                d["sort_key"] = (d["date_reception"], 1, d["piege_id"])
                items.append(d)

        # Lots 4 et 5 (tables lotN_mails + lotN_pieces, si présentes).
        # Lot 5 : jeu de test jamais vu, envoyé seulement avec --lot 5, jamais avec --all.
        for lot in (4, 5):
            present = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?", (f"lot{lot}_mails",)
            ).fetchone()
            if present is None or not (lot_filter == lot or (lot_filter is None and lot == 4)):
                continue
            m_sql = f"""
                SELECT
                    m.piege_id,
                    m.lot,
                    m.type_mail,
                    m.mail_from AS fournisseur_email,
                    m.objet AS custom_subject,
                    m.corps AS custom_body,
                    m.date_reception,
                    m.message_id,
                    m.in_reply_to,
                    f.raison_sociale AS fournisseur_nom
                FROM lot{lot}_mails m
                LEFT JOIN fournisseurs f ON m.fournisseur_id = f.id
            """
            m_params: list[Any] = []
            if factures_filter:
                placeholders = ",".join("?" for _ in factures_filter)
                m_sql += f" WHERE m.piege_id IN ({placeholders})"
                m_params.extend(factures_filter)
            m_sql += " ORDER BY m.date_reception ASC, m.piege_id ASC"

            for r in conn.execute(m_sql, m_params).fetchall():
                d = dict(r)
                d["id"] = (lot - 2) * 1000 + int(d["piege_id"][1:])
                d["numero"] = d["piege_id"]
                d["date_emission"] = d["date_reception"]
                d["date_echeance"] = d["date_reception"]
                d["total_ttc"] = None
                d["fournisseur_nom"] = d.get("fournisseur_nom") or d["fournisseur_email"].split("@")[0]
                mid = (d.get("message_id") or "").strip()
                if not mid:
                    raise RuntimeError(f"{d['piege_id']} sans message_id en base")
                if not mid.startswith("<"):
                    mid = f"<{mid}>"
                d["message_id"] = mid

                pieces = conn.execute(
                    f"SELECT pdf_path, nom_piece_jointe FROM lot{lot}_pieces WHERE piege_id = ? ORDER BY ordre ASC",
                    (d["piege_id"],),
                ).fetchall()
                d["attachments"] = [
                    (Path(p["pdf_path"]).name, p["nom_piece_jointe"] or Path(p["pdf_path"]).name)
                    for p in pieces
                    if p["pdf_path"]
                ]
                d["pdf_filename"] = d["attachments"][0][0] if d["attachments"] else ""
                d["attachment_name"] = d["attachments"][0][1] if d["attachments"] else ""
                d["sort_key"] = (d["date_reception"], lot - 2, d["piege_id"])
                items.append(d)

        items.sort(key=lambda x: x["sort_key"])
        if offset > 0:
            items = items[offset:]
        if limit is not None:
            items = items[:limit]
        return items
    finally:
        conn.close()


def build_email(
    facture: dict[str, Any],
    attachment_paths: list[tuple[Path, str]],
    recipient: str,
    msg_dt: datetime,
) -> EmailMessage:
    fournisseur = facture["fournisseur_nom"]
    fournisseur_email = facture["fournisseur_email"]

    msg = EmailMessage()
    msg["From"] = formataddr((fournisseur, fournisseur_email))
    msg["To"] = recipient
    msg["Date"] = format_datetime(msg_dt)
    msg["Message-ID"] = facture["message_id"]
    if facture.get("in_reply_to"):
        msg["In-Reply-To"] = facture["in_reply_to"]
        msg["References"] = facture["in_reply_to"]

    if facture.get("custom_subject") is not None and facture.get("custom_body") is not None:
        msg["Subject"] = facture["custom_subject"]
        msg.set_content(facture["custom_body"], charset="utf-8")
    else:
        numero = facture.get("numero")
        bc_numero = facture.get("bc_numero")
        date_em_fr = format_fr_date(facture["date_emission"])
        date_ech_fr = format_fr_date(facture["date_echeance"])
        champ_illisible = facture.get("champ_illisible")

        msg["Subject"] = (
            f"Facture {numero} — {fournisseur}"
            if numero
            else f"Facture du {date_em_fr} — {fournisseur}"
        )
        intro = "Veuillez trouver ci-joint notre facture"
        if numero:
            intro += f" n° {numero}"
        intro += f" du {date_em_fr}"
        if bc_numero:
            intro += f", relative au bon de commande {bc_numero}"
        intro += "."

        details: list[str] = []
        if not champ_illisible and facture.get("total_ttc") is not None:
            total_ttc = f"{float(facture['total_ttc']):.2f}".replace(".", ",")
            details.append(f"- Montant TTC : {total_ttc} €")
        details.append(f"- Date d'échéance : {date_ech_fr}")

        body = (
            f"Bonjour,\n\n"
            f"{intro}\n\n"
            + "\n".join(details)
            + "\n\nNous restons à votre disposition pour toute question.\n\n"
            f"Cordialement,\n"
            f"Service Comptabilité — {fournisseur}\n"
            f"{fournisseur_email}\n"
        )
        msg.set_content(body, charset="utf-8")

    for pdf_path, attach_name in attachment_paths:
        msg.add_attachment(
            pdf_path.read_bytes(),
            maintype="application",
            subtype="pdf",
            filename=attach_name,
        )
    return msg


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Envoie des factures PDF en SMTP vers Mailpit avec la date d'émission du document."
    )
    parser.add_argument(
        "--smtp-host",
        default=os.getenv("MAILPIT_SMTP_HOST", "localhost"),
        help="Hôte SMTP Mailpit (défaut: localhost)",
    )
    parser.add_argument(
        "--smtp-port",
        type=int,
        default=int(os.getenv("MAILPIT_SMTP_PORT", "1025")),
        help="Port SMTP Mailpit (défaut: 1025)",
    )
    parser.add_argument(
        "--api-url",
        default=os.getenv("MAILPIT_API_URL", "http://localhost:8025"),
        help="URL API Mailpit pour déduplication (défaut: http://localhost:8025)",
    )
    parser.add_argument(
        "--to",
        default=os.getenv("FACTURES_EMAIL", "factures@smarttoken.fr"),
        help="Adresse de réception fictive (défaut: factures@smarttoken.fr)",
    )
    parser.add_argument(
        "--facture",
        action="append",
        dest="factures",
        help="Numéro de facture précis (répétable, ex. --facture FA-001-2024-0001)",
    )
    parser.add_argument(
        "--lot",
        type=int,
        choices=(1, 2, 3, 4, 5),
        default=None,
        help="Filtrer sur le lot 1 (200 FA), lot 2 (100 FA), lot 3 (30 pièges), lot 4 (20 mails) ou lot 5 "
        "(20 mails de test, run final seulement).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Nombre maximum de factures à envoyer.",
    )
    parser.add_argument(
        "--offset",
        type=int,
        default=0,
        help="Décalage dans la liste triée par date d'émission (défaut: 0).",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Envoyer tous les mails des lots 1 à 4 (jamais le lot 5).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Ré-envoyer même si le Message-ID existe déjà dans Mailpit.",
    )
    parser.add_argument(
        "--date-mode",
        choices=("invoice", "now"),
        default="invoice",
        help="'invoice' = date d'émission de la facture (défaut), 'now' = date actuelle.",
    )
    parser.add_argument(
        "--date",
        dest="custom_date",
        default=None,
        help="Forcer une date précise (format YYYY-MM-DD).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Affiche les mails qui seraient envoyés sans rien envoyer.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    if (
        not args.factures
        and args.limit is None
        and not args.all
        and args.lot is None
        and not args.dry_run
    ):
        print(
            "Précise quelles factures envoyer : --facture FA-..., --lot 1|2|3|4|5, --limit N, ou --all.",
            file=sys.stderr,
        )
        return 1

    if not SQLITE_DB_PATH.exists():
        print(f"Base SQLite introuvable : {SQLITE_DB_PATH}", file=sys.stderr)
        return 1

    factures = load_factures(
        SQLITE_DB_PATH, args.factures, args.lot, args.limit, args.offset
    )
    if not factures:
        print("Aucune facture trouvée pour ces critères.")
        return 0

    existing_ids = set() if args.force else fetch_existing_message_ids(args.api_url)
    print(
        f"Factures sélectionnées : {len(factures)} | Déjà dans Mailpit : {len(existing_ids)} | "
        f"Destinataire : {args.to} | SMTP : {args.smtp_host}:{args.smtp_port}"
    )
    if args.dry_run:
        print("Mode --dry-run actif : aucun mail ne sera envoyé.")

    sent = 0
    skipped = 0
    missing_pdf = 0

    smtp_conn: smtplib.SMTP | None = None
    try:
        if not args.dry_run:
            smtp_conn = smtplib.SMTP(args.smtp_host, args.smtp_port, timeout=30)

        for fa in factures:
            label = fa.get("numero") or fa.get("piege_id") or fa["pdf_filename"]
            mid = fa["message_id"].strip().strip("<>").lower()
            if mid in existing_ids:
                skipped += 1
                continue

            attach_specs = fa.get("attachments") or []
            attachment_paths: list[tuple[Path, str]] = []
            missing_any = False
            for fname, aname in attach_specs:
                p = FACTURES_PDF_DIR / fname
                if not p.exists():
                    print(f"  [ABSENT] PDF introuvable : {p}")
                    missing_pdf += 1
                    missing_any = True
                    break
                attachment_paths.append((p, aname))
            if missing_any:
                continue

            msg_dt = build_message_datetime(
                fa["id"], fa["date_reception"], args.date_mode, args.custom_date
            )
            ttc_str = f"{float(fa['total_ttc']):.2f} €" if fa.get("total_ttc") is not None else f"{len(attachment_paths)} PJ"
            if args.dry_run:
                sent += 1
                if sent <= 10 and fa["lot"] != 5:
                    print(
                        f"  [DRY-RUN] {msg_dt.strftime('%Y-%m-%d %H:%M')} | "
                        f"From: {fa['fournisseur_email']:<30} | {label} ({ttc_str})"
                    )
            else:
                msg = build_email(fa, attachment_paths, args.to, msg_dt)
                assert smtp_conn is not None
                smtp_conn.send_message(msg)
                existing_ids.add(mid)
                sent += 1
                if fa["lot"] != 5 and (sent <= 5 or sent % 50 == 0 or fa["lot"] in (3, 4)):
                    print(
                        f"  [ENVOYÉ]  {msg_dt.strftime('%Y-%m-%d %H:%M')} | "
                        f"From: {fa['fournisseur_email']:<30} | {label} ({ttc_str})"
                    )
    finally:
        if smtp_conn is not None:
            smtp_conn.quit()

    print(
        f"\nRésumé : {sent} envoyé(s) | {skipped} déjà présent(s) ignoré(s) | "
        f"{missing_pdf} PDF manquant(s)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
