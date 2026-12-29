#!/usr/bin/env python3
"""
Crée les 10 managers acheteurs de facture_pdf/data/factures.db comme utilisateurs
Odoo 20 (droits Achats uniquement, AUCUN droit Facturation/Comptabilité), puis
assigne le champ Acheteur (user_id) sur les 336 bons de commande existants.

Script idempotent, sans dépendance externe (lit odoo/.env).

Usage :
  python seed_managers.py              # Exécution réelle
  python seed_managers.py --dry-run    # Aperçu sans écriture
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path

from seed_bons_commande import OdooJsonRpcClient, load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[2]
ENV_PATH = ROOT_DIR / "odoo" / ".env"
SQLITE_DB_PATH = ROOT_DIR / "facture_pdf" / "data" / "factures.db"

# Rattachement BU logique par manager (cohérent avec persona_entreprise.md)
MANAGER_BU_BY_EMAIL: dict[str, str] = {
    "camille.durand@smarttoken.fr": "SIEGE",
    "alexandre.martin@smarttoken.fr": "IT",
    "sophie.leroy@smarttoken.fr": "LOGISTIQUE",
    "julien.petit@smarttoken.fr": "IT",
    "lea.moreau@smarttoken.fr": "SIEGE",
    "hugo.roux@smarttoken.fr": "IT",
    "ines.garcia@smarttoken.fr": "SIEGE",
    "noah.blanc@smarttoken.fr": "MARKETING",
    "zoe.faure@smarttoken.fr": "SITES",
    "milo.chevalier@smarttoken.fr": "IT",
}


def resolve_xmlid(odoo: OdooJsonRpcClient, xmlid: str) -> int:
    module, name = xmlid.split(".", 1)
    rows = odoo.execute_kw(
        "ir.model.data",
        "search_read",
        [[("module", "=", module), ("name", "=", name)]],
        {"fields": ["res_id"], "limit": 1},
    )
    if not rows:
        raise RuntimeError(f"XML ID introuvable dans Odoo : {xmlid}")
    return int(rows[0]["res_id"])


def main() -> int:
    load_dotenv(ENV_PATH)
    parser = argparse.ArgumentParser(
        description="Crée les 10 managers dans Odoo (droits Achats uniquement) et les relie aux BC."
    )
    parser.add_argument("--url", default=os.getenv("ODOO_URL", "http://localhost:8069"))
    parser.add_argument("--db", default=os.getenv("ODOO_DB", "smart_token"))
    parser.add_argument("--user", default=os.getenv("ODOO_USER", "admin"))
    parser.add_argument("--password", default=os.getenv("ODOO_PASSWORD"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not args.password:
        print(f"Mot de passe manquant (ODOO_PASSWORD dans {ENV_PATH}).", file=sys.stderr)
        return 1

    odoo = OdooJsonRpcClient(args.url, args.db, args.user, args.password)
    uid = odoo.authenticate()
    print(f"Connecté à {args.url} (base='{args.db}', uid={uid})")

    company_id = odoo.execute_kw(
        "res.company", "search", [[]], {"limit": 1, "order": "id asc"}
    )[0]

    grp_user = resolve_xmlid(odoo, "base.group_user")
    grp_purchase_user = resolve_xmlid(odoo, "purchase.group_purchase_user")
    grp_purchase_manager = resolve_xmlid(odoo, "purchase.group_purchase_manager")
    forbidden_account_groups = {
        resolve_xmlid(odoo, "account.group_account_invoice"),
        resolve_xmlid(odoo, "account.group_account_user"),
        resolve_xmlid(odoo, "account.group_account_manager"),
    }

    conn = sqlite3.connect(SQLITE_DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        managers = conn.execute(
            "SELECT id, prenom, nom, poste, email, telephone FROM managers ORDER BY id"
        ).fetchall()

        print(f"\n=== 1. Création / mise à jour des {len(managers)} managers ===")
        user_by_manager_id: dict[int, int] = {}
        created = 0
        updated = 0

        for m in managers:
            full_name = f"{m['prenom']} {m['nom']}".strip()
            email = m["email"].strip().lower()
            poste = m["poste"].strip()
            phone = (m["telephone"] or "").strip()
            bu = MANAGER_BU_BY_EMAIL.get(email, "SIEGE")

            # Directrice des Achats -> purchase manager, autres -> purchase user
            purchase_grp = (
                grp_purchase_manager
                if "Achats" in poste
                else grp_purchase_user
            )
            target_groups = [grp_user, purchase_grp]

            existing = odoo.execute_kw(
                "res.users",
                "search",
                [[("login", "=", email)]],
                {"limit": 1, "context": {"active_test": False}},
            )

            user_vals = {
                "name": full_name,
                "login": email,
                "email": email,
                "lang": "fr_FR",
                "company_id": company_id,
                "company_ids": [(6, 0, [company_id])],
                "group_ids": [(6, 0, target_groups)],
                "active": True,
            }

            if existing:
                u_id = existing[0]
                if args.dry_run:
                    print(f"  [DRY-RUN] MAJ  {full_name:<22} ({poste} | BU={bu})")
                else:
                    odoo.execute_kw("res.users", "write", [[u_id], user_vals])
                    updated += 1
                    print(f"  [MAJ]  {full_name:<22} | {poste:<22} | BU={bu:<10} (uid={u_id})")
            else:
                if args.dry_run:
                    u_id = -1
                    print(f"  [DRY-RUN] CRÉÉ {full_name:<22} ({poste} | BU={bu})")
                else:
                    u_id = odoo.execute_kw("res.users", "create", [user_vals])
                    created += 1
                    print(f"  [CRÉÉ] {full_name:<22} | {poste:<22} | BU={bu:<10} (uid={u_id})")

            user_by_manager_id[m["id"]] = u_id

            if not args.dry_run and u_id > 0:
                u_rec = odoo.execute_kw(
                    "res.users",
                    "read",
                    [[u_id], ["partner_id", "all_group_ids"]],
                )[0]
                partner_id = u_rec["partner_id"][0]
                odoo.execute_kw(
                    "res.partner",
                    "write",
                    [
                        [partner_id],
                        {
                            "function": poste,
                            "phone": phone,
                            "email": email,
                            "comment": f"Manager acheteur — {poste} — BU : {bu}",
                        },
                    ],
                )
                # Vérification sécurité : aucun droit Facturation/Compta
                leaked = forbidden_account_groups.intersection(set(u_rec["all_group_ids"]))
                if leaked:
                    raise RuntimeError(
                        f"ALERTE DROITS : {full_name} a des groupes Facturation/Compta : {leaked}"
                    )

        # 2. Lier chaque BC existant dans Odoo à son manager acheteur (user_id)
        print("\n=== 2. Rattachement des managers aux bons de commande ===")
        bc_rows = conn.execute(
            "SELECT numero, manager_id FROM bons_commande ORDER BY id"
        ).fetchall()
        bc_manager = {r["numero"]: r["manager_id"] for r in bc_rows}

        pos = odoo.execute_kw(
            "purchase.order",
            "search_read",
            [[("name", "like", "BC-%")]],
            {"fields": ["id", "name", "user_id"]},
        )

        # Grouper les écritures par user_id pour mettre à jour en 10 appels seulement
        po_ids_by_uid: dict[int, list[int]] = {}
        already_ok = 0
        for po in pos:
            m_id = bc_manager.get(po["name"])
            if not m_id:
                continue
            target_uid = user_by_manager_id.get(m_id)
            if not target_uid or target_uid < 0:
                continue
            current_uid = po["user_id"][0] if po.get("user_id") else None
            if current_uid == target_uid:
                already_ok += 1
            else:
                po_ids_by_uid.setdefault(target_uid, []).append(po["id"])

        po_updated = 0
        for target_uid, ids in po_ids_by_uid.items():
            if not args.dry_run:
                odoo.execute_kw("purchase.order", "write", [ids, {"user_id": target_uid}])
            po_updated += len(ids)

        print(f"  BC mis à jour : {po_updated} | déjà affectés : {already_ok}")
    finally:
        conn.close()

    print("\n=== Résumé ===")
    print(
        f"Managers créés : {created} | mis à jour : {updated} | "
        f"droits Facturation/Compta : 0 (vérifié) | BC rattachés : {po_updated}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
