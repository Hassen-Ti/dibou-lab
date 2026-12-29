#!/usr/bin/env python3
"""Crée (ou met à jour) le compte Odoo qui valide les pièces depuis Slack, et sa clé API.

Droit Facturation seul, pas de mot de passe : ce compte n'ouvre pas l'interface web.
La clé, valable 89 jours, va dans `odoo/.env` (`VALIDEUR_ODOO_API_KEY`) et n'est jamais affichée.

Usage : python odoo/scripts/seed_valideur.py
"""

from __future__ import annotations

import os
import subprocess
import sys

from seed_dibou_agent import ENV_PATH, load_dotenv, test_json2_key, upsert_dotenv

LOGIN = "valideur_slack"


def creer_valideur(base: str) -> str:
    code = (
        "import datetime\n"
        f"login = {LOGIN!r}\n"
        "Users = env['res.users'].sudo().with_context(active_test=False, no_reset_password=True)\n"
        "groupes = env.ref('base.group_user') | env.ref('account.group_account_invoice')\n"
        "user = Users.search([('login', '=', login)], limit=1)\n"
        "vals = {'name': 'Équipe (via Slack)', 'group_ids': [(6, 0, groupes.ids)], 'active': True}\n"
        "user.write(vals) if user else None\n"
        "user = user or Users.create({**vals, 'login': login})\n"
        "env.cr.execute(\"DELETE FROM res_users_apikeys WHERE user_id = %s AND name = 'valideur_rpc'\", (user.id,))\n"
        "fin = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) + datetime.timedelta(days=89)\n"
        "cle = env['res.users.apikeys'].with_user(user)._generate('rpc', 'valideur_rpc', fin)\n"
        "env.cr.commit()\n"
        "print('CLE_VALIDEUR:' + cle)\n"
    )
    proc = subprocess.run(
        ["docker", "exec", "-i", "odoo20-web", "odoo", "shell", "-d", base, "--no-http"],
        input=code, text=True, encoding="utf-8", capture_output=True, check=False, timeout=120,
    )
    for ligne in proc.stdout.splitlines():
        if "CLE_VALIDEUR:" in ligne:
            return ligne.split("CLE_VALIDEUR:", 1)[1].strip()
    raise RuntimeError(f"Compte valideur non créé (code {proc.returncode}) : {proc.stderr[-800:]}")


def main() -> int:
    env = load_dotenv(ENV_PATH)
    base = os.getenv("ODOO_DB", "smart_token")
    url = os.getenv("ODOO_URL", "http://127.0.0.1:8069")
    if test_json2_key(url, base, env.get("VALIDEUR_ODOO_API_KEY", ""), LOGIN):
        print(f"{LOGIN} : clé existante valide.")
        return 0
    cle = creer_valideur(base)
    if not test_json2_key(url, base, cle, LOGIN):
        print("La clé créée ne s'authentifie pas.", file=sys.stderr)
        return 1
    upsert_dotenv(ENV_PATH, {"VALIDEUR_ODOO_USER": LOGIN, "VALIDEUR_ODOO_API_KEY": cle})
    print(f"{LOGIN} prêt sur {base}, clé enregistrée dans odoo/.env.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
