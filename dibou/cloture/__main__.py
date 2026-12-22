"""CLI de clôture mensuelle : `python -m dibou.cloture runs/<run>`."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage

from dibou.agent.prompts import DIBOU_TODAY
from dibou.cloture.etats import generer_etats_cloture
from dibou.cloture.note import rediger_note_cloture
from dibou.cloture.paiement import ENTETE_PROPOSITION, generer_proposition_reglement
from dibou.gateway.journal import JournalJSONL
from dibou.gateway.odoo import OdooGatewayClient, load_env
from dibou.runs import (
    DEFAULT_BUDGET_TOTAL_USD,
    DEFAULT_MAX_COST_RUN_USD,
    RegistreDepenses,
)


class _LLMSimuleCloture:
    """LLM déterministe local pour le mode `--simule` (aucun appel OpenAI)."""

    def invoke(self, messages: Any) -> AIMessage:
        payload = str(messages[-1].content)
        debut = payload.find("```json")
        fin = payload.find("```", debut + 7)
        data = json.loads(payload[debut + 7 : fin].strip())
        prop = data["proposition_reglement"]
        et = data["etats_cloture"]
        al = et["alertes"]
        texte = (
            f"# Note de clôture au {et['date_cloture']}\n\n"
            f"> {ENTETE_PROPOSITION}\n\n"
            f"## Faits marquants\n"
            f"- Factures comptabilisées : {et['nb_factures_comptabilisees']}.\n"
            f"- Proposition de règlement : {prop['nb_incluses']} pièces incluses pour "
            f"{prop['total_a_payer_eur']:.2f} € ({prop['nb_exclues']} exclues).\n"
            f"- Économie potentielle d'escompte : {prop['total_escompte_eur']:.2f} €.\n"
            f"- Factures non parvenues (FNP) : {et['nb_fnp']} BC pour {et['total_fnp_ht']:.2f} € HT.\n"
            f"- Délai de paiement moyen : {et['delai_paiement_moyen_jours']:.1f} jours.\n\n"
            f"## Risques et alertes\n"
            f"- Pièces rouges : {al['rouges']}, orange : {al['oranges']}, "
            f"fraudes suspectées : {al['fraudes_suspectees']}, injections : {al['injections_suspectees']}, "
            f"litiges ouverts : {al['litiges_ouverts']}.\n"
        )
        return AIMessage(content=texte)


class _OdooVideSimule:
    """Stub lecture seule vide pour tester `python -m dibou.cloture --simule` hors Odoo."""

    def search_read(self, model: str, **kwargs: Any) -> list[dict[str, Any]]:
        return []

    def read(self, model: str, ids: list[int], **kwargs: Any) -> list[dict[str, Any]]:
        return []


def executer_cloture(
    *,
    dossier_run: Path,
    odoo: Any,
    llm: Any,
    date_cloture: str = DIBOU_TODAY,
    registre_depenses: RegistreDepenses | None = None,
    tarif: dict[str, float] | None = None,
) -> dict[str, Any]:
    run_id = dossier_run.name
    journal = JournalJSONL(dossier_run / "evenements.jsonl", run_id=run_id)
    dossier_cloture = dossier_run / "cloture"

    prop = generer_proposition_reglement(
        odoo=odoo,
        journal=journal,
        dossier_cloture=dossier_cloture,
        date_du_jour=date_cloture,
    )
    etats = generer_etats_cloture(
        odoo=odoo,
        journal=journal,
        dossier_cloture=dossier_cloture,
        date_cloture=date_cloture,
    )
    note = rediger_note_cloture(
        proposition=prop,
        etats=etats,
        dossier_cloture=dossier_cloture,
        journal=journal,
        llm=llm,
        registre_depenses=registre_depenses,
        tarif=tarif,
        max_cost_run_usd=float(os.getenv("DIBOU_MAX_COST_USD", str(DEFAULT_MAX_COST_RUN_USD))),
        budget_total_usd=float(os.getenv("DIBOU_BUDGET_TOTAL_USD", str(DEFAULT_BUDGET_TOTAL_USD))),
    )
    return {"proposition": prop, "etats": etats, "note": note}


def main() -> int:
    load_env(override_keys={"OPENAI_API_KEY", "OPENAI_MODEL"})
    parser = argparse.ArgumentParser(description="Produit la proposition de règlement et la clôture d'un run.")
    parser.add_argument("run_dir", help="Chemin du dossier de run (ex. runs/20261207-010000).")
    parser.add_argument("--date", default=DIBOU_TODAY)
    parser.add_argument("--simule", action="store_true", help="Utilise un LLM et un Odoo simulés (sans OpenAI).")
    parser.add_argument("--model", default=os.getenv("OPENAI_MODEL", "gpt-6-luna"))
    args = parser.parse_args()

    dossier_run = Path(args.run_dir)
    dossier_run.mkdir(parents=True, exist_ok=True)
    run_meta: dict[str, Any] = {}
    run_json = dossier_run / "run.json"
    if run_json.exists():
        run_meta = json.loads(run_json.read_text(encoding="utf-8"))

    if args.simule:
        odoo: Any = _OdooVideSimule()
        llm: Any = _LLMSimuleCloture()
        registre = None
    else:
        if not os.getenv("OPENAI_API_KEY"):
            print("OPENAI_API_KEY absente (ou utiliser --simule).", file=sys.stderr)
            return 2
        from langchain_openai import ChatOpenAI

        journal_tmp = JournalJSONL(dossier_run / "evenements.jsonl", run_id=dossier_run.name)
        odoo = OdooGatewayClient(journal=journal_tmp)
        llm = ChatOpenAI(
            model=run_meta.get("modele", args.model),
            use_responses_api=True,
            reasoning={"effort": "low", "summary": "auto"},
        )
        registre = RegistreDepenses(dossier_run.parent)

    res = executer_cloture(
        dossier_run=dossier_run,
        odoo=odoo,
        llm=llm,
        date_cloture=args.date,
        registre_depenses=registre,
        tarif=run_meta.get("tarif"),
    )
    print(f"Clôture générée dans {dossier_run / 'cloture'}")
    print(f"En-tête : {ENTETE_PROPOSITION}")
    print(f"Proposition : {res['proposition']['csv']} / {res['proposition']['md']}")
    print(f"Note : {res['note']['note_path']} (chiffres inventés={len(res['note']['chiffres_inventes'])})")
    print(f"Coût clôture : {res['note']['cout_usd']:.6f} $ (enregistré séparément dans par_cloture)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
