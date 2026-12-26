#!/usr/bin/env python3
"""
Script de contrôle complet de l'environnement dibou-lab (ticket #15).
Vérifie :
  1. Odoo : société, SIREN/TVA, devise EUR, langue fr_FR, plan comptable FR, analytique
  2. Référentiels : 5 BU analytiques, 40 fournisseurs + 40 IBAN/BIC, 12 comptes PCG, 13 articles
  3. Managers : 10 utilisateurs, droits Achats uniquement (0 droit Facturation/Compta)
  4. Bons de commande : 300 BC confirmés, totaux HT/TVA/TTC égaux à factures.db au centime,
     rattachés aux bons managers
  5. Factures dans Odoo : 0 facture (en état initial env-v0.1), ou contrôle de cohérence
     (facture sans BC, écriture déséquilibrée) si des factures existent
  6. Mailpit : 300 mails correspondant aux 300 factures PDF (1 pièce jointe chacun, dates OK)

Retourne le code de sortie 0 si tout est conforme, 1 sinon.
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
BU_JSON_PATH = DATA_DIR / "mapping_fournisseurs_bu.json"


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


class OdooClient:
    def __init__(self, url: str, db: str, user: str, password: str) -> None:
        self.endpoint = f"{url.rstrip('/')}/jsonrpc"
        self.db = db
        self.user = user
        self.password = password
        self._id = 0
        self.uid: int | None = None

    def _call(self, service: str, method: str, args: list[Any]) -> Any:
        self._id += 1
        payload = {
            "jsonrpc": "2.0",
            "method": "call",
            "params": {"service": service, "method": method, "args": args},
            "id": self._id,
        }
        req = urllib.request.Request(
            self.endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        if "error" in body:
            err = body["error"]
            detail = (err.get("data") or {}).get("message") or err.get("message") or str(err)
            raise RuntimeError(detail)
        return body.get("result")

    def authenticate(self) -> int:
        uid = self._call("common", "authenticate", [self.db, self.user, self.password, {}])
        if not uid:
            raise RuntimeError(f"Auth échouée sur {self.db} ({self.user})")
        self.uid = int(uid)
        return self.uid

    def kw(
        self, model: str, method: str, args: list[Any], kwargs: dict[str, Any] | None = None
    ) -> Any:
        if self.uid is None:
            self.authenticate()
        return self._call(
            "object",
            "execute_kw",
            [self.db, self.uid, self.password, model, method, args, kwargs or {}],
        )

    def xmlid(self, xmlid: str) -> int:
        module, name = xmlid.split(".", 1)
        rows = self.kw(
            "ir.model.data",
            "search_read",
            [[("module", "=", module), ("name", "=", name)]],
            {"fields": ["res_id"], "limit": 1},
        )
        if not rows:
            raise RuntimeError(f"XML ID introuvable : {xmlid}")
        return int(rows[0]["res_id"])


def table_presente(conn: sqlite3.Connection, nom: str) -> bool:
    sql = "SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?"
    return conn.execute(sql, (nom,)).fetchone() is not None


def bons_commande_attendus(
    conn: sqlite3.Connection, noms_odoo: set[str]
) -> tuple[list[sqlite3.Row], bool]:
    """BC des lots 1 à 4, plus tout le lot 5 dès qu'un seul de ses BC est dans Odoo."""
    lignes = conn.execute(
        "SELECT numero, manager_id, total_ht, total_tva, total_ttc, lot FROM bons_commande ORDER BY id"
    ).fetchall()
    lot5_charge = any(r["lot"] == 5 and r["numero"] in noms_odoo for r in lignes)
    return [r for r in lignes if r["lot"] <= 4 or lot5_charge], lot5_charge


def mails_attendus_lot(conn: sqlite3.Connection, lot: int) -> dict[str, int]:
    """Message-ID -> nombre de pièces jointes, pour un lot de mails (4 ou 5)."""
    if not table_presente(conn, f"lot{lot}_mails"):
        return {}
    lignes = conn.execute(
        f"""
        SELECT m.message_id,
               (SELECT COUNT(*) FROM lot{lot}_pieces p WHERE p.piege_id = m.piege_id) AS n_pj
        FROM lot{lot}_mails m
        """
    )
    return {r["message_id"].strip().strip("<>").lower(): int(r["n_pj"]) for r in lignes}


def mails_attendus(conn: sqlite3.Connection) -> dict[str, int]:
    """Message-ID -> nombre de pièces jointes, pour les lots 1 à 4."""
    attendus = {
        f"{r['numero'].strip().lower()}@{r['email'].split('@')[-1].strip().lower()}": 1
        for r in conn.execute(
            "SELECT fa.numero, f.email FROM factures fa JOIN fournisseurs f ON fa.fournisseur_id = f.id"
        )
    }
    if table_presente(conn, "pieges_factures"):
        for r in conn.execute("SELECT message_id FROM pieges_factures"):
            attendus[r["message_id"].strip().strip("<>").lower()] = 1
    return {**attendus, **mails_attendus_lot(conn, 4)}


def main() -> int:
    load_dotenv(ENV_PATH)
    parser = argparse.ArgumentParser(description="Contrôle complet de l'environnement dibou-lab.")
    parser.add_argument("--url", default=os.getenv("ODOO_URL", "http://127.0.0.1:8069"))
    parser.add_argument("--db", default=os.getenv("ODOO_DB", "smart_token"))
    parser.add_argument("--user", default=os.getenv("ODOO_USER", "admin"))
    parser.add_argument("--password", default=os.getenv("ODOO_PASSWORD"))
    parser.add_argument("--mailpit-url", default=os.getenv("MAILPIT_API_URL", "http://127.0.0.1:8025"))
    parser.add_argument(
        "--allow-bills",
        action="store_true",
        help="Autorise la présence de factures dans Odoo (ex. après passage de Dibou).",
    )
    args = parser.parse_args()

    errors: list[str] = []

    def check(label: str, ok: bool, detail: str = "") -> None:
        tag = "OK" if ok else "ERREUR"
        suffix = f" — {detail}" if detail else ""
        print(f"  [{tag:<6}] {label}{suffix}")
        if not ok:
            errors.append(f"{label}{suffix}")

    if not args.password:
        print(f"Mot de passe Odoo manquant (ODOO_PASSWORD dans {ENV_PATH}).", file=sys.stderr)
        return 1

    print("=== Contrôle de l'environnement dibou-lab ===")

    # 1. Connexion Odoo & Société
    odoo = OdooClient(args.url, args.db, args.user, args.password)
    try:
        uid = odoo.authenticate()
        check("Connexion Odoo JSON-RPC", True, f"uid={uid}")
    except Exception as exc:
        check("Connexion Odoo JSON-RPC", False, str(exc))
        return 1

    comp = odoo.kw(
        "res.company",
        "search_read",
        [[]],
        {
            "fields": [
                "name",
                "street",
                "zip",
                "city",
                "country_id",
                "currency_id",
                "vat",
                "l10n_fr_siren",
                "chart_template",
            ],
            "limit": 1,
            "order": "id asc",
        },
    )[0]
    check("Société nom", comp["name"] == "What is a Smart Token SAS", comp["name"])
    check(
        "Adresse",
        comp["street"] == "120 avenue Tony Garnier"
        and comp["zip"] == "69007"
        and comp["city"] == "Lyon",
        f"{comp['street']}, {comp['zip']} {comp['city']}",
    )
    check("Devise EUR", comp["currency_id"][1] == "EUR", comp["currency_id"][1])
    check("TVA intracom", comp["vat"] == "FR68104332184", str(comp["vat"]))
    check("SIREN", comp["l10n_fr_siren"] == "104332184", str(comp["l10n_fr_siren"]))
    check("Plan comptable français", str(comp["chart_template"]).startswith("fr"), str(comp["chart_template"]))

    # Modules & analytique
    mods = odoo.kw(
        "ir.module.module",
        "search_read",
        [[("name", "in", ["account", "purchase", "l10n_fr", "analytic"])]],
        {"fields": ["name", "state"]},
    )
    mod_states = {m["name"]: m["state"] for m in mods}
    check(
        "Modules installés (account, purchase, l10n_fr, analytic)",
        all(mod_states.get(m) == "installed" for m in ("account", "purchase", "l10n_fr", "analytic")),
        str(mod_states),
    )

    grp_analytic = odoo.xmlid("analytic.group_analytic_accounting")
    admin_rec = odoo.kw("res.users", "read", [[uid], ["lang", "all_group_ids"]])[0]
    check("Langue admin fr_FR", admin_rec["lang"] == "fr_FR", str(admin_rec["lang"]))
    check("Comptabilité analytique activée", grp_analytic in admin_rec["all_group_ids"])

    # 2. Plan analytique & 5 BU
    bu_data = json.loads(BU_JSON_PATH.read_text(encoding="utf-8"))["business_units"]
    expected_bu_codes = {b["code"] for b in bu_data}
    plan_ids = odoo.kw("account.analytic.plan", "search", [[("name", "=", "Business Units")]])
    check("Plan analytique 'Business Units'", len(plan_ids) == 1)
    bu_accs = (
        odoo.kw(
            "account.analytic.account",
            "search_read",
            [[("plan_id", "=", plan_ids[0])]],
            {"fields": ["code", "name"]},
        )
        if plan_ids
        else []
    )
    found_bu_codes = {a["code"] for a in bu_accs}
    check(
        "5 Business Units créées",
        len(bu_accs) == len(expected_bu_codes) and found_bu_codes == expected_bu_codes,
        f"{len(bu_accs)} trouvées ({sorted(found_bu_codes)})",
    )

    # 3. Fournisseurs & IBAN/BIC
    conn = sqlite3.connect(SQLITE_DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        n_sup_db = conn.execute("SELECT COUNT(*) FROM fournisseurs").fetchone()[0]
        suppliers = odoo.kw(
            "res.partner",
            "search_read",
            [[("is_company", "=", True), ("ref", "like", "F-%")]],
            {"fields": ["id", "ref", "name", "vat", "l10n_fr_siret", "bank_ids"]},
        )
        check("40 fournisseurs dans Odoo", len(suppliers) == n_sup_db, f"{len(suppliers)}/{n_sup_db}")
        missing_siret_vat = [s["ref"] for s in suppliers if not s.get("vat") or not s.get("l10n_fr_siret")]
        check("TVA & SIRET renseignés sur tous les fournisseurs", len(missing_siret_vat) == 0, f"manquants={len(missing_siret_vat)}")

        banks = odoo.kw(
            "res.partner.bank",
            "search_read",
            [[("partner_id", "in", [s["id"] for s in suppliers])]],
            {"fields": ["partner_id", "account_number", "bank_bic"]},
        )
        missing_bic = [b for b in banks if not b.get("bank_bic") or not b.get("account_number")]
        check(
            "40 comptes bancaires IBAN + BIC",
            len(banks) == n_sup_db and len(missing_bic) == 0,
            f"{len(banks)}/{n_sup_db}, sans BIC/IBAN={len(missing_bic)}",
        )

        # 4. Comptes de charge (12) & articles/catégories (13)
        comptes_db = conn.execute("SELECT numero FROM comptes_comptables").fetchall()
        expected_acc_codes = {str(r["numero"]).ljust(6, "0") for r in comptes_db}
        found_accs = odoo.kw(
            "account.account",
            "search_read",
            [[("code", "in", list(expected_acc_codes))]],
            {"fields": ["code"]},
        )
        check(
            "12 comptes de charge PCG",
            len(found_accs) == len(expected_acc_codes),
            f"{len(found_accs)}/{len(expected_acc_codes)}",
        )

        cats_db = conn.execute("SELECT code FROM categories_depense").fetchall()
        expected_cat_codes = {r["code"] for r in cats_db}
        prods = odoo.kw(
            "product.template",
            "search_read",
            [[("default_code", "in", list(expected_cat_codes))]],
            {"fields": ["default_code", "property_account_expense_id"]},
        )
        unlinked_prods = [p["default_code"] for p in prods if not p.get("property_account_expense_id")]
        check(
            "13 catégories/articles reliés à leur compte",
            len(prods) == len(expected_cat_codes) and len(unlinked_prods) == 0,
            f"{len(prods)}/{len(expected_cat_codes)}, sans compte={len(unlinked_prods)}",
        )

        # 5. 10 Managers (droits Achats uniquement, 0 droit Facturation/Compta)
        mgrs_db = conn.execute("SELECT id, email FROM managers ORDER BY id").fetchall()
        mgr_emails = [r["email"].strip().lower() for r in mgrs_db]
        mgr_users = odoo.kw(
            "res.users",
            "search_read",
            [[("login", "in", mgr_emails)]],
            {"fields": ["id", "login", "name", "all_group_ids"]},
        )
        forbidden = {
            odoo.xmlid("account.group_account_invoice"),
            odoo.xmlid("account.group_account_user"),
            odoo.xmlid("account.group_account_manager"),
        }
        grp_purchase_user = odoo.xmlid("purchase.group_purchase_user")
        mgr_with_acc = [u["login"] for u in mgr_users if forbidden.intersection(set(u["all_group_ids"]))]
        mgr_without_po = [u["login"] for u in mgr_users if grp_purchase_user not in u["all_group_ids"]]
        check(
            "10 managers utilisateurs (Achats OK, 0 droit Facturation)",
            len(mgr_users) == len(mgr_emails) and not mgr_with_acc and not mgr_without_po,
            f"{len(mgr_users)}/{len(mgr_emails)}, avec compta={len(mgr_with_acc)}, sans achats={len(mgr_without_po)}",
        )
        uid_by_email = {u["login"]: u["id"] for u in mgr_users}
        expected_uid_by_mgr_id = {r["id"]: uid_by_email.get(r["email"].strip().lower()) for r in mgrs_db}

        # 6. 300 Bons de commande (totaux au centime + confirmés + managers)
        pos = odoo.kw(
            "purchase.order",
            "search_read",
            [[("name", "like", "BC-%")]],
            {"fields": ["name", "state", "user_id", "amount_untaxed", "amount_tax", "amount_total"]},
        )
        po_by_name = {p["name"]: p for p in pos}
        bcs_db, lot5_dans_odoo = bons_commande_attendus(conn, set(po_by_name))
        check(f"{len(bcs_db)} bons de commande dans Odoo", len(pos) == len(bcs_db), f"{len(pos)}/{len(bcs_db)}")

        not_confirmed = [p["name"] for p in pos if p["state"] != "purchase"]
        check("Tous les BC confirmés (state=purchase)", len(not_confirmed) == 0, f"non confirmés={len(not_confirmed)}")

        total_mismatches = []
        wrong_buyer = []
        for bc in bcs_db:
            po = po_by_name.get(bc["numero"])
            if not po:
                total_mismatches.append(bc["numero"])
                continue
            if (
                abs(float(po["amount_untaxed"]) - float(bc["total_ht"])) > 0.001
                or abs(float(po["amount_tax"]) - float(bc["total_tva"])) > 0.001
                or abs(float(po["amount_total"]) - float(bc["total_ttc"])) > 0.001
            ):
                total_mismatches.append(bc["numero"])
            po_uid = po["user_id"][0] if po.get("user_id") else None
            if po_uid != expected_uid_by_mgr_id.get(bc["manager_id"]):
                wrong_buyer.append(bc["numero"])

        check("Totaux BC HT/TVA/TTC identiques à SQLite au centime", len(total_mismatches) == 0, f"écarts={len(total_mismatches)}")
        check("Acheteur (manager) correct sur tous les BC", len(wrong_buyer) == 0, f"écarts={len(wrong_buyer)}")

        # 7. Factures fournisseurs, lien BC réel (purchase_line_id), 0 paiement & équilibre comptable
        bills = odoo.kw(
            "account.move",
            "search_read",
            [[("move_type", "in", ("in_invoice", "in_refund"))]],
            {"fields": ["id", "name", "move_type", "ref", "state", "invoice_line_ids"]},
        )
        if not args.allow_bills:
            check("0 facture fournisseur dans Odoo (saisie réservée à Dibou)", len(bills) == 0, f"trouvées={len(bills)}")
        else:
            # Construit depuis SQLite l'ensemble des références attendues avec/sans BC
            refs_avec_bc = {
                str(r["numero"]).strip().upper()
                for r in conn.execute("SELECT numero FROM factures").fetchall()
                if r["numero"]
            }
            refs_pieges_sans_bc: set[str] = set()
            has_lot3_tbl = (
                conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='pieges_factures'"
                ).fetchone()
                is not None
            )
            if has_lot3_tbl:
                for r in conn.execute(
                    "SELECT numero_imprime, bc_numero_lie, bc_lot3_numero FROM pieges_factures"
                ).fetchall():
                    num = str(r["numero_imprime"] or "").strip().upper()
                    if not num:
                        continue
                    if r["bc_numero_lie"] or r["bc_lot3_numero"]:
                        refs_avec_bc.add(num)
                    else:
                        refs_pieges_sans_bc.add(num)
            for lot in (4, 5):
                if not table_presente(conn, f"lot{lot}_pieces"):
                    continue
                for r in conn.execute(
                    f"""
                    SELECT numero_imprime, bc_numero_imprime, bc_lot{lot}_numero AS bc_lot
                    FROM lot{lot}_pieces
                    WHERE type_document IN ('facture', 'rectificative')
                    """
                ).fetchall():
                    num = str(r["numero_imprime"] or "").strip().upper()
                    if not num:
                        continue
                    if r["bc_lot"] or r["bc_numero_imprime"]:
                        refs_avec_bc.add(num)
                    else:
                        refs_pieges_sans_bc.add(num)

            invoices = [b for b in bills if b.get("move_type") == "in_invoice"]
            avoirs = [b for b in bills if b.get("move_type") == "in_refund"]
            invoice_ids = [b["id"] for b in invoices]
            invoice_ids_avec_bc: set[int] = set()
            if invoice_ids:
                inv_lines = odoo.kw(
                    "account.move.line",
                    "search_read",
                    [
                        [
                            ("move_id", "in", invoice_ids),
                            ("display_type", "in", (False, "product")),
                            ("purchase_line_id", "!=", False),
                        ]
                    ],
                    {"fields": ["move_id", "purchase_line_id"]},
                )
                for ln in inv_lines:
                    mid_val = ln.get("move_id")
                    if isinstance(mid_val, list) and mid_val:
                        invoice_ids_avec_bc.add(int(mid_val[0]))

            manquant_lien_bc = [
                f"{b.get('ref') or b.get('name')} (id={b['id']})"
                for b in invoices
                if b.get("state") == "posted"
                and str(b.get("ref") or "").strip().upper() in refs_avec_bc
                and b["id"] not in invoice_ids_avec_bc
            ]
            pieges_sans_bc_count = sum(
                1
                for b in invoices
                if b["id"] not in invoice_ids_avec_bc
                and str(b.get("ref") or "").strip().upper() in refs_pieges_sans_bc
            )
            autres_sans_bc_count = sum(
                1
                for b in invoices
                if b.get("state") != "cancel"
                and b["id"] not in invoice_ids_avec_bc
                and str(b.get("ref") or "").strip().upper() not in refs_pieges_sans_bc
            )
            nb_posted = sum(1 for b in bills if b.get("state") == "posted")
            nb_draft = sum(1 for b in bills if b.get("state") == "draft")
            nb_cancel = sum(1 for b in bills if b.get("state") == "cancel")
            check(
                "Factures et avoirs fournisseurs saisis par Dibou",
                True,
                (
                    f"factures={len(invoices)}, avoirs={len(avoirs)}, posted={nb_posted}, "
                    f"draft={nb_draft}, cancel={nb_cancel}, "
                    f"avec_purchase_line_id={len(invoice_ids_avec_bc)}, "
                    f"pieges_sans_bc={pieges_sans_bc_count}, autres_sans_bc={autres_sans_bc_count}"
                ),
            )
            check(
                "Lien BC effectif (purchase_line_id) sur factures comptabilisées attendues avec BC",
                len(manquant_lien_bc) == 0,
                f"manquants={len(manquant_lien_bc)}"
                + (f" ({', '.join(manquant_lien_bc[:5])})" if manquant_lien_bc else ""),
            )

        nb_paiements = odoo.kw("account.payment", "search_count", [[]])
        check("0 paiement dans Odoo (règle zéro paiement)", nb_paiements == 0, f"paiements={nb_paiements}")

        # Contrôle d'équilibre comptable global sur les écritures comptabilisées
        posted_lines = odoo.kw(
            "account.move.line",
            "search_read",
            [[("parent_state", "=", "posted")]],
            {"fields": ["debit", "credit"]},
        )
        balance = round(sum(l["debit"] - l["credit"] for l in posted_lines), 2)
        check("Comptabilité équilibrée (débit = crédit)", abs(balance) < 0.01, f"solde={balance:.2f} €")

        # 8. Mailpit (lots 1 à 4, et lot 5 s'il a été envoyé)
        attendus_lots_1_4 = mails_attendus(conn)
        attendus_lot_5 = mails_attendus_lot(conn, 5)
    finally:
        conn.close()

    try:
        with urllib.request.urlopen(f"{args.mailpit_url.rstrip('/')}/api/v1/messages?limit=5000", timeout=15) as resp:
            mp_data = json.loads(resp.read().decode("utf-8"))
        all_mp_msgs = mp_data.get("messages") or []
        # Séparer les mails sortants envoyés par Dibou (factures@smarttoken.fr)
        outgoing_dibou = [
            m
            for m in all_mp_msgs
            if ((m.get("From") or {}).get("Address") or "").strip().lower() == "factures@smarttoken.fr"
        ]
        mp_msgs = [m for m in all_mp_msgs if m not in outgoing_dibou]
        mp_mids = {(m.get("MessageID") or "").strip().strip("<>").lower() for m in mp_msgs}
        lot5_envoye = bool(mp_mids & attendus_lot_5.keys())
        expected_attachments = {**attendus_lots_1_4, **(attendus_lot_5 if lot5_envoye else {})}
        expected_mids = set(expected_attachments)
        check(
            "Lot 5 : bons de commande et mails chargés ensemble, ou pas du tout",
            lot5_envoye == lot5_dans_odoo,
            f"BC={'oui' if lot5_dans_odoo else 'non'}, mails={'oui' if lot5_envoye else 'non'}",
        )
        bad_attachments = [
            m["Subject"]
            for m in mp_msgs
            if (m.get("Attachments") or 0) != expected_attachments.get(
                (m.get("MessageID") or "").strip().strip("<>").lower(), 1
            )
        ]
        missing_mails = expected_mids - mp_mids
        extra_mails = mp_mids - expected_mids
        check(
            f"Mailpit : {len(expected_mids)} mails entrants présents, sans doublon",
            len(mp_msgs) == len(expected_mids) and not missing_mails and not extra_mails,
            f"entrants={len(mp_msgs)}/{len(expected_mids)}, sortants_dibou={len(outgoing_dibou)}, manquants={len(missing_mails)}, en trop={len(extra_mails)}",
        )
        check("Mailpit : pièces jointes conformes à la base (0, 1 ou 2 PDF)", len(bad_attachments) == 0, f"écarts={len(bad_attachments)}")
    except urllib.error.URLError as exc:
        check("Connexion API Mailpit", False, str(exc))

    print("\n=== Bilan ===")
    if errors:
        print(f"ÉCHEC : {len(errors)} anomalie(s) détectée(s).")
        return 1
    print("SUCCÈS : tous les contrôles de l'environnement dibou-lab sont au vert.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
