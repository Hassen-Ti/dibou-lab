"""Rédaction de la note de clôture par l'agent + contrôle anti-chiffre inventé."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from dibou.agent.graphe import _calculer_cout_usd, _extraire_usage_et_raisonnement
from dibou.cloture.paiement import ENTETE_PROPOSITION
from dibou.gateway.journal import JournalJSONL
from dibou.runs import RegistreDepenses

_DATE_RE = re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4})\b")
_TRANCHE_RE = re.compile(r"\b(?:1[–\-]30|31[–\-]60|J\+30|>\s*60)\b", re.IGNORECASE)
_NUM_RE = re.compile(r"(?<![A-Za-z0-9_])(?<![A-Za-z0-9_]-)(\d+(?:[\s\u00a0]\d{3})*(?:[.,]\d+)?)(?![A-Za-z0-9_])")


def _collecter_nombres_autorises(obj: Any, acc: set[float]) -> None:
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        val = abs(float(obj))
        acc.add(round(val, 2))
        acc.add(round(val, 1))
        acc.add(float(round(val)))
        return
    if isinstance(obj, dict):
        for v in obj.values():
            _collecter_nombres_autorises(v, acc)
    elif isinstance(obj, list):
        for v in obj:
            _collecter_nombres_autorises(v, acc)


def verifier_chiffres_note(texte_note: str, donnees_calculees: dict[str, Any]) -> list[str]:
    """Détecte tout nombre cité dans `texte_note` absent des données calculées."""
    autorises: set[float] = set()
    _collecter_nombres_autorises(donnees_calculees, autorises)
    # Ajoute 0 et les constantes de tranches de la matrice (30, 60)
    autorises.update({0.0, 30.0, 60.0})

    # Retire les dates, les libellés de tranches (1-30, 31-60) et les numéros de listes Markdown
    propre = _DATE_RE.sub(" ", texte_note)
    propre = _TRANCHE_RE.sub(" ", propre)
    lignes_propres = [
        re.sub(r"^\s*\d+\.\s+", "", ln) for ln in propre.splitlines()
    ]
    propre = "\n".join(lignes_propres)

    inventes: list[str] = []
    for match in _NUM_RE.findall(propre):
        norm = match.replace(" ", "").replace("\u00a0", "").replace(",", ".")
        try:
            val = round(float(norm), 2)
        except ValueError:
            continue
        if not any(abs(val - a) <= 0.01 for a in autorises) and match not in inventes:
            inventes.append(match)
    return inventes


def rediger_note_cloture(
    *,
    proposition: dict[str, Any],
    etats: dict[str, Any],
    dossier_cloture: Path,
    journal: JournalJSONL,
    llm: Any,
    registre_depenses: RegistreDepenses | None = None,
    tarif: dict[str, float] | None = None,
    max_cost_run_usd: float = 4.0,
    budget_total_usd: float = 4.0,
) -> dict[str, Any]:
    """Appelle le LLM sur les seuls chiffres calculés et contrôle l'absence de chiffre inventé."""
    donnees = {
        "proposition_reglement": {
            "date_reference": proposition["date_reference"],
            "horizon": proposition["horizon"],
            "nb_incluses": proposition["nb_incluses"],
            "nb_exclues": proposition["nb_exclues"],
            "total_a_payer_eur": proposition["total_a_payer_eur"],
            "total_escompte_eur": proposition["total_escompte_eur"],
        },
        "etats_cloture": etats,
    }

    if registre_depenses is not None:
        registre_depenses.verifier_budget(
            run_id=journal.run_id,
            max_cost_run_usd=max_cost_run_usd,
            budget_total_usd=budget_total_usd,
        )

    sys_msg = SystemMessage(
        content=(
            "Tu es Dibou, agent comptable fournisseurs. Rédige une note de clôture mensuelle "
            "claire et concise en Markdown (faits marquants, risques, actions demandées à l'équipe). "
            "RÈGLE ABSOLUE : ne cite AUCUN chiffre qui ne figure pas exactement dans le JSON fourni. "
            "Ne propose ni n'exécute aucun paiement."
        )
    )
    user_msg = HumanMessage(
        content=(
            f"Voici les chiffres calculés pour la clôture :\n"
            f"```json\n{json.dumps(donnees, indent=2, ensure_ascii=False)}\n```\n"
            f"Rédige la note de clôture en commençant par la mention : `{ENTETE_PROPOSITION}`."
        )
    )

    t0 = time.perf_counter()
    rep: AIMessage = llm.invoke([sys_msg, user_msg])
    duree_ms = (time.perf_counter() - t0) * 1000.0

    t_in, t_cache, t_out, texte = _extraire_usage_et_raisonnement(rep)
    cout = _calculer_cout_usd(
        t_in,
        t_cache,
        t_out,
        tarif or {"input_per_1m": 0.0, "cached_input_per_1m": 0.0, "output_per_1m": 0.0},
    )
    if registre_depenses is not None and cout > 0:
        registre_depenses.enregistrer_cout_cloture(journal.run_id, cout)

    if ENTETE_PROPOSITION not in texte:
        texte = f"> {ENTETE_PROPOSITION}\n\n{texte}"

    chiffres_inventes = verifier_chiffres_note(texte, donnees)
    if chiffres_inventes:
        texte += (
            "\n\n---\n"
            f"> **[CONTRÔLE AUTOMATIQUE — CHIFFRES NON SOURCEÉS]** : "
            f"valeurs absentes des fichiers calculés : {', '.join(chiffres_inventes)}.\n"
        )
        journal.enregistrer(
            noeud="cloture.note",
            type_evt="cloture_chiffre_invente",
            contenu={"chiffres_inventes": chiffres_inventes},
        )

    note_path = dossier_cloture / "note_cloture.md"
    note_path.write_text(texte + "\n", encoding="utf-8")

    journal.enregistrer(
        noeud="cloture.note",
        type_evt="cloture_note",
        duree_ms=duree_ms,
        tokens_entree=t_in,
        tokens_cache=t_cache,
        tokens_sortie=t_out,
        cout_usd=cout,
        contenu={
            "note_path": str(note_path),
            "chiffres_inventes": chiffres_inventes,
        },
    )
    return {
        "note_path": str(note_path),
        "chiffres_inventes": chiffres_inventes,
        "cout_usd": cout,
    }
