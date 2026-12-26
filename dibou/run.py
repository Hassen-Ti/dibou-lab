"""Point d'entrée CLI d'un run Dibou (`python -m dibou.run`)."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import openai
from langgraph.checkpoint.sqlite import SqliteSaver

from dibou.agent.graphe import construire_graphe
from dibou.agent.memoire import MemoireLongue
from dibou.alertes import MoniteurAlertes
from dibou.drapeaux import ArretUrgenceError, arret_urgence, mode_dibou
from dibou.gateway.mailpit import MailpitClient
from dibou.gateway.odoo import OdooGatewayClient, load_env
from dibou.gateway.outils import GatewayDibou
from dibou.runs import (
    DEFAULT_BUDGET_TOTAL_USD,
    DEFAULT_MAX_COST_RUN_USD,
    BudgetDepasseError,
    Disjoncteur,
    DisjoncteurDeclencheError,
    RegistreDepenses,
    ouvrir_run,
)

ROOT_DIR = Path(__file__).resolve().parents[1]
SNAPSHOT_SCRIPT = ROOT_DIR / "odoo" / "scripts" / "snapshot_odoo.py"


def _construire_llm_openai(model: str, reasoning_effort: str):
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=model,
        use_responses_api=True,
        reasoning={"effort": reasoning_effort, "summary": "auto"},
    )


def main() -> int:
    load_env(override_keys={"OPENAI_API_KEY", "OPENAI_MODEL"})
    os.environ.setdefault("LANGGRAPH_STRICT_MSGPACK", "true")

    parser = argparse.ArgumentParser(description="Exécute un run de l'agent comptable Dibou.")
    parser.add_argument("--mode", choices=["nouveau", "continuer"], default="nouveau")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--message-ids", default=None, help="Liste séparée par des virgules.")
    parser.add_argument("--reset-odoo", action="store_true")
    parser.add_argument("--model", default=os.getenv("OPENAI_MODEL", "gpt-6-luna"))
    parser.add_argument(
        "--reasoning-effort",
        default=os.getenv("OPENAI_REASONING_EFFORT", "low"),
    )
    parser.add_argument(
        "--max-cost-usd",
        type=float,
        default=float(os.getenv("DIBOU_MAX_COST_USD", str(DEFAULT_MAX_COST_RUN_USD))),
    )
    parser.add_argument(
        "--budget-total-usd",
        type=float,
        default=float(os.getenv("DIBOU_BUDGET_TOTAL_USD", str(DEFAULT_BUDGET_TOTAL_USD))),
    )
    parser.add_argument("--input-price", type=float, default=0.0)
    parser.add_argument("--cached-input-price", type=float, default=0.0)
    parser.add_argument("--output-price", type=float, default=0.0)
    args = parser.parse_args()

    if not os.getenv("OPENAI_API_KEY"):
        print("OPENAI_API_KEY absente de l'environnement / odoo/.env.", file=sys.stderr)
        return 2

    if arret_urgence():
        print("DIBOU_KILL_SWITCH est levé : aucun run n'est lancé.", file=sys.stderr)
        return 1
    print(f"Mode Dibou : {mode_dibou()}", flush=True)

    if args.reset_odoo:
        proc = subprocess.run(
            [sys.executable, str(SNAPSHOT_SCRIPT), "restore", "--nom", "reference"],
            check=False,
        )
        if proc.returncode != 0:
            return proc.returncode

    tarifs_path = ROOT_DIR / "dibou" / "tarifs.json"
    tarif_defaut = {"input_per_1m": 0.0, "cached_input_per_1m": 0.0, "output_per_1m": 0.0}
    if tarifs_path.exists():
        data_t = json.loads(tarifs_path.read_text(encoding="utf-8"))
        tarif_defaut = dict((data_t.get("modeles") or {}).get(args.model) or tarif_defaut)

    tarif = {
        "input_per_1m": args.input_price or float(tarif_defaut.get("input_per_1m", 0.0)),
        "cached_input_per_1m": args.cached_input_price or float(tarif_defaut.get("cached_input_per_1m", 0.0)),
        "output_per_1m": args.output_price or float(tarif_defaut.get("output_per_1m", 0.0)),
    }
    dossier_run = ouvrir_run(
        mode=args.mode,
        modele=args.model,
        reasoning_effort=args.reasoning_effort,
        tarif=tarif,
        max_cost_usd=args.max_cost_usd,
        dibou_mode=mode_dibou(),
    )
    registre = RegistreDepenses()
    moniteur_alertes = MoniteurAlertes(dossier_run)
    disjoncteur = Disjoncteur(dossier_run.journal, moniteur_alertes=moniteur_alertes)
    memoire = MemoireLongue(dossier_run.memoire_sqlite)
    odoo = OdooGatewayClient(journal=dossier_run.journal)
    mailpit = MailpitClient()
    gateway = GatewayDibou(
        odoo=odoo,
        mailpit=mailpit,
        journal=dossier_run.journal,
        run_id=dossier_run.run_id,
        memoire=memoire,  # type: ignore[arg-type]
    )

    mails, _ = mailpit.relever_mails(complet=False)
    if args.message_ids:
        cibles = {m.strip().lower() for m in args.message_ids.split(",") if m.strip()}
        cibles_norm = {c if c.startswith("<") else f"<{c}>" for c in cibles}
        mails = [m for m in mails if m.message_id.lower() in cibles_norm]

    deja_conclus = dossier_run.mails_conclus() if args.mode == "continuer" else set()
    a_traiter = [m for m in mails if m.message_id not in deja_conclus]
    if args.limit is not None:
        a_traiter = a_traiter[: args.limit]

    llm = _construire_llm_openai(args.model, args.reasoning_effort)
    llm_garde = _construire_llm_openai(args.model, "low")

    traites = 0
    try:
        with SqliteSaver.from_conn_string(str(dossier_run.checkpoints_sqlite)) as saver:
            graph = construire_graphe(
                gateway=gateway,
                llm=llm,
                llm_garde=llm_garde,
                dossier_run=dossier_run,
                moniteur_alertes=moniteur_alertes,
                registre_depenses=registre,
                disjoncteur=disjoncteur,
                checkpointer=saver,
                tarif=tarif,
                max_cost_run_usd=args.max_cost_usd,
                budget_total_usd=args.budget_total_usd,
            )
            for idx_m, mail in enumerate(a_traiter, start=1):
                if arret_urgence():
                    raise ArretUrgenceError("DIBOU_KILL_SWITCH levé en cours de run")
                if args.mode == "continuer":
                    saver.delete_thread(mail.message_id)
                for tentative in range(1, 6):
                    try:
                        if tentative > 1:
                            saver.delete_thread(mail.message_id)
                        graph.invoke(
                            {"message_id": mail.message_id},
                            config={"configurable": {"thread_id": mail.message_id}},
                        )
                        break
                    except (ArretUrgenceError, DisjoncteurDeclencheError, BudgetDepasseError):
                        raise
                    except (
                        OSError,
                        TimeoutError,
                        RuntimeError,
                        openai.APIConnectionError,
                        openai.APITimeoutError,
                        openai.RateLimitError,
                        openai.InternalServerError,
                    ) as exc:
                        if tentative == 5:
                            raise
                        print(
                            f"[RETRY {tentative}/5] Erreur transitoire sur {mail.message_id} : {exc}",
                            file=sys.stderr,
                            flush=True,
                        )
                        time.sleep(3.0 * tentative)
                traites += 1
                if idx_m % 25 == 0 or idx_m == len(a_traiter):
                    print(
                        f"[PROGRESSION] {idx_m}/{len(a_traiter)} mails conclus | "
                        f"coût run={registre.depense_run_usd(dossier_run.run_id):.4f} $ | "
                        f"total={registre.total_usd():.4f} $",
                        flush=True,
                    )
    except (ArretUrgenceError, DisjoncteurDeclencheError, BudgetDepasseError) as exc:
        print(f"Arrêt propre du run {dossier_run.run_id} : {exc}", file=sys.stderr)
        return 1
    finally:
        memoire.close()

    print(
        f"Run {dossier_run.run_id} terminé : {traites} mail(s) traité(s), "
        f"coût run={registre.depense_run_usd(dossier_run.run_id):.4f} $, "
        f"total={registre.total_usd():.4f} $."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
