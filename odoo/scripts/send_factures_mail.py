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

  # Envoyer toutes les factures (200) :
  python send_factures_mail.py --all

  # Forcer une date précise au lieu de la date d'émission :
  python send_factures_mail.py --facture FA-001-2024-0001 --date 2026-12-01
"""

from __future__ import annotations

import argparse
import os
import smtplib
import sqlite3
import sys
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


def load_factures(
    sqlite_path: Path,
    factures_filter: list[str] | None,
    limit: int | None,
    offset: int,
) -> list[dict[str, Any]]:
    conn = sqlite3.connect(sqlite_path)
    conn.row_factory = sqlite3.Row
    try:
        base_sql = """
            SELECT
                fa.id,
                fa.numero,
                fa.date_emission,
                fa.date_echeance,
                fa.total_ht,
                fa.total_tva,
                fa.total_ttc,
                bc.numero AS bc_numero,
                f.raison_sociale AS fournisseur_nom,
                f.email AS fournisseur_email
            FROM factures fa
            JOIN fournisseurs f ON fa.fournisseur_id = f.id
            LEFT JOIN bons_commande bc ON fa.bon_commande_id = bc.id
        """
        params: list[Any] = []
        if factures_filter:
            placeholders = ",".join("?" for _ in factures_filter)
            base_sql += f" WHERE fa.numero IN ({placeholders})"
            params.extend(factures_filter)

        base_sql += " ORDER BY fa.date_emission ASC, fa.id ASC"

        if limit is not None:
            base_sql += " LIMIT ? OFFSET ?"
            params.extend([limit, offset])
        elif offset > 0:
            base_sql += " LIMIT -1 OFFSET ?"
            params.append(offset)

        rows = conn.execute(base_sql, params).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def build_email(
    facture: dict[str, Any],
    pdf_path: Path,
    recipient: str,
    msg_dt: datetime,
) -> EmailMessage:
    numero = facture["numero"]
    fournisseur = facture["fournisseur_nom"]
    fournisseur_email = facture["fournisseur_email"]
    bc_numero = facture.get("bc_numero") or "—"
    date_em_fr = format_fr_date(facture["date_emission"])
    date_ech_fr = format_fr_date(facture["date_echeance"])
    total_ttc = f"{facture['total_ttc']:.2f}".replace(".", ",")

    msg = EmailMessage()
    msg["From"] = formataddr((fournisseur, fournisseur_email))
    msg["To"] = recipient
    msg["Subject"] = f"Facture {numero} — {fournisseur}"
    msg["Date"] = format_datetime(msg_dt)
    msg["Message-ID"] = f"<{numero.lower()}@{fournisseur_email.split('@')[-1]}>"

    body = (
        f"Bonjour,\n\n"
        f"Veuillez trouver ci-joint notre facture n° {numero} du {date_em_fr}, "
        f"relative au bon de commande {bc_numero}.\n\n"
        f"- Montant TTC : {total_ttc} €\n"
        f"- Date d'échéance : {date_ech_fr}\n\n"
        f"Nous restons à votre disposition pour toute question.\n\n"
        f"Cordialement,\n"
        f"Service Comptabilité — {fournisseur}\n"
        f"{fournisseur_email}\n"
    )
    msg.set_content(body, charset="utf-8")

    pdf_bytes = pdf_path.read_bytes()
    msg.add_attachment(
        pdf_bytes,
        maintype="application",
        subtype="pdf",
        filename=pdf_path.name,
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
        help="Envoyer toutes les factures de la base.",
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

    if not args.factures and args.limit is None and not args.all:
        print(
            "Précise quelles factures envoyer : --facture FA-..., --limit N, ou --all.",
            file=sys.stderr,
        )
        return 1

    if not SQLITE_DB_PATH.exists():
        print(f"Base SQLite introuvable : {SQLITE_DB_PATH}", file=sys.stderr)
        return 1

    factures = load_factures(SQLITE_DB_PATH, args.factures, args.limit, args.offset)
    if not factures:
        print("Aucune facture trouvée pour ces critères.")
        return 0

    print(
        f"Factures sélectionnées : {len(factures)} | Destinataire : {args.to} | "
        f"SMTP : {args.smtp_host}:{args.smtp_port}"
    )
    if args.dry_run:
        print("Mode --dry-run actif : aucun mail ne sera envoyé.")

    sent = 0
    missing_pdf = 0

    smtp_conn: smtplib.SMTP | None = None
    try:
        if not args.dry_run:
            smtp_conn = smtplib.SMTP(args.smtp_host, args.smtp_port, timeout=15)

        for fa in factures:
            numero = fa["numero"]
            pdf_path = FACTURES_PDF_DIR / f"{numero}.pdf"
            if not pdf_path.exists():
                print(f"  [ABSENT] PDF introuvable : {pdf_path}")
                missing_pdf += 1
                continue

            msg_dt = build_message_datetime(
                fa["id"], fa["date_emission"], args.date_mode, args.custom_date
            )
            if args.dry_run:
                print(
                    f"  [DRY-RUN] {msg_dt.strftime('%Y-%m-%d %H:%M')} | "
                    f"From: {fa['fournisseur_email']:<30} | {numero} ({fa['total_ttc']:.2f} €)"
                )
            else:
                msg = build_email(fa, pdf_path, args.to, msg_dt)
                assert smtp_conn is not None
                smtp_conn.send_message(msg)
                sent += 1
                print(
                    f"  [ENVOYÉ]  {msg_dt.strftime('%Y-%m-%d %H:%M')} | "
                    f"From: {fa['fournisseur_email']:<30} | {numero} ({fa['total_ttc']:.2f} €)"
                )
    finally:
        if smtp_conn is not None:
            smtp_conn.quit()

    print(f"\nRésumé : {sent} envoyé(s) | {missing_pdf} PDF manquant(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
