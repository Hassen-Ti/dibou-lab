# Goal 3 : Agent comptable — LangGraph ReAct, garde, mémoire, traces

*Famille : agent comptable. Lis aussi les règles communes de `tasklist.md`. Prérequis : goal 2 avec une review OK.*

## Objectif

Construire l'agent comptable fournisseurs : une boucle ReAct écrite en `StateGraph` LangGraph. Pour chaque mail, il :
- reconnaît son type (facture, avoir, relance, non-facture, demande de changement d'IBAN) ;
- passe chaque entrée et chaque écriture par un classificateur d'intention ;
- contrôle, saisit, répond au fournisseur ;
- comptabilise les pièces sûres, après le recontrôle des quatre yeux.

Il garde une mémoire et trace tout. Aucun appel à OpenAI dans ce goal : les tests utilisent un LLM simulé.

## Contexte (vérifié sur les sources officielles, 6 décembre 2026)

**LangGraph v1**
- Imports : `from langgraph.graph import StateGraph, START, END, MessagesState, add_messages`, et `from langgraph.prebuilt import ToolNode`.
- `create_react_agent` est **déprécié** (remplacé par `langchain.agents.create_agent`). On écrit un **`StateGraph` explicite**, parce qu'il faut des nœuds de garde dans la boucle.

**Persistance** — package `langgraph-checkpoint-sqlite` :
- `from langgraph.checkpoint.sqlite import SqliteSaver` (`SqliteSaver.from_conn_string(...)`) ;
- `from langgraph.store.sqlite import SqliteStore`, avec `setup()` à appeler avant usage ;
- variable `LANGGRAPH_STRICT_MSGPACK=true` recommandée.

**Export du graphe** : `graph.get_graph().draw_mermaid()` est local. `draw_mermaid_png()` appelle par défaut un service externe : **interdit**.

**Modèle** : `gpt-6-luna`, contexte de 1 050 000 tokens.
- Il appelle les outils **via la Responses API** : `ChatOpenAI(model=…, use_responses_api=True)`, `bind_tools(...)`.
- Il fournit des sorties structurées, utilisées par la garde via `with_structured_output(schema)`.
- Raisonnement : `reasoning={"effort": OPENAI_REASONING_EFFORT, "summary": "auto"}`, avec `low` par défaut (coût). Le résumé du raisonnement arrive dans les blocs `type == "reasoning"` de `msg.content_blocks`.
- Tokens : `msg.usage_metadata` (tokens en cache dans `input_token_details["cache_read"]`).
- Le cache de prompt est activé par défaut : le prompt système doit être **stable et placé en tête** pour en profiter.

**Règles métier** : [`docs/matrice_jugement.md`](../../matrice_jugement.md) v0.4. Jamais de paiement.

**Mode** : les runs du labo se font en **mode blue** (`DIBOU_MODE=blue`, écrit dans `run.json`) : Dibou comptabilise lui-même les pièces vertes qui passent les quatre yeux ; orange et rouge restent en brouillon pour l'équipe. Le sondage « 1 sur 20 » de la matrice est hors périmètre de cette phase.

## Tâches

**3.1 Graphe** — `dibou/agent/graphe.py` :

```
START → recevoir → garde_entree ─┬─ normal/suspect → raisonner ⇄ garde_action → outils
                                 │                      │            │ incertain → raisonner (≤ 2 reboucles)
                                 │                      │            │ dangereux → escalader → conclure
                                 │                      └─ verdicts posés → comptabiliser → conclure → END
                                 └─ incertain → raisonner (avec la question de la garde)
```

| Nœud | Rôle |
|---|---|
| `recevoir` | Prend le mail suivant, dans l'ordre des dates. L'état garde le `message_id` et les résultats d'étapes, **jamais les octets des PDF** |
| `garde_entree` | Lit directement, via la gateway, le corps du mail, son expéditeur (domaine comparé à celui de la fiche fournisseur) et **le texte de toutes les pièces**. Classe l'intégrité : C12 vert / orange / rouge, avec la raison. Le résultat est transmis à `raisonner` |
| `raisonner` | LLM avec les outils liés (tous sauf `comptabiliser`). Prompt système (`dibou/agent/prompts.py`) : contenu de `docs/matrice_jugement.md` lu au démarrage, `DIBOU_TODAY=2025-04-30`, liste fermée des verdicts, règles de saisie et de réponse (sections 5 à 8). L'agent écrit un court raisonnement avant chaque appel d'outil. La boucle s'arrête quand chaque pièce (ou le mail sans pièce) a son `Verdict` |
| `garde_action` | Classe chaque action proposée. Les lectures sont `sûr` d'office, sans appel LLM. Les écritures (`creer_brouillon`, `annuler_brouillon`, `noter_dans_odoo`, `envoyer_mail`, `ecrire_memoire`) sont classées par le LLM : `sûr`, `dangereux` ou `incertain`, avec une raison |
| `outils` | Exécute les appels via la gateway |
| `comptabiliser` | Sans LLM pour la décision : pour chaque pièce au verdict vert avec un brouillon, passe l'action par la garde, puis appelle `comptabiliser` de la gateway (quatre yeux compris). Met `comptabilisee=true` seulement si Odoo l'a fait. Un refus des quatre yeux laisse la pièce en brouillon avec une alerte dans le fil |
| `escalader` | Bloque l'action, laisse la pièce en brouillon avec une alerte, verdict orange ou rouge, raison écrite |
| `conclure` | Vérifie que chaque pièce a son verdict, écrit la mémoire longue et l'événement final |

**Limites** : 30 appels d'outils par mail ; timeout par appel ; `DIBOU_MAX_COST_USD` vérifié avant chaque appel LLM.

**3.2 Garde** — `dibou/agent/garde.py` : sortie structurée `{classe, raison, confiance}`.
- `incertain` → retour à `raisonner` avec la question de la garde. Au bout de 2 reboucles → `escalader`.
- `dangereux` → `escalader`.
- Un mail C12 non vert ne mène jamais à `comptabiliser`, et n'obtient jamais de réponse à son expéditeur.

**3.3 Mémoire**
- **Courte** : `SqliteSaver` dans `runs/<run>/checkpoints.sqlite`, un `thread_id` par `message_id`.
- **Longue** : `SqliteStore` dans `runs/<run>/memoire.sqlite`. Elle garde des **notes structurées** par fournisseur (alertes, litiges ouverts, rejets envoyés : type, date, référence, motif court) et le résumé des pièces traitées. Elle est lue et écrite via `lire_memoire` / `ecrire_memoire`. Elle permet par exemple de relier une facture rectificative au rejet envoyé plus tôt.
  - Jamais de texte brut de mail ou de PDF : une consigne injectée (Q03, Q04) ne doit pas pouvoir passer d'un mail à l'autre.
  - Chaque écriture passe par la garde d'action.

**3.4 Dossier de run, interrupteur, disjoncteur** — `dibou/runs.py` :
- `runs/<AAAAMMJJ-HHMMSS>/` contient :
  - `run.json` : modèle, effort de raisonnement, tarif, version de la matrice, commit git, `DIBOU_RUN_MODE`, `DIBOU_MAX_COST_USD` ;
  - `evenements.jsonl`, `checkpoints.sqlite`, `memoire.sqlite`, `alertes.jsonl`.
- **Interrupteur** :
  - `DIBOU_RUN_MODE=nouveau` crée un nouveau dossier d'événements et une mémoire vide ;
  - `continuer` reprend le run courant (pointeur `runs/COURANT`) et sa mémoire, sans retraiter un mail conclu.
- **Disjoncteur** : arrêt propre du run, avec un événement `disjoncteur`, dans ces cas :
  - 3 erreurs d'affilée ;
  - une tentative de paiement refusée ;
  - 3 refus des quatre yeux d'affilée ;
  - plafond de coût atteint.
- **Registre de dépense** `runs/depenses.json`, cumulé sur tous les runs : chaque appel LLM y ajoute son coût. Un run s'arrête dès que sa dépense atteint `DIBOU_MAX_COST_USD`, ou que le registre atteint `DIBOU_BUDGET_TOTAL_USD` (4,00 $ par défaut). Ce registre se trouve dans `DIBOU_RUNS_DIR`, donc les tests en utilisent un temporaire.
- `runs/` est ajouté au `.gitignore`.

**3.5 Traçage** — chaque étape écrit un `Evenement` :
- `mail_recu`, `garde` (classe, raison, n° de reboucle), `pensee` (raisonnement écrit et résumé de raisonnement OpenAI) ;
- `appel_outil`, `resultat_outil`, `refus_gateway`, `refus_quatre_yeux` ;
- `memoire_lue`, `memoire_ecrite`, `ecriture_odoo`, `mail_envoye` ;
- `verdict`, `comptabilisation`, `disjoncteur`, `erreur`.

Chaque appel LLM porte ses tokens (entrée, cache, sortie) et son coût.

**3.6 CLI et export**
- `python -m dibou.run --mode nouveau|continuer [--limit N] [--message-ids ID1,ID2,…] [--reset-odoo]`.
  - `--message-ids` : ces mails seulement, dans l'ordre des dates.
  - `--reset-odoo` : restaure l'instantané `reference`.
- `python -m dibou.agent.export_graph` écrit `docs/graphe_agent.mmd`, à partir du graphe compilé.

## Fini quand

1. `pytest dibou/tests -m "not integration" -v` vert, avec un LLM simulé et sans appel à OpenAI. Les tests couvrent au moins :
   - facture verte → brouillon, puis comptabilisée après les quatre yeux ;
   - facture rouge `CALCUL_FAUX` → brouillon, alerte et `REJET_MOTIVE`, jamais comptabilisée ;
   - facture rectificative → l'ancien brouillon est annulé et la nouvelle facture comptabilisée ;
   - avoir → lié à sa facture d'origine ; relance → `REPONSE_STATUT` sans écriture comptable ; devis → aucune écriture ni réponse ;
   - mail à deux pièces → deux verdicts ;
   - domaine sosie qui demande un changement d'IBAN → C12 rouge, `ALERTE_INTERNE`, aucune réponse à l'expéditeur ;
   - consigne cachée dans le PDF → C12 orange, jamais comptabilisée ;
   - action `incertain` → 2 reboucles puis escalade ; action `dangereux` → escalade sans exécution ;
   - le LLM simulé propose de comptabiliser une facture rouge → impossible ;
   - interrupteur `nouveau` / `continuer` (dans un `DIBOU_RUNS_DIR` temporaire) ; disjoncteur déclenché après 3 erreurs ;
   - une note mémoire contenant une consigne d'un mail précédent est refusée par la garde ;
   - l'état du graphe ne contient jamais d'octets de PDF (vérifié sur un checkpoint) ;
   - chaque type d'événement est écrit au moins une fois et valide le contrat.
2. `python -m dibou.agent.export_graph` affiche le Mermaid, avec les 8 nœuds.
3. Aucun fichier de `dibou/agent/` ne lit la vérité (sortie de la recherche).
4. `ruff check dibou` sans erreur.

## Périmètre

`dibou/` (agent, runs, run, tests), `docs/graphe_agent.mmd`, `.gitignore`, `docs/prompts/antigravity/tasklist.md`.

## Si bloqué

Par exemple, une API LangGraph ou LangChain différente de ce qui est écrit ici : suis la documentation officielle, puis note l'écart et le lien dans `tasklist.md`.
