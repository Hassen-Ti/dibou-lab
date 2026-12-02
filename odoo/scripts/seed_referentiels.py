#!/usr/bin/env python3
"""
Initialise les référentiels métier dans Odoo 20 Community pour
"What is a Smart Token SAS" :
  1. Plan analytique "Business Units" + les 5 comptes analytiques (BU)
     depuis facture_pdf/data/mapping_fournisseurs_bu.json
  2. Les 40 fournisseurs (+ comptes bancaires IBAN/BIC)
     depuis facture_pdf/data/factures.db

Script idempotent (rejouable sans créer de doublons), sans dépendance externe
(bibliothèque standard Python uniquement).

Usage :
  python seed_referentiels.py              # Exécution réelle
  python seed_referentiels.py --dry-run    # Aperçu sans écriture dans Odoo
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


ROOT_DIR = Path(__file__).resolve().parents[2]
ENV_PATH = ROOT_DIR / "odoo" / ".env"
DATA_DIR = ROOT_DIR / "facture_pdf" / "data"
BU_JSON_PATH = DATA_DIR / "mapping_fournisseurs_bu.json"
SQLITE_DB_PATH = DATA_DIR / "factures.db"

ANALYTIC_PLAN_NAME = "Business Units"


def load_dotenv(env_path: Path) -> None:
    """Charge un fichier .env simple dans os.environ sans écraser les variables existantes."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


class OdooJsonRpcClient:
    """Client JSON-RPC minimal pour Odoo 20."""

    def __init__(self, url: str, db: str, username: str, password: str) -> None:
        self.endpoint = f"{url.rstrip('/')}/jsonrpc"
        self.db = db
        self.username = username
        self.password = password
        self._req_id = 0
        self.uid: int | None = None

    def _call(self, service: str, method: str, args: list[Any]) -> Any:
        self._req_id += 1
        payload = {
            "jsonrpc": "2.0",
            "method": "call",
            "params": {
                "service": service,
                "method": method,
                "args": args,
            },
            "id": self._req_id,
        }
        req = urllib.request.Request(
            self.endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.URLError as exc:
            raise RuntimeError(
                f"Impossible de joindre Odoo sur {self.endpoint} : {exc}"
            ) from exc

        if "error" in body:
            err = body["error"]
            data = err.get("data") or {}
            detail = data.get("message") or err.get("message") or str(err)
            raise RuntimeError(f"Erreur Odoo JSON-RPC : {detail}")
        return body.get("result")

    def authenticate(self) -> int:
        uid = self._call(
            "common",
            "authenticate",
            [self.db, self.username, self.password, {}],
        )
        if not uid:
            raise RuntimeError(
                f"Échec d'authentification sur '{self.db}' avec l'utilisateur '{self.username}'."
            )
        self.uid = int(uid)
        return self.uid

    def execute_kw(
        self,
        model: str,
        method: str,
        args: list[Any],
        kwargs: dict[str, Any] | None = None,
    ) -> Any:
        if self.uid is None:
            self.authenticate()
        return self._call(
            "object",
            "execute_kw",
            [self.db, self.uid, self.password, model, method, args, kwargs or {}],
        )


def load_business_units(json_path: Path) -> list[dict[str, Any]]:
    with json_path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    return data["business_units"]


def load_suppliers(sqlite_path: Path) -> list[dict[str, Any]]:
    conn = sqlite3.connect(sqlite_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT
                id,
                raison_sociale,
                forme_juridique,
                capital,
                adresse,
                code_postal,
                ville,
                siren,
                siret,
                rcs,
                tva_intracommunautaire,
                iban,
                bic,
                email,
                bu_code,
                bu_libelle
            FROM fournisseurs
            ORDER BY id
            """
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def seed_business_units(
    odoo: OdooJsonRpcClient,
    company_id: int,
    business_units: list[dict[str, Any]],
    dry_run: bool = False,
) -> dict[str, int]:
    """Crée le plan analytique 'Business Units' et les 5 comptes analytiques."""
    print("\n=== 1. Plan analytique & Business Units ===")
    stats = {"plan_created": 0, "bu_created": 0, "bu_updated": 0}

    plan_ids = odoo.execute_kw(
        "account.analytic.plan",
        "search",
        [[("name", "=", ANALYTIC_PLAN_NAME)]],
        {"limit": 1},
    )
    if plan_ids:
        plan_id = plan_ids[0]
        print(f"  [OK] Plan analytique existant : '{ANALYTIC_PLAN_NAME}' (id={plan_id})")
    else:
        if dry_run:
            plan_id = -1
            print(f"  [DRY-RUN] Création du plan analytique '{ANALYTIC_PLAN_NAME}'")
        else:
            plan_id = odoo.execute_kw(
                "account.analytic.plan",
                "create",
                [{"name": ANALYTIC_PLAN_NAME, "default_applicability": "optional"}],
            )
            stats["plan_created"] += 1
            print(f"  [CRÉÉ] Plan analytique '{ANALYTIC_PLAN_NAME}' (id={plan_id})")

    for bu in business_units:
        code = bu["code"].strip()
        name = bu["libelle"].strip()

        existing_ids: list[int] = []
        if plan_id > 0:
            existing_ids = odoo.execute_kw(
                "account.analytic.account",
                "search",
                [[("plan_id", "=", plan_id), "|", ("code", "=", code), ("name", "=", name)]],
                {"limit": 1},
            )

        vals = {
            "name": name,
            "code": code,
            "plan_id": plan_id,
            "company_id": company_id,
        }

        if existing_ids:
            acc_id = existing_ids[0]
            if dry_run:
                print(f"  [DRY-RUN] Mise à jour BU {code} — {name} (id={acc_id})")
            else:
                odoo.execute_kw(
                    "account.analytic.account",
                    "write",
                    [[acc_id], {"name": name, "code": code}],
                )
                stats["bu_updated"] += 1
                print(f"  [MAJ]  BU {code:<10} — {name} (id={acc_id})")
        else:
            if dry_run:
                print(f"  [DRY-RUN] Création BU {code} — {name}")
            else:
                acc_id = odoo.execute_kw("account.analytic.account", "create", [vals])
                stats["bu_created"] += 1
                print(f"  [CRÉÉ] BU {code:<10} — {name} (id={acc_id})")

    return stats


def seed_suppliers(
    odoo: OdooJsonRpcClient,
    company_id: int,
    france_id: int,
    suppliers: list[dict[str, Any]],
    dry_run: bool = False,
) -> dict[str, int]:
    """Crée ou met à jour les 40 fournisseurs et leurs coordonnées bancaires (IBAN/BIC)."""
    print(f"\n=== 2. Fournisseurs ({len(suppliers)}) ===")
    stats = {
        "created": 0,
        "updated": 0,
        "banks_created": 0,
        "banks_existing": 0,
    }

    for sup in suppliers:
        ref = f"F-{sup['id']:03d}"
        name = sup["raison_sociale"].strip()
        vat = (sup.get("tva_intracommunautaire") or "").strip()
        siret = (sup.get("siret") or "").strip()
        iban = (sup.get("iban") or "").strip()
        bic = (sup.get("bic") or "").strip()

        # Recherche idempotente : TVA > référence interne (F-xxx) > nom exact (société)
        existing_ids: list[int] = []
        if vat:
            existing_ids = odoo.execute_kw(
                "res.partner",
                "search",
                [[("vat", "=", vat), ("is_company", "=", True)]],
                {"limit": 1},
            )
        if not existing_ids:
            existing_ids = odoo.execute_kw(
                "res.partner",
                "search",
                [[("ref", "=", ref), ("is_company", "=", True)]],
                {"limit": 1},
            )
        if not existing_ids:
            existing_ids = odoo.execute_kw(
                "res.partner",
                "search",
                [[("name", "=", name), ("is_company", "=", True)]],
                {"limit": 1},
            )

        capital = sup.get("capital")
        capital_str = f"{capital:,.0f} €".replace(",", " ") if capital else ""
        note_lines = [
            f"Forme juridique : {sup.get('forme_juridique') or ''}"
            + (f" — Capital : {capital_str}" if capital_str else ""),
            f"RCS : {sup.get('rcs') or ''}",
            f"SIREN : {sup.get('siren') or ''} — SIRET : {siret}",
            f"BU de rattachement : {sup.get('bu_code') or ''} ({sup.get('bu_libelle') or ''})",
        ]

        partner_vals: dict[str, Any] = {
            "name": name,
            "ref": ref,
            "is_company": True,
            "street": (sup.get("adresse") or "").strip(),
            "zip": (sup.get("code_postal") or "").strip(),
            "city": (sup.get("ville") or "").strip(),
            "country_id": france_id,
            "lang": "fr_FR",
            "email": (sup.get("email") or "").strip(),
            "vat": vat or False,
            "l10n_fr_siret": siret or False,
            "comment": "\n".join(note_lines),
        }

        if existing_ids:
            partner_id = existing_ids[0]
            if dry_run:
                print(f"  [DRY-RUN] Mise à jour {ref} {name} (id={partner_id})")
            else:
                current = odoo.execute_kw(
                    "res.partner",
                    "read",
                    [[partner_id], ["supplier_rank"]],
                )[0]
                if (current.get("supplier_rank") or 0) < 1:
                    partner_vals["supplier_rank"] = 1
                odoo.execute_kw("res.partner", "write", [[partner_id], partner_vals])
                stats["updated"] += 1
                print(f"  [MAJ]  {ref} {name:<25} (id={partner_id})")
        else:
            partner_vals["supplier_rank"] = 1
            if dry_run:
                partner_id = -1
                print(f"  [DRY-RUN] Création    {ref} {name} | TVA={vat} | BU={sup.get('bu_code')}")
            else:
                partner_id = odoo.execute_kw("res.partner", "create", [partner_vals])
                stats["created"] += 1
                print(f"  [CRÉÉ] {ref} {name:<25} (id={partner_id})")

        # Coordonnées bancaires (IBAN / BIC) dans res.partner.bank (schéma Odoo 20)
        if iban:
            if dry_run and partner_id < 0:
                continue
            sanitized = "".join(iban.split()).upper()
            bank_ids = odoo.execute_kw(
                "res.partner.bank",
                "search",
                [
                    [
                        ("partner_id", "=", partner_id),
                        "|",
                        ("sanitized_account_number", "=", sanitized),
                        ("account_number", "=", iban),
                    ]
                ],
                {"limit": 1},
            )
            if bank_ids:
                stats["banks_existing"] += 1
            else:
                if dry_run:
                    print(f"    [DRY-RUN] Ajout IBAN {iban} (BIC={bic})")
                else:
                    bank_vals: dict[str, Any] = {
                        "partner_id": partner_id,
                        "company_id": company_id,
                        "account_number": iban,
                    }
                    if bic:
                        bank_vals["bank_bic"] = bic
                    odoo.execute_kw("res.partner.bank", "create", [bank_vals])
                    stats["banks_created"] += 1

    return stats


def parse_args() -> argparse.Namespace:
    load_dotenv(ENV_PATH)
    parser = argparse.ArgumentParser(
        description="Importe les 5 Business Units et les 40 fournisseurs dans Odoo 20."
    )
    parser.add_argument(
        "--url",
        default=os.getenv("ODOO_URL", "http://localhost:8069"),
        help="URL de l'instance Odoo (défaut: ODOO_URL ou http://localhost:8069)",
    )
    parser.add_argument(
        "--db",
        default=os.getenv("ODOO_DB", "smart_token"),
        help="Nom de la base Odoo (défaut: ODOO_DB ou smart_token)",
    )
    parser.add_argument(
        "--user",
        default=os.getenv("ODOO_USER", "admin"),
        help="Identifiant Odoo (défaut: ODOO_USER ou admin)",
    )
    parser.add_argument(
        "--password",
        default=os.getenv("ODOO_PASSWORD"),
        help="Mot de passe ou clé API Odoo (lu depuis ODOO_PASSWORD dans odoo/.env)",
    )
    parser.add_argument(
        "--only",
        choices=("all", "bu", "suppliers"),
        default="all",
        help="Limite l'import aux BU ('bu'), aux fournisseurs ('suppliers') ou tout ('all').",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simule l'exécution sans rien écrire dans Odoo.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    if not args.password:
        print(
            f"Mot de passe Odoo manquant : définis ODOO_PASSWORD dans {ENV_PATH} ou passe --password.",
            file=sys.stderr,
        )
        return 1

    run_bu = args.only in ("all", "bu")
    run_suppliers = args.only in ("all", "suppliers")

    if run_bu and not BU_JSON_PATH.exists():
        print(f"Fichier introuvable : {BU_JSON_PATH}", file=sys.stderr)
        return 1
    if run_suppliers and not SQLITE_DB_PATH.exists():
        print(f"Base SQLite introuvable : {SQLITE_DB_PATH}", file=sys.stderr)
        return 1

    business_units = load_business_units(BU_JSON_PATH) if run_bu else []
    suppliers = load_suppliers(SQLITE_DB_PATH) if run_suppliers else []

    odoo = OdooJsonRpcClient(args.url, args.db, args.user, args.password)
    uid = odoo.authenticate()
    print(f"Connecté à {args.url} (base='{args.db}', uid={uid})")
    if args.dry_run:
        print("Mode --dry-run actif : aucune écriture ne sera effectuée.")

    company_ids = odoo.execute_kw(
        "res.company", "search", [[]], {"limit": 1, "order": "id asc"}
    )
    if not company_ids:
        raise RuntimeError("Aucune société trouvée dans Odoo.")
    company_id = company_ids[0]

    bu_stats = None
    sup_stats = None

    if run_bu:
        bu_stats = seed_business_units(
            odoo, company_id, business_units, dry_run=args.dry_run
        )

    if run_suppliers:
        france_ids = odoo.execute_kw(
            "res.country", "search", [[("code", "=", "FR")]], {"limit": 1}
        )
        if not france_ids:
            raise RuntimeError("Pays France (FR) introuvable dans Odoo.")
        france_id = france_ids[0]
        sup_stats = seed_suppliers(
            odoo, company_id, france_id, suppliers, dry_run=args.dry_run
        )

    print("\n=== Résumé ===")
    if bu_stats is not None:
        print(
            f"Plan analytique créé : {bu_stats['plan_created']} | "
            f"BU créées : {bu_stats['bu_created']} | BU mises à jour : {bu_stats['bu_updated']}"
        )
    if sup_stats is not None:
        print(
            f"Fournisseurs créés : {sup_stats['created']} | "
            f"mis à jour : {sup_stats['updated']} | "
            f"IBAN créés : {sup_stats['banks_created']} (déjà présents : {sup_stats['banks_existing']})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
