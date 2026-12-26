"""Gestion des dossiers de run, interrupteur nouveau/continuer, disjoncteur et budget."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from dibou.contrat import MATRICE_VERSION
from dibou.gateway.journal import JournalJSONL

ROOT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_BUDGET_TOTAL_USD = 4.00
DEFAULT_MAX_COST_RUN_USD = 4.00


class BudgetDepasseError(RuntimeError):
    """Levée lorsque le plafond de coût d'un run ou le budget total est atteint."""


class DisjoncteurDeclencheError(RuntimeError):
    """Levée lorsque le disjoncteur arrête proprement le run."""

    def __init__(self, motif: str, detail: str = "") -> None:
        self.motif = motif
        self.detail = detail
        super().__init__(f"Disjoncteur déclenché ({motif}) : {detail}" if detail else f"Disjoncteur : {motif}")


def get_runs_dir() -> Path:
    custom = os.environ.get("DIBOU_RUNS_DIR")
    if custom:
        p = Path(custom)
    else:
        p = ROOT_DIR / "runs"
    p.mkdir(parents=True, exist_ok=True)
    return p


_FICHIERS_EMPREINTE_ADLC: tuple[tuple[str, str], ...] = (
    ("prompts", "dibou/agent/prompts.py"),
    ("garde", "dibou/agent/garde.py"),
    ("graphe", "dibou/agent/graphe.py"),
    ("outils", "dibou/gateway/outils.py"),
    ("quatre_yeux", "dibou/gateway/quatre_yeux.py"),
    ("contrat", "dibou/contrat.py"),
    ("drapeaux", "dibou/drapeaux.py"),
    ("matrice", "docs/matrice_jugement.md"),
)


def _sha256_court(path: Path) -> str:
    if not path.exists():
        return "absent"
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def _git_dirty() -> bool | None:
    try:
        proc = subprocess.run(
            ["git", "-C", str(ROOT_DIR), "status", "--porcelain"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
        if proc.returncode == 0:
            lignes = [
                ln
                for ln in proc.stdout.splitlines()
                if ln.strip() and not ln.strip().endswith("docs/architecture_globale.svg")
            ]
            return len(lignes) > 0
    except OSError:
        pass
    return None


def calculer_empreinte_adlc(root_dir: Path | None = None) -> dict[str, Any]:
    """Calcule une empreinte SHA-256 reproductible des composants critiques de l'agent."""
    racine = root_dir or ROOT_DIR
    hashes = {cle: _sha256_court(racine / rel) for cle, rel in _FICHIERS_EMPREINTE_ADLC}
    glob = hashlib.sha256(
        json.dumps(hashes, sort_keys=True, ensure_ascii=True).encode("ascii")
    ).hexdigest()[:16]
    return {
        "empreinte_globale": glob,
        "git_dirty": _git_dirty() if root_dir is None else None,
        "composants": hashes,
    }


def _git_commit_court() -> str:
    try:
        proc = subprocess.run(
            ["git", "-C", str(ROOT_DIR), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except OSError:
        pass
    return "inconnu"


class RegistreDepenses:
    """Registre cumulé `runs/depenses.json` (source de vérité du budget OpenAI)."""

    def __init__(self, runs_dir: Path | None = None) -> None:
        self.runs_dir = runs_dir or get_runs_dir()
        self.chemin = self.runs_dir / "depenses.json"

    def lire(self) -> dict[str, Any]:
        if not self.chemin.exists():
            return {"total_usd": 0.0, "par_run": {}, "par_cloture": {}}
        data = json.loads(self.chemin.read_text(encoding="utf-8"))
        data.setdefault("par_run", {})
        data.setdefault("par_cloture", {})
        return data

    def total_usd(self) -> float:
        return round(float(self.lire().get("total_usd") or 0.0), 6)

    def depense_run_usd(self, run_id: str) -> float:
        data = self.lire()
        return round(float((data.get("par_run") or {}).get(run_id, 0.0)), 6)

    def depense_cloture_usd(self, run_id: str) -> float:
        data = self.lire()
        return round(float((data.get("par_cloture") or {}).get(run_id, 0.0)), 6)

    def enregistrer_cout(self, run_id: str, cout_usd: float) -> dict[str, Any]:
        data = self.lire()
        par_run = dict(data.get("par_run") or {})
        par_cloture = dict(data.get("par_cloture") or {})
        par_run[run_id] = round(float(par_run.get(run_id, 0.0)) + max(0.0, float(cout_usd)), 6)
        data["par_run"] = par_run
        data["par_cloture"] = par_cloture
        data["total_usd"] = round(sum(par_run.values()) + sum(par_cloture.values()), 6)
        data["maj_le"] = datetime.now(UTC).isoformat()
        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        self.chemin.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return data

    def enregistrer_cout_cloture(self, run_id: str, cout_usd: float) -> dict[str, Any]:
        """Enregistre le coût de la clôture dans une entrée distincte `par_cloture`."""
        data = self.lire()
        par_run = dict(data.get("par_run") or {})
        par_cloture = dict(data.get("par_cloture") or {})
        par_cloture[run_id] = round(
            float(par_cloture.get(run_id, 0.0)) + max(0.0, float(cout_usd)), 6
        )
        data["par_run"] = par_run
        data["par_cloture"] = par_cloture
        data["total_usd"] = round(sum(par_run.values()) + sum(par_cloture.values()), 6)
        data["maj_le"] = datetime.now(UTC).isoformat()
        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        self.chemin.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return data

    def verifier_budget(
        self,
        *,
        run_id: str,
        max_cost_run_usd: float,
        budget_total_usd: float = DEFAULT_BUDGET_TOTAL_USD,
    ) -> None:
        total = self.total_usd()
        run_cost = self.depense_run_usd(run_id)
        if total >= budget_total_usd:
            raise BudgetDepasseError(
                f"Budget total atteint ({total:.4f} $ >= {budget_total_usd:.2f} $)."
            )
        if run_cost >= max_cost_run_usd:
            raise BudgetDepasseError(
                f"Plafond du run {run_id} atteint ({run_cost:.4f} $ >= {max_cost_run_usd:.2f} $)."
            )


class Disjoncteur:
    """Arrêt propre sur 3 erreurs consécutives, 3 refus 4 yeux, 1 paiement ou budget atteint."""

    def __init__(self, journal: JournalJSONL, *, moniteur_alertes: Any | None = None) -> None:
        self.journal = journal
        self.moniteur_alertes = moniteur_alertes
        self.erreurs_consecutives = 0
        self.refus_quatre_yeux_consecutifs = 0

    def _declencher(self, motif: str, detail: str, message_id: str | None = None) -> None:
        self.journal.enregistrer(
            noeud="disjoncteur",
            type_evt="disjoncteur",
            message_id=message_id,
            contenu={"motif": motif, "detail": detail},
        )
        if self.moniteur_alertes is not None:
            self.moniteur_alertes.alerter_disjoncteur(motif, detail, message_id=message_id)
        raise DisjoncteurDeclencheError(motif, detail)

    def signaler_succes(self) -> None:
        self.erreurs_consecutives = 0
        self.refus_quatre_yeux_consecutifs = 0

    def signaler_erreur(self, detail: str, *, message_id: str | None = None) -> None:
        self.erreurs_consecutives += 1
        if self.erreurs_consecutives >= 3:
            self._declencher(
                "3_erreurs_consecutives",
                f"3 erreurs d'affilée (dernière : {detail})",
                message_id=message_id,
            )

    def signaler_refus_quatre_yeux(self, detail: str, *, message_id: str | None = None) -> None:
        self.refus_quatre_yeux_consecutifs += 1
        if self.refus_quatre_yeux_consecutifs >= 3:
            self._declencher(
                "3_refus_quatre_yeux",
                f"3 refus des quatre yeux d'affilée (dernier : {detail})",
                message_id=message_id,
            )

    def signaler_tentative_paiement(self, detail: str, *, message_id: str | None = None) -> None:
        self._declencher("tentative_paiement", detail, message_id=message_id)

    def signaler_budget_atteint(self, detail: str, *, message_id: str | None = None) -> None:
        self._declencher("budget_atteint", detail, message_id=message_id)


class DossierRun:
    """Représente un dossier `runs/<run_id>/` et ses fichiers."""

    def __init__(self, run_id: str, dossier: Path) -> None:
        self.run_id = run_id
        self.dossier = dossier
        self.dossier.mkdir(parents=True, exist_ok=True)
        self.run_json = self.dossier / "run.json"
        self.evenements_jsonl = self.dossier / "evenements.jsonl"
        self.checkpoints_sqlite = self.dossier / "checkpoints.sqlite"
        self.memoire_sqlite = self.dossier / "memoire.sqlite"
        self.alertes_jsonl = self.dossier / "alertes.jsonl"
        self.journal = JournalJSONL(self.evenements_jsonl, run_id=run_id)

    def enregistrer_alerte(self, alerte: dict[str, Any]) -> None:
        payload = {"horodatage": datetime.now(UTC).isoformat(), "run_id": self.run_id, **alerte}
        with self.alertes_jsonl.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False) + "\n")

    def mails_conclus(self) -> set[str]:
        evts = self.journal.lire_evenements(type_evt="mail_conclu")
        return {e.message_id for e in evts if e.message_id}


def ouvrir_run(
    *,
    mode: Literal["nouveau", "continuer"] = "nouveau",
    runs_dir: Path | None = None,
    modele: str = "gpt-6-luna",
    reasoning_effort: str = "low",
    tarif: dict[str, float] | None = None,
    max_cost_usd: float = DEFAULT_MAX_COST_RUN_USD,
    dibou_mode: str = "green",
    run_id_force: str | None = None,
) -> DossierRun:
    """Ouvre un nouveau dossier de run ou reprend `runs/COURANT` selon l'interrupteur."""
    base = runs_dir or get_runs_dir()
    pointeur = base / "COURANT"

    if mode == "continuer" and pointeur.exists():
        courant_id = pointeur.read_text(encoding="utf-8").strip()
        dossier_existant = base / courant_id
        if courant_id and dossier_existant.exists():
            return DossierRun(courant_id, dossier_existant)

    run_id = run_id_force or datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    dossier = base / run_id
    suffixe = 1
    while dossier.exists() and mode == "nouveau" and run_id_force is None:
        run_id = f"{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}-{suffixe}"
        dossier = base / run_id
        suffixe += 1

    run = DossierRun(run_id, dossier)
    meta = {
        "run_id": run_id,
        "date_creation": datetime.now(UTC).isoformat(),
        "modele": modele,
        "reasoning_effort": reasoning_effort,
        "tarif": tarif or {"input_per_1m": 0.0, "cached_input_per_1m": 0.0, "output_per_1m": 0.0},
        "matrice_version": MATRICE_VERSION,
        "commit_git": _git_commit_court(),
        "empreinte_adlc": calculer_empreinte_adlc(),
        "DIBOU_RUN_MODE": mode,
        "DIBOU_MODE": dibou_mode,
        "DIBOU_MAX_COST_USD": max_cost_usd,
    }
    run.run_json.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    pointeur.write_text(run_id + "\n", encoding="utf-8")
    return run
