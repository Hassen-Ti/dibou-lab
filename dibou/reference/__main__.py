"""CLI de la référence sans LLM : `python -m dibou.reference [--run reference]`."""

from __future__ import annotations

import argparse
import time

from dibou.gateway.mailpit import MailpitClient
from dibou.gateway.odoo import OdooGatewayClient, load_env
from dibou.gateway.outils import GatewayDibou
from dibou.reference.regles import ReferenceSansLLM
from dibou.runs import ouvrir_run


def main() -> int:
    load_env()
    parser = argparse.ArgumentParser(description="Exécute la référence sans LLM (lecture seule, 0 $).")
    parser.add_argument("--run", default="reference", help="Nom du dossier dans runs/ (défaut: reference).")
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()

    dossier = ouvrir_run(
        mode="nouveau",
        modele="reference_sans_llm",
        reasoning_effort="none",
        max_cost_usd=0.0,
        dibou_mode="reference",
        run_id_force=args.run,
    )
    # Remet à zéro evenements.jsonl si le dossier existait déjà
    if dossier.evenements_jsonl.exists():
        dossier.evenements_jsonl.unlink()

    odoo = OdooGatewayClient(journal=dossier.journal)
    mailpit = MailpitClient()
    gateway = GatewayDibou(
        odoo=odoo,
        mailpit=mailpit,
        journal=dossier.journal,
        run_id=dossier.run_id,
    )
    ref = ReferenceSansLLM(gateway)

    t0 = time.perf_counter()
    mails, stats = mailpit.relever_mails(complet=False)
    if args.limit is not None:
        mails = mails[: args.limit]

    nb_verdicts = 0
    for m in mails:
        vs = ref.traiter_mail(m.message_id)
        nb_verdicts += len(vs)

    duree_s = time.perf_counter() - t0
    print(
        f"Référence sans LLM terminée ({dossier.dossier}) : "
        f"{len(mails)}/{stats['entrants']} mails, {nb_verdicts} verdicts, "
        f"0 écriture Odoo, 0 mail envoyé, 0.00 $ ({duree_s:.1f}s)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
