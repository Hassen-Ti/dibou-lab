"""CLI de l'évaluateur : `python -m dibou.evaluation runs/<run>`."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from dibou.evaluation.evaluateur import calculer_stabilite, evaluer_run


def main() -> int:
    parser = argparse.ArgumentParser(description="Évalue un run Dibou par rapport à la vérité terrain.")
    parser.add_argument("runs", nargs="*", help="Dossier(s) de run à évaluer.")
    parser.add_argument("--reference", action="store_true", help="Évalue la référence sans LLM (`runs/reference`).")
    parser.add_argument("--comparer", default=None, help="Dossier du run de référence pour tableau comparatif.")
    parser.add_argument("--masquer-test", action="store_true", help="Masque les jeux test dans rapport.md et stdout.")
    parser.add_argument("--stabilite", action="store_true", help="Calcule la stabilité entre plusieurs runs.")
    parser.add_argument("--mailpit-url", default=os.getenv("MAILPIT_API_URL", "http://127.0.0.1:8025"))
    args = parser.parse_args()

    if args.stabilite:
        res = calculer_stabilite([Path(r) for r in args.runs])
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    if args.reference and not args.runs:
        run_dir = Path("runs/reference")
    elif args.runs:
        run_dir = Path(args.runs[0])
    else:
        parser.error("Spécifiez un dossier de run ou --reference.")

    rapport_ref = None
    if args.comparer:
        ref_json = Path(args.comparer) / "rapport.json"
        if ref_json.exists():
            rapport_ref = json.loads(ref_json.read_text(encoding="utf-8"))

    evaluer_run(
        run_dir,
        est_reference=args.reference,
        masquer_test=args.masquer_test,
        mailpit_api_url=None if args.reference else args.mailpit_url,
        rapport_reference=rapport_ref,
    )
    print((run_dir / "rapport.md").read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
