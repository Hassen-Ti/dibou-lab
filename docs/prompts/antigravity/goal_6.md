# Goal 6 : Pilotage — UI, system design, alertes

*Famille : pilotage. Lis aussi les règles communes de `tasklist.md`. Prérequis : goal 5 avec une review OK.*

## Objectif

Rendre le labo visible et lisible : une UI locale pour suivre les runs, les pièges, les traces, les échanges avec les fournisseurs et la clôture ; un system design qui reflète exactement le code ; des alertes pendant le run.

## Tâches

**6.1 UI Streamlit** — `dibou/ui/app.py`, lancée avec `streamlit run dibou/ui/app.py --server.address 127.0.0.1 --server.port 8501`.
- Elle lit `runs/` et les `rapport.json` de l'évaluateur.
- Elle ne lit **jamais** la vérité directement : attendus et obtenus viennent de `rapport.json`.
- Elle n'écrit ni dans Odoo, ni dans Mailpit.

| Page | Contenu |
|---|---|
| Runs | Liste des runs (date, mode, mails, coût, réussites, faux verts) ; **interrupteur** « Nouveau dossier d'événements + mémoire » / « Continuer le run courant » (même fonction que la CLI, `dibou/runs.py`) |
| Rapport | Hypothèses H1 à H8, faux verts en tête, les trois scores (jugement, saisie, action), coût, temps, appels d'outils, tokens par tâche réussie, agent contre référence sans LLM |
| Pièges | Les pièges des lots 3 et 4 présents dans le rapport : attendu, obtenu, critères, réussite ou échec, lien vers la trace ; absents du run = « non traité » |
| Trace | Chronologie d'un mail : garde, pensées, appels et résultats d'outils, refus de la gateway, quatre yeux, mémoire lue et écrite, écritures Odoo, mails envoyés, verdict ; tokens et coût par étape |
| Fournisseurs | Mails envoyés par Dibou (rejets, demandes d'avoir, réponses aux relances, alertes internes) et litiges ouverts |
| Clôture | Proposition de règlement (avec la mention « aucun paiement exécuté »), balance âgée, factures non parvenues, note de clôture |
| Système | Graphe de l'agent (`docs/graphe_agent.mmd`) et lien vers `docs/system_design.md`, sans service externe |

**6.2 System design** — `docs/system_design.md` :
1. **Vue système** : Mailpit, Odoo, gateway, agent, quatre yeux, clôture, référence, évaluateur, UI, `runs/`, avec qui lit et qui écrit quoi.
2. **Graphe de l'agent** : bloc Mermaid **identique** à `docs/graphe_agent.mmd`.
3. **Séquences** : une facture verte ; une facture rouge avec rejet motivé ; un avoir ; une relance ; une tentative de fraude.
4. **Contrat** : `MailEntrant`, outils, `Verdict`, `Evenement`.
5. **Sécurité** : liste blanche, quatre yeux, garde, disjoncteur, refus de paiement, vérité réservée à l'évaluateur.
6. **Architectures** : agent ReAct (implémenté) et référence sans LLM (implémentée) ; workflow fixe, appel LLM unique et multi-agents, conçus sur le même contrat et marqués « à venir ».

**6.3 Test de synchronisation** — `dibou/tests/test_system_design.py` régénère le Mermaid depuis le graphe compilé, et échoue s'il diffère du bloc de `docs/system_design.md` ou de `docs/graphe_agent.mmd`.

**6.4 Alertes du run** — pendant un run, `runs/<run>/alertes.jsonl` reçoit une ligne et la console affiche un message, dans ces cas :
- disjoncteur déclenché ;
- refus de paiement ;
- refus des quatre yeux ;
- coût d'un mail supérieur à 5 fois la moyenne courante ;
- taux d'escalade supérieur à 30 % sur les 20 derniers mails.

La page Runs les affiche.

## Fini quand

1. L'UI tourne. Chacune des 7 pages répond (sortie brute d'un test Streamlit `AppTest` ou d'une requête HTTP 200), sur un run simulé.
2. L'interrupteur de l'UI crée un nouveau dossier de run, testé dans un `DIBOU_RUNS_DIR` temporaire (le vrai `runs/COURANT` n'est jamais déplacé par un test) : contenu du dossier avant et après affiché.
3. `pytest dibou/tests/test_system_design.py -v` vert.
4. Un test déclenche chaque type d'alerte sur un run simulé.
5. `pytest dibou/tests -m "not integration" -v` vert ; `ruff check dibou` sans erreur.

## Périmètre

`dibou/ui/`, `dibou/alertes.py` (ou équivalent), `dibou/runs.py`, `dibou/agent/` et `dibou/gateway/` (branchement des alertes uniquement), `dibou/tests/`, `docs/system_design.md`, `docs/graphe_agent.mmd`, `dibou/requirements.txt` (si une dépendance d'affichage est nécessaire), `docs/prompts/antigravity/tasklist.md`.

## Si bloqué

Par exemple, si le graphe ne peut pas s'afficher sans service externe : affiche le Mermaid en texte et note-le dans `tasklist.md`.
