#!/usr/bin/env python3
"""
Crée (ou met à jour de façon idempotente) l'utilisateur Odoo `dibou_agent` avec :
  - base.group_user (utilisateur interne)
  - account.group_account_invoice (Facturation : créer, modifier, annuler brouillon, comptabiliser)
  - purchase.group_purchase_user (Achats : lecture des bons de commande)

Génère également une clé API Odoo 20 (scope='rpc') pour `dibou_agent`, la stocke dans
`odoo/.env` sous `DIBOU_ODOO_API_KEY` (ainsi que `DIBOU_ODOO_USER` et `DIBOU_ODOO_PASSWORD`)
et valide l'authentification sur l'endpoint moderne `/json/2/`.

Usage :
  python odoo/scripts/seed_dibou_agent.py
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


ROOT_DIR = Path(__file__).resolve().parents[2]
ENV_PATH = ROOT_DIR / "odoo" / ".env"


def load_dotenv(env_path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not env_path.exists():
        return values
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            values[key] = value
            if key not in os.environ:
                os.environ[key] = value
    return values


def upsert_dotenv(env_path: Path, updates: dict[str, str]) -> None:
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    remaining = dict(updates)
    new_lines: list[str] = []
    for raw in lines:
        stripped = raw.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in remaining:
                new_lines.append(f"{key}={remaining.pop(key)}")
                continue
        new_lines.append(raw)
    if remaining:
        if new_lines and new_lines[-1].strip():
            new_lines.append("")
        for key, value in remaining.items():
            new_lines.append(f"{key}={value}")
    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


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
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        if "error" in body:
            err = body["error"]
            detail = (err.get("data") or {}).get("message") or err.get("message") or str(err)
            raise RuntimeError(f"Erreur Odoo JSON-RPC : {detail}")
        return body.get("result")

    def authenticate(self) -> int:
        uid = self._call("common", "authenticate", [self.db, self.username, self.password, {}])
        if not uid:
            raise RuntimeError(f"Auth échouée sur {self.db} ({self.username})")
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


def test_json2_key(url: str, db: str, api_key: str, expected_login: str) -> bool:
    if not api_key:
        return False
    endpoint = f"{url.rstrip('/')}/json/2/res.users/search_read"
    payload = json.dumps(
        {"domain": [["login", "=", expected_login]], "fields": ["id", "login"], "limit": 1}
    ).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "X-Odoo-Database": db,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            rows = json.loads(resp.read().decode("utf-8"))
        return bool(rows) and rows[0].get("login") == expected_login
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError):
        return False


def generate_api_key_via_docker(container: str, db: str, login: str) -> str:
    py_code = (
        "import datetime\n"
        f"user = env['res.users'].sudo().search([('login', '=', {login!r})], limit=1)\n"
        "assert user, 'User not found'\n"
        "env.cr.execute(\"DELETE FROM res_users_apikeys WHERE user_id = %s AND name = 'dibou_agent_rpc'\", (user.id,))\n"
        "exp = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) + datetime.timedelta(days=89)\n"
        "key = env['res.users.apikeys'].with_user(user)._generate('rpc', 'dibou_agent_rpc', exp)\n"
        "env.cr.commit()\n"
        "print('DIBOU_KEY:' + key)\n"
    )
    proc = subprocess.run(
        ["docker", "exec", "-i", container, "odoo", "shell", "-d", db, "--no-http"],
        input=py_code,
        text=True,
        capture_output=True,
        check=False,
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Échec génération clé API Odoo via {container} (code {proc.returncode}): "
            f"{proc.stderr.strip() or proc.stdout.strip()}"
        )
    for line in proc.stdout.splitlines():
        if line.startswith("DIBOU_KEY:"):
            return line.split("DIBOU_KEY:", 1)[1].strip()
    raise RuntimeError(f"Clé API absente de la sortie odoo shell : {proc.stdout[-500:]}")


def main() -> int:
    env_vals = load_dotenv(ENV_PATH)
    parser = argparse.ArgumentParser(description="Crée l'utilisateur Odoo dibou_agent et sa clé API.")
    parser.add_argument("--url", default=os.getenv("ODOO_URL", "http://127.0.0.1:8069"))
    parser.add_argument("--db", default=os.getenv("ODOO_DB", "smart_token"))
    parser.add_argument("--admin-user", default=os.getenv("ODOO_USER", "admin"))
    parser.add_argument("--admin-password", default=os.getenv("ODOO_PASSWORD"))
    parser.add_argument("--container", default="odoo20-web")
    args = parser.parse_args()

    if not args.admin_password:
        print(f"Mot de passe admin manquant dans {ENV_PATH}.", file=sys.stderr)
        return 1

    dibou_login = env_vals.get("DIBOU_ODOO_USER") or "dibou_agent"
    dibou_password = env_vals.get("DIBOU_ODOO_PASSWORD") or f"dibou-{secrets.token_hex(12)}"
    existing_api_key = env_vals.get("DIBOU_ODOO_API_KEY", "")

    odoo = OdooJsonRpcClient(args.url, args.db, args.admin_user, args.admin_password)
    odoo.authenticate()

    company_id = odoo.kw("res.company", "search", [[]], {"limit": 1, "order": "id asc"})[0]
    grp_user = odoo.xmlid("base.group_user")
    grp_invoice = odoo.xmlid("account.group_account_invoice")
    grp_purchase = odoo.xmlid("purchase.group_purchase_user")
    target_groups = [grp_user, grp_invoice, grp_purchase]

    existing = odoo.kw(
        "res.users",
        "search",
        [[("login", "=", dibou_login)]],
        {"limit": 1, "context": {"active_test": False}},
    )
    user_vals = {
        "name": "Dibou Agent",
        "login": dibou_login,
        "email": "factures@smarttoken.fr",
        "password": dibou_password,
        "lang": "fr_FR",
        "company_id": company_id,
        "company_ids": [(6, 0, [company_id])],
        "group_ids": [(6, 0, target_groups)],
        "active": True,
    }

    if existing:
        uid = int(existing[0])
        odoo.kw("res.users", "write", [[uid], user_vals])
        action = "MAJ"
    else:
        uid = int(odoo.kw("res.users", "create", [user_vals]))
        action = "CRÉÉ"

    rec = odoo.kw("res.users", "read", [[uid], ["login", "group_ids", "all_group_ids"]])[0]
    all_groups = set(rec.get("all_group_ids") or [])
    for required_name, gid in [
        ("base.group_user", grp_user),
        ("account.group_account_invoice", grp_invoice),
        ("purchase.group_purchase_user", grp_purchase),
    ]:
        if gid not in all_groups:
            raise RuntimeError(f"Groupe manquant après écriture : {required_name} (id={gid})")

    if test_json2_key(args.url, args.db, existing_api_key, dibou_login):
        api_key = existing_api_key
        key_status = "existante valide"
    else:
        api_key = generate_api_key_via_docker(args.container, args.db, dibou_login)
        if not test_json2_key(args.url, args.db, api_key, dibou_login):
            raise RuntimeError("La clé API générée ne s'authentifie pas sur /json/2/.")
        key_status = "générée et validée"

    upsert_dotenv(
        ENV_PATH,
        {
            "DIBOU_ODOO_USER": dibou_login,
            "DIBOU_ODOO_PASSWORD": dibou_password,
            "DIBOU_ODOO_API_KEY": api_key,
        },
    )

    count = odoo.kw("res.users", "search_count", [[("login", "=", dibou_login)]])
    print(f"[{action}] Utilisateur {dibou_login} (uid={uid}, occurrences={count})")
    print(f"Groupes : base.group_user={grp_user}, account.group_account_invoice={grp_invoice}, purchase.group_purchase_user={grp_purchase}")
    print(f"Clé API /json/2/ : {key_status} (enregistrée dans odoo/.env)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
