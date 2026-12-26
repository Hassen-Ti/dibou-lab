#!/usr/bin/env python3
"""
Importe les bons de commande (Lot 1 et/ou Lot 2) dans Odoo 20 Community depuis
facture_pdf/data/factures.db :
  1. Assure l'existence des 12 comptes de charge PCG (6 chiffres) et des
     13 articles/catégories de dépense (liés à leur compte comptable).
  2. Crée et confirme les bons de commande (purchase.order + purchase.order.line)
     avec numéro exact (BC-xxx-YYYY-NNNN), fournisseur, date, lignes, taux de TVA
     et ventilation analytique (BU du fournisseur).
  3. Vérifie que les totaux HT, TVA et TTC dans Odoo correspondent au centime
     près à ceux de factures.db.

Script idempotent (rejouable sans doublons), sans dépendance externe
(bibliothèque standard Python uniquement, lit odoo/.env).

Exemples :
  python seed_bons_commande.py --dry-run
  python seed_bons_commande.py --lot 1
  python seed_bons_commande.py --lot 2
  python seed_bons_commande.py              # Tous les lots (300 BC)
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
SQLITE_DB_PATH = DATA_DIR / "factures.db"

ANALYTIC_PLAN_NAME = "Business Units"


def load_dotenv(env_path: Path) -> None:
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
            "params": {"service": service, "method": method, "args": args},
            "id": self._req_id,
        }
        req = urllib.request.Request(
            self.endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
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
            "common", "authenticate", [self.db, self.username, self.password, {}]
        )
        if not uid:
            raise RuntimeError(
                f"Échec d'authentification sur '{self.db}' avec '{self.username}'."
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


def ensure_accounts_and_products(
    odoo: OdooJsonRpcClient,
    conn: sqlite3.Connection,
    dry_run: bool = False,
) -> dict[int, int]:
    """
    Assure les 12 comptes PCG (6 chiffres) et les 13 articles de dépense.
    Retourne {categorie_depense_id_sqlite: product_product_id_odoo}.
    """
    print("\n=== 1. Comptes de charge (12) & Catégories/Articles de dépense (13) ===")
    comptes = conn.execute(
        "SELECT id, numero, libelle FROM comptes_comptables ORDER BY id"
    ).fetchall()
    categories = conn.execute(
        "SELECT id, code, libelle, description, compte_comptable_id FROM categories_depense ORDER BY id"
    ).fetchall()

    account_map: dict[int, int] = {}
    acc_created = 0
    for c in comptes:
        code6 = str(c["numero"]).strip().ljust(6, "0")
        ids = odoo.execute_kw(
            "account.account", "search", [[("code", "=", code6)]], {"limit": 1}
        )
        if ids:
            account_map[c["id"]] = ids[0]
        else:
            if dry_run:
                account_map[c["id"]] = -1
                print(f"  [DRY-RUN] Création compte {code6} — {c['libelle']}")
            else:
                acc_id = odoo.execute_kw(
                    "account.account",
                    "create",
                    [
                        {
                            "code": code6,
                            "name": c["libelle"],
                            "account_type": "expense",
                        }
                    ],
                )
                account_map[c["id"]] = acc_id
                acc_created += 1
                print(f"  [CRÉÉ] Compte {code6} — {c['libelle']} (id={acc_id})")

    product_map: dict[int, int] = {}
    prod_created = 0
    for cat in categories:
        code = cat["code"].strip()
        name = cat["libelle"].strip()
        acc_id = account_map[cat["compte_comptable_id"]]

        tmpl_ids = odoo.execute_kw(
            "product.template",
            "search",
            [[("default_code", "=", code)]],
            {"limit": 1},
        )
        if tmpl_ids:
            tmpl_id = tmpl_ids[0]
            if not dry_run and acc_id > 0:
                odoo.execute_kw(
                    "product.template",
                    "write",
                    [[tmpl_id], {"property_account_expense_id": acc_id}],
                )
        else:
            if dry_run:
                product_map[cat["id"]] = -1
                print(f"  [DRY-RUN] Création article {code} — {name}")
                continue
            vals: dict[str, Any] = {
                "name": name,
                "default_code": code,
                "type": "service",
                "purchase_ok": True,
                "sale_ok": False,
                "description_purchase": cat["description"] or "",
            }
            if acc_id > 0:
                vals["property_account_expense_id"] = acc_id
            tmpl_id = odoo.execute_kw("product.template", "create", [vals])
            prod_created += 1
            print(f"  [CRÉÉ] Article {code:<22} — {name} (tmpl_id={tmpl_id})")

        prod_ids = odoo.execute_kw(
            "product.product",
            "search",
            [[("product_tmpl_id", "=", tmpl_id)]],
            {"limit": 1},
        )
        product_map[cat["id"]] = prod_ids[0]

    print(
        f"  [OK] Comptes prêts : {len(account_map)} (créés : {acc_created}) | "
        f"Articles prêts : {len(product_map)} (créés : {prod_created})"
    )
    return product_map


def load_odoo_lookups(odoo: OdooJsonRpcClient) -> tuple[dict[str, int], dict[str, int], dict[float, int]]:
    """Charge les tables de correspondance fournisseurs, BU analytiques et taxes achat."""
    # Fournisseurs par ref (F-001 .. F-040)
    partners = odoo.execute_kw(
        "res.partner",
        "search_read",
        [[("is_company", "=", True), ("ref", "like", "F-%")]],
        {"fields": ["id", "ref", "name"]},
    )
    supplier_by_ref = {p["ref"]: p["id"] for p in partners}

    # Comptes analytiques BU par code (SIEGE, IT, LOGISTIQUE, SITES, MARKETING)
    plan_ids = odoo.execute_kw(
        "account.analytic.plan",
        "search",
        [[("name", "=", ANALYTIC_PLAN_NAME)]],
        {"limit": 1},
    )
    analytic_by_code: dict[str, int] = {}
    if plan_ids:
        accs = odoo.execute_kw(
            "account.analytic.account",
            "search_read",
            [[("plan_id", "=", plan_ids[0])]],
            {"fields": ["id", "code", "name"]},
        )
        analytic_by_code = {a["code"]: a["id"] for a in accs if a.get("code")}

    # Taxes achat HT (5.5%, 10.0%, 20.0%) — privilégie '20% G', '10% G', '5.5% G'
    taxes = odoo.execute_kw(
        "account.tax",
        "search_read",
        [[("type_tax_use", "=", "purchase"), ("price_include", "=", False)]],
        {"fields": ["id", "name", "amount"]},
    )
    tax_by_rate: dict[float, int] = {}
    for target_rate, preferred_name in ((20.0, "20% G"), (10.0, "10% G"), (5.5, "5.5% G")):
        match = next(
            (t["id"] for t in taxes if t["name"] == preferred_name),
            next((t["id"] for t in taxes if abs(t["amount"] - target_rate) < 1e-6), None),
        )
        if match is None:
            raise RuntimeError(f"Taxe achat introuvable dans Odoo pour le taux {target_rate}%")
        tax_by_rate[target_rate] = match

    return supplier_by_ref, analytic_by_code, tax_by_rate


def seed_purchase_orders(
    odoo: OdooJsonRpcClient,
    conn: sqlite3.Connection,
    company_id: int,
    product_map: dict[int, int],
    supplier_by_ref: dict[str, int],
    analytic_by_code: dict[str, int],
    tax_by_rate: dict[float, int],
    lot_filter: int | None,
    limit: int | None,
    dry_run: bool = False,
) -> dict[str, Any]:
    sql = """
        SELECT
            bc.id,
            bc.numero,
            bc.fournisseur_id,
            bc.date_bc,
            bc.nature_operation,
            bc.total_ht,
            bc.total_tva,
            bc.total_ttc,
            bc.lot,
            f.raison_sociale AS fournisseur_nom,
            f.bu_code,
            f.bu_libelle,
            m.prenom || ' ' || m.nom AS manager_nom,
            m.poste AS manager_poste,
            m.email AS manager_email
        FROM bons_commande bc
        JOIN fournisseurs f ON bc.fournisseur_id = f.id
        LEFT JOIN managers m ON bc.manager_id = m.id
    """
    params: list[Any] = []
    if lot_filter is not None:
        sql += " WHERE bc.lot = ?"
        params.append(lot_filter)
    else:
        sql += " WHERE bc.lot <= 4"  # lot 5 : jeu de test jamais vu, seulement avec --lot 5
    sql += " ORDER BY bc.lot ASC, bc.date_bc ASC, bc.id ASC"
    if limit is not None:
        sql += " LIMIT ?"
        params.append(limit)

    bcs = conn.execute(sql, params).fetchall()
    print(f"\n=== 2. Bons de commande à traiter : {len(bcs)} ===")

    # Précharger les numéros déjà existants dans Odoo (idempotence rapide)
    existing_pos = odoo.execute_kw(
        "purchase.order",
        "search_read",
        [[("name", "like", "BC-%")]],
        {"fields": ["id", "name", "state", "amount_untaxed", "amount_tax", "amount_total"]},
    )
    existing_by_name = {po["name"]: po for po in existing_pos}

    stats: dict[str, Any] = {
        "total": len(bcs),
        "created": 0,
        "skipped": 0,
        "confirmed": 0,
        "mismatches": [],
    }

    for idx, bc in enumerate(bcs, start=1):
        numero = bc["numero"]
        ref_f = f"F-{bc['fournisseur_id']:03d}"
        partner_id = supplier_by_ref.get(ref_f)
        if not partner_id:
            raise RuntimeError(
                f"Fournisseur {ref_f} ({bc['fournisseur_nom']}) introuvable dans Odoo. "
                "Lance d'abord seed_referentiels.py --only suppliers."
            )

        if numero in existing_by_name:
            po_info = existing_by_name[numero]
            stats["skipped"] += 1
            if not dry_run and po_info["state"] in ("draft", "sent"):
                odoo.execute_kw("purchase.order", "button_confirm", [[po_info["id"]]])
                stats["confirmed"] += 1
            check_totals(bc, po_info, stats["mismatches"])
            continue

        lignes = conn.execute(
            """
            SELECT designation, quantite, unite, prix_unitaire_ht, taux_tva,
                   montant_ht, ordre, categorie_depense_id
            FROM lignes_bon_commande
            WHERE bon_commande_id = ?
            ORDER BY ordre ASC, id ASC
            """,
            (bc["id"],),
        ).fetchall()

        bu_acc_id = analytic_by_code.get(bc["bu_code"] or "")
        analytic_dist = {str(bu_acc_id): 100} if bu_acc_id else False
        date_str = f"{bc['date_bc']} 09:00:00"

        order_lines = []
        for lig in lignes:
            prod_id = product_map[lig["categorie_depense_id"]]
            tax_id = tax_by_rate[round(float(lig["taux_tva"]), 2)]
            unite = (lig["unite"] or "").strip()
            line_name = (
                f"{lig['designation']} ({unite})"
                if unite and unite not in ("u",)
                else lig["designation"]
            )
            line_vals: dict[str, Any] = {
                "product_id": prod_id,
                "name": line_name,
                "product_qty": float(lig["quantite"]),
                "price_unit": float(lig["prix_unitaire_ht"]),
                "tax_ids": [(6, 0, [tax_id])],
                "date_planned": date_str,
            }
            if analytic_dist:
                line_vals["analytic_distribution"] = analytic_dist
            order_lines.append((0, 0, line_vals))

        note_html = (
            f"<p>Nature : {bc['nature_operation']}<br/>"
            f"Manager acheteur : {bc['manager_nom'] or '—'} ({bc['manager_poste'] or '—'}) — "
            f"{bc['manager_email'] or ''}<br/>"
            f"BU : {bc['bu_code'] or '—'} ({bc['bu_libelle'] or '—'})</p>"
        )

        if dry_run:
            if idx <= 10 or idx == len(bcs):
                print(
                    f"  [DRY-RUN] {numero} | {bc['date_bc']} | "
                    f"{bc['fournisseur_nom']:<22} | {len(lignes)} lignes | TTC={bc['total_ttc']:.2f} €"
                )
            elif idx == 11:
                print(f"  ... ({len(bcs) - 11} autres BC) ...")
            continue

        po_id = odoo.execute_kw(
            "purchase.order",
            "create",
            [
                {
                    "name": numero,
                    "partner_id": partner_id,
                    "company_id": company_id,
                    "date_order": date_str,
                    "date_planned": date_str,
                    "note": note_html,
                    "order_line": order_lines,
                }
            ],
        )
        odoo.execute_kw("purchase.order", "button_confirm", [[po_id]])
        stats["created"] += 1
        stats["confirmed"] += 1

        po_read = odoo.execute_kw(
            "purchase.order",
            "read",
            [[po_id], ["name", "state", "amount_untaxed", "amount_tax", "amount_total"]],
        )[0]
        check_totals(bc, po_read, stats["mismatches"])

        if idx % 25 == 0 or idx == len(bcs):
            print(f"  ... {idx}/{len(bcs)} BC traités (dernier : {numero}, TTC={po_read['amount_total']:.2f} €)")

    return stats


def check_totals(
    bc: sqlite3.Row, po_read: dict[str, Any], mismatches: list[dict[str, Any]]
) -> None:
    ht_diff = round(float(po_read["amount_untaxed"]) - float(bc["total_ht"]), 2)
    tva_diff = round(float(po_read["amount_tax"]) - float(bc["total_tva"]), 2)
    ttc_diff = round(float(po_read["amount_total"]) - float(bc["total_ttc"]), 2)
    if abs(ht_diff) > 0.001 or abs(tva_diff) > 0.001 or abs(ttc_diff) > 0.001:
        mismatches.append(
            {
                "numero": bc["numero"],
                "sqlite": (bc["total_ht"], bc["total_tva"], bc["total_ttc"]),
                "odoo": (
                    po_read["amount_untaxed"],
                    po_read["amount_tax"],
                    po_read["amount_total"],
                ),
                "diff": (ht_diff, tva_diff, ttc_diff),
            }
        )


def parse_args() -> argparse.Namespace:
    load_dotenv(ENV_PATH)
    parser = argparse.ArgumentParser(
        description="Importe et confirme les bons de commande (Lot 1 / Lot 2) dans Odoo 20."
    )
    parser.add_argument("--url", default=os.getenv("ODOO_URL", "http://localhost:8069"))
    parser.add_argument("--db", default=os.getenv("ODOO_DB", "smart_token"))
    parser.add_argument("--user", default=os.getenv("ODOO_USER", "admin"))
    parser.add_argument("--password", default=os.getenv("ODOO_PASSWORD"))
    parser.add_argument(
        "--lot",
        type=int,
        choices=(1, 2, 3, 4, 5),
        default=None,
        help="Limiter l'import à un lot. Par défaut : lots 1 à 4 (lot 5 = run final seulement).",
    )
    parser.add_argument("--limit", type=int, default=None, help="Limiter le nombre de BC (test).")
    parser.add_argument("--dry-run", action="store_true", help="Simulation sans écriture.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not args.password:
        print(f"Mot de passe manquant (ODOO_PASSWORD dans {ENV_PATH}).", file=sys.stderr)
        return 1
    if not SQLITE_DB_PATH.exists():
        print(f"Base SQLite introuvable : {SQLITE_DB_PATH}", file=sys.stderr)
        return 1

    odoo = OdooJsonRpcClient(args.url, args.db, args.user, args.password)
    uid = odoo.authenticate()
    print(f"Connecté à {args.url} (base='{args.db}', uid={uid})")

    company_id = odoo.execute_kw(
        "res.company", "search", [[]], {"limit": 1, "order": "id asc"}
    )[0]

    conn = sqlite3.connect(SQLITE_DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        product_map = ensure_accounts_and_products(odoo, conn, dry_run=args.dry_run)
        supplier_by_ref, analytic_by_code, tax_by_rate = load_odoo_lookups(odoo)
        print(
            f"Référentiels Odoo chargés : {len(supplier_by_ref)} fournisseurs, "
            f"{len(analytic_by_code)} BU, {len(tax_by_rate)} taux TVA achat."
        )
        stats = seed_purchase_orders(
            odoo=odoo,
            conn=conn,
            company_id=company_id,
            product_map=product_map,
            supplier_by_ref=supplier_by_ref,
            analytic_by_code=analytic_by_code,
            tax_by_rate=tax_by_rate,
            lot_filter=args.lot,
            limit=args.limit,
            dry_run=args.dry_run,
        )
    finally:
        conn.close()

    print("\n=== Résumé ===")
    print(
        f"BC traités : {stats['total']} | créés & confirmés : {stats['created']} | "
        f"déjà existants : {stats['skipped']} | écarts de totaux : {len(stats['mismatches'])}"
    )
    if stats["mismatches"]:
        print("Écarts détectés (premiers 10) :")
        for m in stats["mismatches"][:10]:
            print(f"  - {m['numero']} : SQLite={m['sqlite']} vs Odoo={m['odoo']} (diff={m['diff']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
