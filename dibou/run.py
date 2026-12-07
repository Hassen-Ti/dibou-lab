"""Point d'entrée CLI d'un run Dibou (`python -m dibou.run`)."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver

from dibou.agent.graphe import construire_graphe
from dibou.agent.memoire import MemoireLongue
from dibou.alertes import MoniteurAlertes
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
    load_env()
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

    if args.reset_odoo:
        proc = subprocess.run(
            [sys.executable, str(SNAPSHOT_SCRIPT), "restore", "--nom", "reference"],
            check=False,
        )
        if proc.returncode != 0:
            return proc.returncode

    tarif = {
        "input_per_1m": args.input_price,
        "cached_input_per_1m": args.cached_input_price,
        "output_per_1m": args.output_price,
    }
    dossier_run = ouvrir_run(
        mode=args.mode,
        modele=args.model,
        reasoning_effort=args.reasoning_effort,
        tarif=tarif,
        max_cost_usd=args.max_cost_usd,
        dibou_mode=os.getenv("DIBOU_MODE", "blue"),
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
            for mail in a_traiter:
                graph.invoke(
                    {"message_id": mail.message_id},
                    config={"configurable": {"thread_id": mail.message_id}},
                )
                traites += 1
    except (DisjoncteurDeclencheError, BudgetDepasseError) as exc:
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
