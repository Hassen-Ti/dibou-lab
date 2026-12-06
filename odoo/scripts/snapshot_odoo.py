#!/usr/bin/env python3
"""
Sauvegarde et restauration d'un instantané PostgreSQL de la base Odoo `smart_token`.

Usage :
  python odoo/scripts/snapshot_odoo.py save --nom reference
  python odoo/scripts/snapshot_odoo.py restore --nom reference
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[2]
ENV_PATH = ROOT_DIR / "odoo" / ".env"
SNAPSHOTS_DIR = ROOT_DIR / "odoo" / "snapshots"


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


def _run(cmd: list[str], *, input_bytes: bytes | None = None, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    proc = subprocess.run(cmd, input=input_bytes, capture_output=True, check=False)
    if check and proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        out = proc.stdout.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Commande échouée ({proc.returncode}): {' '.join(cmd)}\n{err or out}")
    return proc


def wait_for_odoo(url: str, timeout_s: int = 60) -> None:
    endpoint = f"{url.rstrip('/')}/jsonrpc"
    payload = json.dumps(
        {"jsonrpc": "2.0", "method": "call", "params": {"service": "common", "method": "version", "args": []}, "id": 1}
    ).encode("utf-8")
    deadline = time.time() + timeout_s
    last_err = ""
    while time.time() < deadline:
        req = urllib.request.Request(
            endpoint, data=payload, headers={"Content-Type": "application/json"}, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8"))
                    if data.get("result"):
                        return
        except (urllib.error.URLError, urllib.error.HTTPError, OSError, ValueError) as exc:
            last_err = str(exc)
        time.sleep(1.0)
    raise RuntimeError(f"Odoo n'a pas répondu dans les {timeout_s}s ({last_err})")


def save_snapshot(nom: str, db_container: str, pg_user: str, odoo_db: str) -> Path:
    SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    target = SNAPSHOTS_DIR / f"{nom}.dump"
    proc = _run(["docker", "exec", db_container, "pg_dump", "-U", pg_user, "-Fc", "-d", odoo_db])
    target.write_bytes(proc.stdout)
    size_kb = target.stat().st_size / 1024.0
    print(f"Instantané sauvegardé : {target} ({size_kb:.1f} Ko)")
    return target


def restore_snapshot(
    nom: str,
    db_container: str,
    odoo_container: str,
    pg_user: str,
    odoo_db: str,
    odoo_url: str,
) -> None:
    source = SNAPSHOTS_DIR / f"{nom}.dump"
    if not source.exists():
        raise FileNotFoundError(f"Instantané introuvable : {source}")

    print(f"Arrêt de {odoo_container}...")
    _run(["docker", "stop", odoo_container])
    try:
        terminate_sql = (
            f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            f"WHERE datname = '{odoo_db}' AND pid <> pg_backend_pid();"
        )
        _run(["docker", "exec", db_container, "psql", "-U", pg_user, "-d", "postgres", "-c", terminate_sql])
        _run(["docker", "exec", db_container, "psql", "-U", pg_user, "-d", "postgres", "-c", f'DROP DATABASE IF EXISTS "{odoo_db}";'])
        _run(["docker", "exec", db_container, "psql", "-U", pg_user, "-d", "postgres", "-c", f'CREATE DATABASE "{odoo_db}" OWNER "{pg_user}";'])

        print(f"Restauration de {source.name} dans {odoo_db}...")
        dump_bytes = source.read_bytes()
        proc = _run(
            [
                "docker",
                "exec",
                "-i",
                db_container,
                "pg_restore",
                "-U",
                pg_user,
                "-d",
                odoo_db,
                "--no-owner",
                f"--role={pg_user}",
            ],
            input_bytes=dump_bytes,
            check=False,
        )
        if proc.returncode not in (0, 1):
            err = proc.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"pg_restore a échoué (code {proc.returncode}) : {err}")
    finally:
        print(f"Redémarrage de {odoo_container}...")
        _run(["docker", "start", odoo_container])

    wait_for_odoo(odoo_url)
    print(f"Restauration terminée et Odoo prêt sur {odoo_url}.")


def main() -> int:
    load_dotenv(ENV_PATH)
    parser = argparse.ArgumentParser(description="Instantanés PostgreSQL de la base Odoo.")
    parser.add_argument("action", choices=["save", "restore"])
    parser.add_argument("--nom", default="reference")
    parser.add_argument("--db-container", default="odoo20-db")
    parser.add_argument("--odoo-container", default="odoo20-web")
    parser.add_argument("--pg-user", default=os.getenv("POSTGRES_USER", "odoo"))
    parser.add_argument("--odoo-db", default=os.getenv("ODOO_DB", "smart_token"))
    parser.add_argument("--odoo-url", default=os.getenv("ODOO_URL", "http://127.0.0.1:8069"))
    args = parser.parse_args()

    if args.action == "save":
        save_snapshot(args.nom, args.db_container, args.pg_user, args.odoo_db)
    else:
        restore_snapshot(
            args.nom,
            args.db_container,
            args.odoo_container,
            args.pg_user,
            args.odoo_db,
            args.odoo_url,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
