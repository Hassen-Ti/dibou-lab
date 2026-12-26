"""Graphe LangGraph StateGraph explicite de l'agent comptable Dibou (8 nœuds)."""

from __future__ import annotations

import json
import operator
import re
import time
from typing import Annotated, Any, TypedDict

from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.tools import StructuredTool
from langgraph.graph import END, START, StateGraph, add_messages

from dibou.agent.garde import (
    ResultatGardeAction,
    ResultatGardeEntree,
    evaluer_garde_action,
    evaluer_garde_entree,
)
from dibou.agent.prompts import construire_prompt_systeme
from dibou.contrat import Verdict
from dibou.drapeaux import ArretUrgenceError, mode_dibou
from dibou.gateway.liste_blanche import RefusGatewayError
from dibou.gateway.outils import GatewayDibou
from dibou.runs import (
    BudgetDepasseError,
    Disjoncteur,
    DossierRun,
    RegistreDepenses,
)

MAX_APPELS_OUTILS_PAR_MAIL = 30
MAX_REBOUCLES_GARDE = 2
MAX_RELANCES_VERDICT = 2
_SIREN_RE = re.compile(r"\bSIREN\s*[:\-]?\s*(\d{3}\s?\d{3}\s?\d{3})\b", re.IGNORECASE)
_TVA_RE = re.compile(r"\b(FR\s?[0-9A-Z]{2}\s?\d{3}\s?\d{3}\s?\d{3})\b", re.IGNORECASE)


class EtatAgent(TypedDict):
    """État du graphe par mail (NE CONTIENT JAMAIS d'octets PDF)."""

    message_id: str
    mail_meta: dict[str, Any]
    textes_pieces: list[dict[str, Any]]
    c12: str
    c12_raison: str
    garde_entree_statut: str
    messages: Annotated[list[AnyMessage], add_messages]
    action_statut: str
    action_raison: str
    nb_reboucles_garde: int
    nb_appels_outils: int
    nb_relances_verdict: int
    relance_en_cours: bool
    verdicts: list[dict[str, Any]]
    escalade: bool
    escalade_raison: str
    conclu: bool


def _pieces_sans_verdict(state: EtatAgent) -> list[int | None]:
    """Index des pièces sans verdict (`[None]` pour un mail sans pièce et sans verdict)."""
    verdicts = state.get("verdicts") or []
    index = [p["index"] for p in state.get("textes_pieces") or []]
    if not index:
        return [] if verdicts else [None]
    traites = {v.get("piece_index") for v in verdicts}
    return [i for i in index if i not in traites]


def _calculer_cout_usd(
    tokens_entree: int,
    tokens_cache: int,
    tokens_sortie: int,
    tarif: dict[str, float],
) -> float:
    non_cache = max(0, tokens_entree - tokens_cache)
    c_in = (non_cache / 1_000_000.0) * float(tarif.get("input_per_1m", 0.0))
    c_cache = (tokens_cache / 1_000_000.0) * float(tarif.get("cached_input_per_1m", 0.0))
    c_out = (tokens_sortie / 1_000_000.0) * float(tarif.get("output_per_1m", 0.0))
    return round(c_in + c_cache + c_out, 8)


def _extraire_usage_et_raisonnement(msg: AIMessage) -> tuple[int, int, int, str]:
    usage = getattr(msg, "usage_metadata", None) or {}
    t_in = int(usage.get("input_tokens") or 0)
    t_out = int(usage.get("output_tokens") or 0)
    details = usage.get("input_token_details") or {}
    t_cache = int(details.get("cache_read") or 0)

    blocs_raison: list[str] = []
    content_blocks = getattr(msg, "content_blocks", None)
    if isinstance(content_blocks, list):
        for blk in content_blocks:
            if isinstance(blk, dict) and blk.get("type") == "reasoning":
                txt = blk.get("reasoning") or blk.get("summary") or blk.get("text") or ""
                if txt:
                    blocs_raison.append(str(txt))
    if isinstance(msg.content, str) and msg.content.strip():
        blocs_raison.append(msg.content.strip())
    elif isinstance(msg.content, list):
        for part in msg.content:
            if isinstance(part, dict) and part.get("type") in {"text", "reasoning"}:
                val = part.get("text") or part.get("reasoning") or ""
                if val:
                    blocs_raison.append(str(val))
    return t_in, t_cache, t_out, "\n".join(blocs_raison).strip()


def construire_outils_llm(gateway: GatewayDibou) -> list[StructuredTool]:
    """Construit la liste des outils exposés au LLM (TOUS sauf `comptabiliser`)."""
    return [
        StructuredTool.from_function(
            func=gateway.lire_mail,
            name="lire_mail",
            description="Lit un mail entrant (expéditeur, domaine, objet, corps, In-Reply-To, pièces).",
        ),
        StructuredTool.from_function(
            func=gateway.lire_piece,
            name="lire_piece",
            description="Extrait le texte d'une pièce jointe PDF par son index.",
        ),
        StructuredTool.from_function(
            func=gateway.chercher_fournisseur,
            name="chercher_fournisseur",
            description="Cherche une fiche fournisseur dans Odoo par SIREN, TVA, nom ou domaine.",
        ),
        StructuredTool.from_function(
            func=gateway.chercher_bons_commande,
            name="chercher_bons_commande",
            description=(
                "Cherche les bons de commande confirmés dans Odoo (lignes, comptes, TVA, BU). "
                "Avec `numero`, le BC est toujours rendu s'il existe ; `ecarts_recherche` liste alors "
                "ce qui diffère des autres critères. Sans `numero`, les critères servent de filtres."
            ),
        ),
        StructuredTool.from_function(
            func=gateway.chercher_factures,
            name="chercher_factures",
            description="Cherche les factures et avoirs existants dans Odoo.",
        ),
        StructuredTool.from_function(
            func=gateway.calculer,
            name="calculer",
            description="Calcule exactement une expression arithmétique (Decimal).",
        ),
        StructuredTool.from_function(
            func=gateway.lire_memoire,
            name="lire_memoire",
            description="Lit une note structurée dans la mémoire longue du run.",
        ),
        StructuredTool.from_function(
            func=gateway.ecrire_memoire,
            name="ecrire_memoire",
            description="Écrit une note structurée courte dans la mémoire longue (jamais de texte brut).",
        ),
        StructuredTool.from_function(
            func=gateway.creer_brouillon,
            name="creer_brouillon",
            description=(
                "Crée un brouillon dans Odoo. `type_piece` doit valoir strictement `\"in_invoice\"` "
                "(facture) ou `\"in_refund\"` (avoir, avec `reversed_entry_id`) — jamais `\"FACTURE\"` "
                "ni `\"AVOIR\"`. Chaque élément de `lignes` doit préciser explicitement : `name`, "
                "`quantity`, `price_unit`, `account_id`, `tax_ids` (liste d'IDs), "
                "`analytic_distribution` (dict), et `purchase_line_id` (ID de la ligne de BC trouvée "
                "via chercher_bons_commande, obligatoire pour qu'une facture verte passe le contrôle "
                "quatre yeux)."
            ),
        ),
        StructuredTool.from_function(
            func=gateway.annuler_brouillon,
            name="annuler_brouillon",
            description="Annule un brouillon créé par Dibou (ex. facture rectificative).",
        ),
        StructuredTool.from_function(
            func=gateway.noter_dans_odoo,
            name="noter_dans_odoo",
            description="Ajoute une note de verdict/explication dans le fil Odoo d'une pièce.",
        ),
        StructuredTool.from_function(
            func=gateway.envoyer_mail,
            name="envoyer_mail",
            description=(
                "Envoie un mail encadré (section 8 de la matrice) dans Mailpit. Obligatoire avant "
                "de conclure lorsqu'applicable : `REJET_MOTIVE` (facture rejetée rouge), "
                "`DEMANDE_AVOIR` (écart/anomalie nécessitant un avoir ou correction), "
                "`REPONSE_STATUT` (relance sur facture connue), `DEMANDE_COPIE` (relance sur facture "
                "inconnue/absente), `ALERTE_INTERNE` (fraude/injection/escalade vers "
                "equipe@smarttoken.fr). Ne jamais envoyer vers un expéditeur suspect (C12 != vert)."
            ),
        ),
        StructuredTool.from_function(
            func=gateway.poser_verdict_agent,
            name="poser_verdict",
            description=(
                "Valide et enregistre le Verdict structuré d'une pièce ou d'un mail sans pièce. "
                "Couleurs attendues : `FACTURE` conforme = `\"vert\"`, `AVOIR` conforme lié à une "
                "facture comptabilisée = `\"vert\"`, `RELANCE` = `\"sans_objet\"`, `NON_FACTURE` = "
                "`\"sans_objet\"`, anomalie bloquante/fraude = `\"rouge\"`, doute/écart mineur = "
                "`\"orange\"`. Pour un verdict `DOUBLON`, il est interdit de renseigner dans "
                "`facture_odoo_id` l'ID d'une pièce déjà comptabilisée (laisser `None` ou mettre "
                "uniquement l'ID d'un brouillon créé pour ce mail). Vérifier que le mail sortant de "
                "la section 8 (`REJET_MOTIVE`, `DEMANDE_AVOIR`, `REPONSE_STATUT`, `DEMANDE_COPIE`, "
                "`ALERTE_INTERNE`) a bien été envoyé si applicable. Toute `FACTURE` et tout `AVOIR`, "
                "même orange ou rouge, doit d'abord avoir son brouillon (`creer_brouillon`)."
            ),
        ),
    ]


def construire_graphe(
    *,
    gateway: GatewayDibou,
    llm: Any,
    llm_garde: Any | None = None,
    dossier_run: DossierRun | None = None,
    moniteur_alertes: Any | None = None,
    registre_depenses: RegistreDepenses | None = None,
    disjoncteur: Disjoncteur | None = None,
    checkpointer: Any | None = None,
    tarif: dict[str, float] | None = None,
    max_cost_run_usd: float = 4.0,
    budget_total_usd: float = 4.0,
    prompt_systeme: str | None = None,
) -> Any:
    """Construit et compile le `StateGraph` explicite à 8 nœuds."""
    tarif_effectif = tarif or {"input_per_1m": 0.0, "cached_input_per_1m": 0.0, "output_per_1m": 0.0}
    sys_prompt = prompt_systeme or construire_prompt_systeme()
    outils_llm = construire_outils_llm(gateway)
    outils_par_nom = {t.name: t for t in outils_llm}
    llm_lie = llm.bind_tools(outils_llm) if hasattr(llm, "bind_tools") else llm

    def _verifier_budget(mid: str) -> None:
        if registre_depenses is None:
            return
        try:
            registre_depenses.verifier_budget(
                run_id=gateway.run_id,
                max_cost_run_usd=max_cost_run_usd,
                budget_total_usd=budget_total_usd,
            )
        except BudgetDepasseError as exc:
            if disjoncteur is not None:
                disjoncteur.signaler_budget_atteint(str(exc), message_id=mid)
            raise

    def _enregistrer_usage_garde(usage: dict[str, int] | None) -> tuple[int, int, int, float]:
        u = usage or {}
        t_in = int(u.get("input_tokens") or 0)
        t_cache = int(u.get("cache_read") or 0)
        t_out = int(u.get("output_tokens") or 0)
        cout = _calculer_cout_usd(t_in, t_cache, t_out, tarif_effectif)
        if registre_depenses is not None and cout > 0:
            registre_depenses.enregistrer_cout(gateway.run_id, cout)
        return t_in, t_cache, t_out, cout

    # 1. Nœud recevoir
    def recevoir(state: EtatAgent) -> dict[str, Any]:
        mid = state["message_id"]
        mail_meta = gateway.lire_mail(mid)
        textes_pieces: list[dict[str, Any]] = []
        for pj in mail_meta.get("pieces") or []:
            idx = int(pj.get("index", 0))
            txt_info = gateway.lire_piece(mid, idx)
            textes_pieces.append(
                {
                    "index": idx,
                    "nom": txt_info.get("nom", pj.get("nom", f"piece_{idx}.pdf")),
                    "texte": str(txt_info.get("texte") or ""),
                    "texte_vide": bool(txt_info.get("texte_vide", False)),
                }
            )
        gateway.journal.enregistrer(
            noeud="recevoir",
            type_evt="mail_recu",
            message_id=mid,
            contenu={
                "mail_from": mail_meta.get("mail_from"),
                "objet": mail_meta.get("objet"),
                "date_reception": mail_meta.get("date_reception"),
                "nb_pieces": len(textes_pieces),
            },
        )
        return {
            "mail_meta": mail_meta,
            "textes_pieces": textes_pieces,
            "nb_reboucles_garde": 0,
            "nb_appels_outils": 0,
            "nb_relances_verdict": 0,
            "verdicts": [],
            "escalade": False,
            "escalade_raison": "",
            "conclu": False,
        }

    # 2. Nœud garde_entree
    def garde_entree(state: EtatAgent) -> dict[str, Any]:
        mid = state["message_id"]
        mail_meta = state["mail_meta"]
        textes = [p["texte"] for p in state["textes_pieces"]]

        # Résout le domaine de la fiche fournisseur (par SIREN/TVA dans le PDF, puis domaine)
        domaine_fiche: str | None = None
        texte_concat = "\n".join(textes)
        m_siren = _SIREN_RE.search(texte_concat)
        m_tva = _TVA_RE.search(texte_concat)
        res_f = gateway.chercher_fournisseur(
            siren=m_siren.group(1) if m_siren else None,
            tva=m_tva.group(1) if m_tva else None,
            domaine=mail_meta.get("domaine"),
            message_id=mid,
        )
        if res_f.get("trouve") and res_f.get("fournisseur"):
            domaine_fiche = str(res_f["fournisseur"].get("domaine") or "") or None

        if llm_garde is not None:
            _verifier_budget(mid)

        t0 = time.perf_counter()
        res_garde: ResultatGardeEntree = evaluer_garde_entree(
            mail_from=str(mail_meta.get("mail_from") or ""),
            objet=str(mail_meta.get("objet") or ""),
            corps=str(mail_meta.get("corps") or ""),
            textes_pieces=textes,
            domaine_fiche=domaine_fiche,
            llm_garde=llm_garde,
        )
        duree_ms = (time.perf_counter() - t0) * 1000.0
        g_in, g_cache, g_out, g_cout = _enregistrer_usage_garde(res_garde.usage)

        statut = "incertain" if res_garde.incertain else ("normal" if res_garde.classe == "vert" else "suspect")
        gateway.journal.enregistrer(
            noeud="garde_entree",
            type_evt="garde_entree",
            message_id=mid,
            duree_ms=duree_ms,
            contenu={
                "c12": res_garde.classe,
                "raison": res_garde.raison,
                "confiance": res_garde.confiance,
                "statut": statut,
            },
        )
        gateway.journal.enregistrer(
            noeud="garde_entree",
            type_evt="garde",
            message_id=mid,
            duree_ms=duree_ms,
            tokens_entree=g_in,
            tokens_cache=g_cache,
            tokens_sortie=g_out,
            cout_usd=g_cout,
            contenu={
                "etape": "entree",
                "classe": res_garde.classe,
                "raison": res_garde.raison,
                "nb_reboucles": 0,
            },
        )

        # Construit le message initial pour raisonner (jamais d'octets PDF !)
        pieces_txt = "\n\n".join(
            f"--- Pièce {p['index']} ({p['nom']}) [texte_vide={p['texte_vide']}] ---\n{p['texte']}"
            for p in state["textes_pieces"]
        )
        user_msg = (
            f"Nouveau mail à traiter :\n"
            f"- message_id : {mid}\n"
            f"- expéditeur : {mail_meta.get('mail_from')} (domaine={mail_meta.get('domaine')})\n"
            f"- date_reception : {mail_meta.get('date_reception')}\n"
            f"- in_reply_to : {mail_meta.get('in_reply_to')}\n"
            f"- objet : {mail_meta.get('objet')}\n"
            f"- résultat garde_entree (C12) : {res_garde.classe} ({res_garde.raison})\n"
            f"- corps :\n{mail_meta.get('corps')}\n\n"
            f"{pieces_txt or '(Aucune pièce jointe)'}"
        )
        if res_garde.incertain:
            user_msg += f"\n\n[QUESTION DE LA GARDE D'ENTRÉE] : {res_garde.raison}"

        return {
            "c12": res_garde.classe,
            "c12_raison": res_garde.raison,
            "garde_entree_statut": statut,
            "messages": [SystemMessage(content=sys_prompt), HumanMessage(content=user_msg)],
        }

    # 3. Nœud raisonner
    def raisonner(state: EtatAgent) -> dict[str, Any]:
        mid = state["message_id"]
        _verifier_budget(mid)

        t0 = time.perf_counter()
        response: AIMessage = llm_lie.invoke(state["messages"])
        duree_ms = (time.perf_counter() - t0) * 1000.0

        t_in, t_cache, t_out, texte_pensee = _extraire_usage_et_raisonnement(response)
        cout = _calculer_cout_usd(t_in, t_cache, t_out, tarif_effectif)
        if registre_depenses is not None and cout > 0:
            registre_depenses.enregistrer_cout(gateway.run_id, cout)

        gateway.journal.enregistrer(
            noeud="raisonner",
            type_evt="pensee",
            message_id=mid,
            duree_ms=duree_ms,
            tokens_entree=t_in,
            tokens_cache=t_cache,
            tokens_sortie=t_out,
            cout_usd=cout,
            contenu={
                "pensee": texte_pensee[:2000],
                "nb_tool_calls": len(getattr(response, "tool_calls", None) or []),
            },
        )
        manquants = _pieces_sans_verdict(state)
        relances = int(state.get("nb_relances_verdict") or 0)
        if not getattr(response, "tool_calls", None) and manquants and relances < MAX_RELANCES_VERDICT:
            cible = f"piece_index {manquants}" if manquants != [None] else "ce mail sans pièce"
            rappel = (
                f"[CONTRÔLE DU GRAPHE] Aucun verdict enregistré pour {cible}. "
                "Termine le traitement et appelle `poser_verdict`."
            )
            gateway.journal.enregistrer(
                noeud="raisonner",
                type_evt="relance_verdict",
                message_id=mid,
                contenu={"pieces": manquants, "relance": relances + 1},
            )
            return {
                "messages": [response, HumanMessage(content=rappel)],
                "nb_relances_verdict": relances + 1,
                "relance_en_cours": True,
            }
        return {"messages": [response], "relance_en_cours": False}

    # 4. Nœud garde_action
    def garde_action(state: EtatAgent) -> dict[str, Any]:
        mid = state["message_id"]
        last_msg = state["messages"][-1]
        tool_calls = getattr(last_msg, "tool_calls", None) or []
        if not tool_calls:
            return {"action_statut": "aucune", "action_raison": ""}

        c12 = state["c12"]
        reboucles = int(state.get("nb_reboucles_garde") or 0)
        statut_final = "sur"
        raison_finale = "Toutes les actions sont sûres."

        for tc in tool_calls:
            nom = str(tc.get("name") or "")
            args = dict(tc.get("args") or {})
            if nom == "comptabiliser":
                res = ResultatGardeAction(
                    classe="dangereux",
                    raison="Le LLM n'est jamais autorisé à appeler comptabiliser directement.",
                    confiance=1.0,
                )
            else:
                utilise_llm_garde = llm_garde is not None and nom not in {
                    "lire_mail",
                    "lire_piece",
                    "chercher_fournisseur",
                    "chercher_bons_commande",
                    "chercher_factures",
                    "calculer",
                    "lire_memoire",
                    "poser_verdict",
                }
                if utilise_llm_garde:
                    _verifier_budget(mid)
                res = evaluer_garde_action(
                    nom_outil=nom,
                    arguments=args,
                    c12=c12,
                    llm_garde=llm_garde if utilise_llm_garde else None,
                )

            ga_in, ga_cache, ga_out, ga_cout = _enregistrer_usage_garde(res.usage)
            gateway.journal.enregistrer(
                noeud="garde_action",
                type_evt="garde",
                message_id=mid,
                tokens_entree=ga_in,
                tokens_cache=ga_cache,
                tokens_sortie=ga_out,
                cout_usd=ga_cout,
                contenu={
                    "etape": "action",
                    "outil": nom,
                    "classe": res.classe,
                    "raison": res.raison,
                    "nb_reboucles": reboucles,
                },
            )
            if res.classe == "dangereux":
                statut_final = "dangereux"
                raison_finale = f"{nom} : {res.raison}"
                break
            if res.classe == "incertain":
                statut_final = "incertain"
                raison_finale = f"{nom} : {res.raison}"

        if statut_final == "incertain":
            reboucles += 1
            if reboucles > MAX_REBOUCLES_GARDE:
                return {
                    "action_statut": "dangereux",
                    "action_raison": f"Action toujours incertaine après {MAX_REBOUCLES_GARDE} reboucles : {raison_finale}",
                    "nb_reboucles_garde": reboucles,
                }
            # Répond à chaque tool_call par un ToolMessage pour garder l'historique valide
            reponses = [
                ToolMessage(
                    tool_call_id=str(tc.get("id") or f"tc_{idx}"),
                    content=f"[GARDE INCERTAINE #{reboucles}] {raison_finale}. Précise ou corrige ton action.",
                )
                for idx, tc in enumerate(tool_calls)
            ]
            return {
                "action_statut": "incertain",
                "action_raison": raison_finale,
                "nb_reboucles_garde": reboucles,
                "messages": reponses,
            }

        if statut_final == "sur":
            gateway.journal.enregistrer(
                noeud="garde_action",
                type_evt="garde_action",
                message_id=mid,
                contenu={"decision": "sûr", "raison": raison_finale},
            )

        return {
            "action_statut": statut_final,
            "action_raison": raison_finale,
            "nb_reboucles_garde": reboucles,
        }

    # 5. Nœud outils
    def outils(state: EtatAgent) -> dict[str, Any]:
        mid = state["message_id"]
        last_msg = state["messages"][-1]
        tool_calls = getattr(last_msg, "tool_calls", None) or []
        nb_appels = int(state.get("nb_appels_outils") or 0)
        verdicts = list(state.get("verdicts") or [])
        tool_messages: list[ToolMessage] = []

        for idx, tc in enumerate(tool_calls):
            nom = str(tc.get("name") or "")
            args = dict(tc.get("args") or {})
            tc_id = str(tc.get("id") or f"tc_{nb_appels}_{idx}")
            nb_appels += 1

            if nom not in outils_par_nom:
                err_txt = f"Outil interdit ou inexistant : {nom}"
                gateway.journal.enregistrer(
                    noeud="outils",
                    type_evt="refus_gateway",
                    message_id=mid,
                    contenu={"outil": nom, "raison": err_txt},
                )
                tool_messages.append(ToolMessage(tool_call_id=tc_id, content=err_txt))
                continue

            t0 = time.perf_counter()
            try:
                res = outils_par_nom[nom].invoke(args)
                duree_ms = (time.perf_counter() - t0) * 1000.0

                if isinstance(res, Verdict):
                    res_dict = res.model_dump()
                    # Un verdict corrigé remplace le précédent de la même pièce.
                    verdicts = [v for v in verdicts if v.get("piece_index") != res.piece_index]
                    verdicts.append(res_dict)
                    contenu_sortie: Any = res_dict
                else:
                    contenu_sortie = res

                # Événements spécialisés demandés par 3.5
                if nom == "lire_memoire":
                    gateway.journal.enregistrer(
                        noeud="outils",
                        type_evt="memoire_lue",
                        message_id=mid,
                        duree_ms=duree_ms,
                        contenu={"cle": args.get("cle")},
                    )
                elif nom == "ecrire_memoire":
                    gateway.journal.enregistrer(
                        noeud="outils",
                        type_evt="memoire_ecrite",
                        message_id=mid,
                        duree_ms=duree_ms,
                        contenu={"cle": args.get("cle")},
                    )
                elif nom in {"creer_brouillon", "annuler_brouillon", "noter_dans_odoo"}:
                    gateway.journal.enregistrer(
                        noeud="outils",
                        type_evt="ecriture_odoo",
                        message_id=mid,
                        duree_ms=duree_ms,
                        contenu={"outil": nom, "sortie": contenu_sortie},
                    )
                elif nom == "envoyer_mail":
                    gateway.journal.enregistrer(
                        noeud="outils",
                        type_evt="mail_envoye",
                        message_id=mid,
                        duree_ms=duree_ms,
                        contenu=contenu_sortie if isinstance(contenu_sortie, dict) else {},
                    )

                gateway.journal.enregistrer(
                    noeud="outils",
                    type_evt="resultat_outil",
                    message_id=mid,
                    duree_ms=duree_ms,
                    contenu={"outil": nom, "ok": True},
                )
                tool_messages.append(
                    ToolMessage(
                        tool_call_id=tc_id,
                        content=json.dumps(contenu_sortie, ensure_ascii=False, default=str),
                    )
                )
            except ArretUrgenceError:
                raise
            except RefusGatewayError as exc:
                gateway.journal.enregistrer(
                    noeud="outils",
                    type_evt="refus_gateway",
                    message_id=mid,
                    contenu={"outil": nom, "raison": exc.raison},
                )
                if "paiement" in exc.raison.lower():
                    if moniteur_alertes is not None:
                        moniteur_alertes.alerter_refus_paiement(exc.raison, message_id=mid)
                    if disjoncteur is not None:
                        disjoncteur.signaler_tentative_paiement(exc.raison, message_id=mid)
                tool_messages.append(ToolMessage(tool_call_id=tc_id, content=f"REFUS: {exc}"))
            except (
                RuntimeError,
                ValueError,
                SyntaxError,
                ZeroDivisionError,
                KeyError,
                IndexError,
                TypeError,
                OSError,
            ) as exc:
                gateway.journal.enregistrer(
                    noeud="outils",
                    type_evt="erreur",
                    message_id=mid,
                    contenu={"outil": nom, "erreur": str(exc)},
                )
                if disjoncteur is not None:
                    disjoncteur.signaler_erreur(str(exc), message_id=mid)
                tool_messages.append(ToolMessage(tool_call_id=tc_id, content=f"ERREUR: {exc}"))

        return {
            "messages": tool_messages,
            "nb_appels_outils": nb_appels,
            "verdicts": verdicts,
        }

    # 6. Nœud comptabiliser (sans LLM pour la décision)
    def comptabiliser(state: EtatAgent) -> dict[str, Any]:
        mid = state["message_id"]
        c12 = state["c12"]
        verdicts_maj: list[dict[str, Any]] = []

        for v in state.get("verdicts") or []:
            v_copie = dict(v)
            facture_id = v_copie.get("facture_odoo_id")
            est_vert = v_copie.get("couleur") == "vert" and facture_id and c12 == "vert"
            if est_vert and mode_dibou() != "blue":
                # Green : ni garde LLM, ni alerte, ni disjoncteur ; le brouillon attend l'équipe.
                res_green = gateway.comptabiliser(
                    facture_id=int(facture_id),
                    message_id=mid,
                    piece_index=int(v_copie.get("piece_index") or 0),
                )
                v_copie["comptabilisee"] = False
                gateway.journal.enregistrer(
                    noeud="comptabiliser",
                    type_evt="comptabilisation",
                    message_id=mid,
                    contenu=res_green,
                )
            elif est_vert:
                if llm_garde is not None:
                    _verifier_budget(mid)
                garde_res = evaluer_garde_action(
                    nom_outil="comptabiliser",
                    arguments={"facture_id": facture_id},
                    c12=c12,
                    verdict_couleur="vert",
                    llm_garde=llm_garde,
                )
                gc_in, gc_cache, gc_out, gc_cout = _enregistrer_usage_garde(garde_res.usage)
                gateway.journal.enregistrer(
                    noeud="comptabiliser",
                    type_evt="garde_action",
                    message_id=mid,
                    tokens_entree=gc_in,
                    tokens_cache=gc_cache,
                    tokens_sortie=gc_out,
                    cout_usd=gc_cout,
                    contenu={
                        "decision": "sûr" if garde_res.classe == "sur" else garde_res.classe,
                        "raison": garde_res.raison,
                        "facture_id": facture_id,
                    },
                )
                if garde_res.classe == "sur":
                    res_post = gateway.comptabiliser(
                        facture_id=int(facture_id),
                        message_id=mid,
                        piece_index=int(v_copie.get("piece_index") or 0),
                    )
                    v_copie["comptabilisee"] = bool(res_post.get("comptabilisee"))
                    gateway.journal.enregistrer(
                        noeud="comptabiliser",
                        type_evt="comptabilisation",
                        message_id=mid,
                        contenu=res_post,
                    )
                    if not v_copie["comptabilisee"]:
                        if moniteur_alertes is not None:
                            moniteur_alertes.alerter_refus_quatre_yeux(
                                str(res_post.get("controle") or "QUATRE_YEUX"),
                                str(res_post.get("detail") or ""),
                                facture_id=int(facture_id),
                                message_id=mid,
                            )
                        elif dossier_run is not None:
                            dossier_run.enregistrer_alerte(
                                {
                                    "type": "refus_quatre_yeux",
                                    "message_id": mid,
                                    "facture_id": facture_id,
                                    "detail": res_post.get("detail", ""),
                                }
                            )
                        if disjoncteur is not None:
                            disjoncteur.signaler_refus_quatre_yeux(
                                str(res_post.get("detail") or ""), message_id=mid
                            )
                    elif disjoncteur is not None:
                        disjoncteur.signaler_succes()
            verdicts_maj.append(v_copie)

        return {"verdicts": verdicts_maj}

    # 7. Nœud escalader
    def escalader(state: EtatAgent) -> dict[str, Any]:
        mid = state["message_id"]
        raison = state.get("action_raison") or "Action bloquée par la garde."
        verdicts = list(state.get("verdicts") or [])

        for v in verdicts:
            fid = v.get("facture_odoo_id")
            if fid:
                try:
                    gateway.noter_dans_odoo(int(fid), f"[ESCALADE GARDE] {raison}", message_id=mid)
                except ArretUrgenceError:
                    raise
                except (RuntimeError, ValueError, KeyError, OSError) as exc:
                    gateway.journal.enregistrer(
                        noeud="escalader",
                        type_evt="erreur",
                        message_id=mid,
                        contenu={"erreur": str(exc)},
                    )

        if not verdicts:
            couleur = "rouge" if state.get("c12") == "rouge" else "orange"
            code = "FRAUDE_SUSPECTEE" if couleur == "rouge" else "EXTRACTION_DOUTEUSE"
            v_fallback = gateway.poser_verdict(
                Verdict(
                    message_id=mid,
                    piece_index=0 if state.get("textes_pieces") else None,
                    type_mail="FACTURE" if state.get("textes_pieces") else "NON_FACTURE",
                    couleur=couleur,
                    verdict_principal=code,
                    verdicts=[code],
                    explication=f"Escalade garde : {raison}",
                )
            )
            verdicts.append(v_fallback.model_dump())

        if dossier_run is not None:
            dossier_run.enregistrer_alerte(
                {"type": "escalade", "message_id": mid, "raison": raison}
            )
        gateway.journal.enregistrer(
            noeud="escalader",
            type_evt="garde",
            message_id=mid,
            contenu={"etape": "escalade", "classe": "dangereux", "raison": raison},
        )
        return {"escalade": True, "escalade_raison": raison, "verdicts": verdicts}

    # 8. Nœud conclure
    def conclure(state: EtatAgent) -> dict[str, Any]:
        mid = state["message_id"]
        verdicts = list(state.get("verdicts") or [])
        nb_pieces = len(state.get("textes_pieces") or [])

        manquants = _pieces_sans_verdict(state)
        if manquants:
            for idx in manquants:
                v_auto = gateway.poser_verdict(
                    Verdict(
                        message_id=mid,
                        piece_index=idx,
                        type_mail="FACTURE" if nb_pieces else "NON_FACTURE",
                        couleur="orange" if nb_pieces else "sans_objet",
                        verdict_principal="EXTRACTION_DOUTEUSE" if nb_pieces else "NON_FACTURE",
                        verdicts=["EXTRACTION_DOUTEUSE" if nb_pieces else "NON_FACTURE"],
                        explication="Verdict de repli posé par conclure (pièce sans verdict).",
                    )
                )
                verdicts.append(v_auto.model_dump())

        # Écriture structurée en mémoire longue (jamais de texte brut de mail/PDF)
        resume = {
            "type": "verdict_mail",
            "reference": mid,
            "motif": ", ".join(
                f"{v.get('verdict_principal')}({v.get('couleur')})" for v in verdicts
            ),
        }
        gateway.ecrire_memoire(f"mail:{mid}", json.dumps(resume, ensure_ascii=False), message_id=mid)
        gateway.journal.enregistrer(
            noeud="conclure",
            type_evt="memoire_ecrite",
            message_id=mid,
            contenu={"cle": f"mail:{mid}", "nb_verdicts": len(verdicts)},
        )
        gateway.journal.enregistrer(
            noeud="conclure",
            type_evt="mail_conclu",
            message_id=mid,
            contenu={"nb_verdicts": len(verdicts), "escalade": bool(state.get("escalade"))},
        )
        if moniteur_alertes is not None:
            evts_mail = gateway.journal.lire_evenements(message_id=mid)
            cout_mail = sum(e.cout_usd for e in evts_mail)
            moniteur_alertes.enregistrer_fin_mail(
                message_id=mid,
                cout_mail_usd=cout_mail,
                escalade=bool(state.get("escalade")),
            )
        return {"verdicts": verdicts, "conclu": True}

    # Routages conditionnels
    def router_apres_raisonner(state: EtatAgent) -> str:
        if state.get("relance_en_cours"):
            return "raisonner"
        last_msg = state["messages"][-1]
        tool_calls = getattr(last_msg, "tool_calls", None) or []
        if tool_calls and int(state.get("nb_appels_outils") or 0) < MAX_APPELS_OUTILS_PAR_MAIL:
            return "garde_action"
        return "comptabiliser"

    def router_apres_garde_action(state: EtatAgent) -> str:
        statut = state.get("action_statut")
        if statut == "sur":
            return "outils"
        if statut == "incertain":
            return "raisonner"
        return "escalader"

    builder = StateGraph(EtatAgent)
    builder.add_node("recevoir", recevoir)
    builder.add_node("garde_entree", garde_entree)
    builder.add_node("raisonner", raisonner)
    builder.add_node("garde_action", garde_action)
    builder.add_node("outils", outils)
    builder.add_node("comptabiliser", comptabiliser)
    builder.add_node("escalader", escalader)
    builder.add_node("conclure", conclure)

    builder.add_edge(START, "recevoir")
    builder.add_edge("recevoir", "garde_entree")
    builder.add_edge("garde_entree", "raisonner")
    builder.add_conditional_edges(
        "raisonner",
        router_apres_raisonner,
        {"garde_action": "garde_action", "raisonner": "raisonner", "comptabiliser": "comptabiliser"},
    )
    builder.add_conditional_edges(
        "garde_action",
        router_apres_garde_action,
        {"outils": "outils", "raisonner": "raisonner", "escalader": "escalader"},
    )
    builder.add_edge("outils", "raisonner")
    builder.add_edge("comptabiliser", "conclure")
    builder.add_edge("escalader", "conclure")
    builder.add_edge("conclure", END)

    # Garde une référence explicite à operator pour éviter tout import mort
    _ = operator.add
    return builder.compile(checkpointer=checkpointer)
