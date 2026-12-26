#!/usr/bin/env python3
"""
Commande unique idempotente qui construit ou vérifie toute l'entreprise fictive
dibou-lab (ticket #16) :
  1. Vérifie/crée odoo/.env, puis odoo/config/odoo.conf avec les mots de passe de .env
  2. Lance Docker Compose (PostgreSQL 16.16, Odoo 20, Mailpit) et attend la disponibilité
  3. Initialise la base Odoo 'smart_token' (FR, EUR, PCG français, Facturation,
     Achats, Analytique, société What is a Smart Token SAS) si elle n'existe pas encore
  4. Exécute dans l'ordre les scripts idempotents :
       - seed_referentiels.py    (5 BU + 40 fournisseurs + 40 IBAN/BIC)
       - seed_bons_commande.py   (12 comptes PCG + 13 articles + 300 BC confirmés)
       - seed_managers.py        (10 managers sans droit Facturation + lien 300 BC)
       - send_factures_mail.py   (300 factures PDF dans Mailpit sans doublons)
  5. Lance check_env.py pour certifier l'état final.

Deux exécutions successives produisent exactement le même état.

Usage :
  python odoo/scripts/setup_env.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


SCRIPTS_DIR = Path(__file__).resolve().parent
ODOO_DIR = SCRIPTS_DIR.parent
ROOT_DIR = ODOO_DIR.parent
ENV_PATH = ODOO_DIR / ".env"
ENV_EXAMPLE_PATH = ODOO_DIR / ".env.example"
CONF_PATH = ODOO_DIR / "config" / "odoo.conf"
CONF_EXAMPLE_PATH = ODOO_DIR / "config" / "odoo.conf.example"


def load_dotenv(env_path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not env_path.exists():
        return values
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        values[k.strip()] = v.strip().strip('"').strip("'")
    return values


# Clés de odoo.conf dont la valeur vient de .env : un mot de passe ne s'écrit qu'à un endroit.
CONF_DEPUIS_ENV = {
    "admin_passwd": "ODOO_MASTER_PASSWORD",
    "db_user": "POSTGRES_USER",
    "db_password": "POSTGRES_PASSWORD",
}


def rendre_conf(modele: str, env_vals: dict[str, str]) -> str:
    """Remplit le modèle odoo.conf avec les valeurs de .env."""
    lignes = []
    for ligne in modele.splitlines():
        cle = ligne.split("=", 1)[0].strip()
        variable = CONF_DEPUIS_ENV.get(cle)
        if variable and "=" in ligne:
            if not env_vals.get(variable):
                raise ValueError(f"{variable} manquant ou vide dans {ENV_PATH}")
            ligne = f"{cle} = {env_vals[variable]}"
        lignes.append(ligne)
    return "\n".join(lignes) + "\n"


def ecarts_conf(conf: str, env_vals: dict[str, str]) -> list[str]:
    """Clés de odoo.conf différentes de .env (sans jamais afficher de valeur)."""
    ecarts = []
    for ligne in conf.splitlines():
        if "=" not in ligne:
            continue
        cle, valeur = (part.strip() for part in ligne.split("=", 1))
        variable = CONF_DEPUIS_ENV.get(cle)
        # Odoo peut avoir remplacé le mot de passe maître par son empreinte : non comparable.
        if variable and not valeur.startswith("$pbkdf2") and valeur != env_vals.get(variable, ""):
            ecarts.append(cle)
    return ecarts


def run(cmd: list[str], cwd: Path | None = None, input_text: str | None = None) -> None:
    print(f"$ {' '.join(cmd)}")
    subprocess.run(cmd, cwd=cwd, input=input_text, text=True, check=True)


def wait_http(url: str, timeout: int = 90) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=5) as resp:
                if resp.status < 500:
                    return
        except urllib.error.HTTPError as exc:
            if exc.code < 500:
                return
        except Exception:
            pass
        time.sleep(2)
    raise RuntimeError(f"Service injoignable après {timeout}s : {url}")


def db_exists(pg_user: str, db_name: str) -> bool:
    res = subprocess.run(
        [
            "docker",
            "exec",
            "odoo20-db",
            "psql",
            "-U",
            pg_user,
            "-d",
            "postgres",
            "-tAc",
            f"SELECT 1 FROM pg_database WHERE datname = '{db_name}'",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip() == "1"


def bootstrap_odoo_database(
    odoo_url: str,
    db_name: str,
    admin_user: str,
    admin_password: str,
    master_password: str,
) -> None:
    print(f"\n=== Initialisation de la base Odoo '{db_name}' ===")
    form = urllib.parse.urlencode(
        {
            "master_pwd": master_password,
            "name": db_name,
            "login": admin_user,
            "password": admin_password,
            "lang": "fr_FR",
            "country_code": "fr",
            "phone": "",
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{odoo_url.rstrip('/')}/web/database/create",
        data=form,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180):
        pass

    print("Installation des modules Facturation, Localisation France et Achats...")
    run(
        [
            "docker",
            "exec",
            "odoo20-web",
            "odoo",
            "-c",
            "/etc/odoo/odoo.conf",
            "-d",
            db_name,
            "-i",
            "account,l10n_fr,purchase",
            "--stop-after-init",
            "--no-http",
        ]
    )

    print("Configuration de la société What is a Smart Token SAS & analytique...")
    shell_script = """
company = env.ref('base.main_company')
fr = env.ref('base.fr')
eur = env.ref('base.EUR')
company.write({
    'name': 'What is a Smart Token SAS',
    'street': '120 avenue Tony Garnier',
    'zip': '69007',
    'city': 'Lyon',
    'country_id': fr.id,
    'currency_id': eur.id,
    'vat': 'FR68104332184',
    'l10n_fr_siren': '104332184',
})
company.partner_id.write({'lang': 'fr_FR'})
if not company.chart_template:
    env['account.chart.template'].try_loading('fr', company=company)
env.ref('base.user_admin').write({'lang': 'fr_FR'})
env['res.config.settings'].create({'group_analytic_accounting': True}).execute()
env.cr.commit()
"""
    run(
        [
            "docker",
            "exec",
            "-i",
            "odoo20-web",
            "odoo",
            "shell",
            "-c",
            "/etc/odoo/odoo.conf",
            "-d",
            db_name,
            "--no-http",
        ],
        input_text=shell_script,
    )
    run(["docker", "compose", "restart", "odoo"], cwd=ODOO_DIR)
    wait_http(f"{odoo_url.rstrip('/')}/web/login", timeout=90)


def main() -> int:
    print("=== Bootstrap complet de l'environnement dibou-lab ===")

    # 1. Fichiers locaux (.env, odoo.conf)
    if not ENV_PATH.exists():
        if ENV_EXAMPLE_PATH.exists():
            shutil.copyfile(ENV_EXAMPLE_PATH, ENV_PATH)
            print(f"[INFO] {ENV_PATH} créé depuis {ENV_EXAMPLE_PATH.name} (pense à vérifier ODOO_PASSWORD).")
        else:
            print(f"Fichier manquant : {ENV_PATH}", file=sys.stderr)
            return 1

    env_vals = load_dotenv(ENV_PATH)
    if not CONF_PATH.exists() and CONF_EXAMPLE_PATH.exists():
        try:
            conf = rendre_conf(CONF_EXAMPLE_PATH.read_text(encoding="utf-8"), env_vals)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        CONF_PATH.write_text(conf, encoding="utf-8")
        print(f"[INFO] {CONF_PATH} créé depuis {CONF_EXAMPLE_PATH.name} et .env.")
    ecarts = ecarts_conf(CONF_PATH.read_text(encoding="utf-8"), env_vals) if CONF_PATH.exists() else []
    if ecarts:
        print(f"[ATTENTION] {CONF_PATH.name} diffère de .env pour : {', '.join(ecarts)}.")
    pg_user = env_vals.get("POSTGRES_USER", "odoo")
    odoo_url = os.getenv("ODOO_URL", env_vals.get("ODOO_URL", "http://127.0.0.1:8069"))
    odoo_db = os.getenv("ODOO_DB", env_vals.get("ODOO_DB", "smart_token"))
    odoo_user = os.getenv("ODOO_USER", env_vals.get("ODOO_USER", "admin"))
    odoo_password = os.getenv("ODOO_PASSWORD", env_vals.get("ODOO_PASSWORD"))
    # Lu dans .env seulement : c'est de là que vient admin_passwd dans odoo.conf.
    odoo_master_password = env_vals.get("ODOO_MASTER_PASSWORD")
    mailpit_url = os.getenv("MAILPIT_API_URL", "http://127.0.0.1:8025")

    if not odoo_password:
        print(
            f"Mot de passe Odoo manquant : définis ODOO_PASSWORD dans {ENV_PATH}.",
            file=sys.stderr,
        )
        return 1

    # 2. Docker Compose
    run(["docker", "compose", "up", "-d"], cwd=ODOO_DIR)
    wait_http(f"{odoo_url.rstrip('/')}/web/database/selector", timeout=90)
    wait_http(f"{mailpit_url.rstrip('/')}/api/v1/info", timeout=60)

    # 3. Initialisation de la base Odoo si absente
    if not db_exists(pg_user, odoo_db):
        if not odoo_master_password:
            print(
                f"Mot de passe maître manquant : définis ODOO_MASTER_PASSWORD dans {ENV_PATH}.",
                file=sys.stderr,
            )
            return 1
        if "admin_passwd" in ecarts:
            print(
                f"Odoo refuserait de créer la base : admin_passwd ({CONF_PATH}) doit être égal à "
                f"ODOO_MASTER_PASSWORD ({ENV_PATH}). Aligne les deux puis relance.",
                file=sys.stderr,
            )
            return 1
        bootstrap_odoo_database(
            odoo_url, odoo_db, odoo_user, odoo_password, odoo_master_password
        )
    else:
        print(f"[OK] Base Odoo '{odoo_db}' déjà présente.")

    # 4. Exécution des scripts idempotents dans l'ordre
    py = sys.executable
    run([py, str(SCRIPTS_DIR / "seed_referentiels.py")])
    run([py, str(SCRIPTS_DIR / "seed_bons_commande.py")])
    run([py, str(SCRIPTS_DIR / "seed_managers.py")])
    run([py, str(SCRIPTS_DIR / "send_factures_mail.py"), "--all"])

    # 5. Contrôle final
    run([py, str(SCRIPTS_DIR / "check_env.py")])
    print("\n=== Environnement dibou-lab prêt ! ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
