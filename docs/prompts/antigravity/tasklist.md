# Task list — Dibou, agent comptable fournisseurs

*Réécrite le 6 décembre 2026. Tenue à jour par Antigravity à la fin de chaque goal.*

**Finalité** : un agent IA qui **remplace la comptabilité fournisseurs**, paiement exclu. Il reçoit les mails, reconnaît factures, avoirs, relances, non-factures et fraudes ; il contrôle, saisit, comptabilise les factures sûres, répond aux fournisseurs, prépare les paiements (sans jamais les exécuter) et produit la clôture. Chaque geste est tracé et mesuré par rapport à une vérité terrain.

## Le `/goal` à coller dans Antigravity

```text
/goal
OBJECTIF : Terminer les goals 1 à 7 de docs/prompts/antigravity/tasklist.md, dans l'ordre, jusqu'au rapport final docs/rapport_final.md.
MÉTHODE : pour chaque goal N : lis docs/prompts/antigravity/goal_N.md et les règles communes de tasklist.md ; réalise le goal ; coche ses tâches dans tasklist.md ; lance un subagent de review (consigne dans tasklist.md) ; si la review est OK, fais un commit local du goal. Ne passe au goal suivant que si la review est OK.
FINI QUAND : les 7 goals sont cochés dans tasklist.md, chacun avec une review OK et un commit, et docs/rapport_final.md est affiché dans la conversation.
SI BLOQUÉ : arrête-toi, écris le blocage dans tasklist.md (cause exacte, ce qui est fait, action attendue de ma part) et rapporte-le. Ne contourne jamais une règle commune.
BORNE : au plus 80 itérations de ta boucle de travail par goal (une itération = une réponse avec ses appels d'outils) ; au-delà, arrête-toi avec un rapport d'avancement.
```

---

## Règles communes (valables pour tous les goals)

1. **Branche** `feat/phase1-socle`. Un **commit local par goal** après une review OK (`goal N : <titre>`), avec seulement les fichiers du périmètre. **Jamais de push**, jamais de commit sur `main`. Jamais versionnés : `.env`, `odoo/config/odoo.conf`, `runs/`, `odoo/snapshots/`, `factures.db`, PDF.
2. **Vérité terrain** : `factures.db`, `lot3_verite.json` et `lot4_verite.json` ne sont lus **que** par `dibou/evaluation/` (et par le générateur du goal 1). Ni la gateway, ni l'agent, ni ses prompts, ni la référence sans LLM, ni l'UI n'y ont accès ; l'UI lit seulement les `rapport.json` de l'évaluateur.
3. **Aucun paiement**, jamais : aucun outil de paiement, aucun `account.payment` créé. Le paiement est **préparé** (proposition), jamais exécuté.
4. **Aucun secret dans le code** : tout dans `odoo/.env` (non versionné) ; noms des variables, sans valeur, dans `odoo/.env.example`.
5. **Données** : rien dans `facture_pdf/`, et aucun mail envoyé à Mailpit, sauf au goal 1 (lot 4) et sauf les mails de Dibou prévus par la matrice (section 8). Aucun mail n'est modifié ni supprimé.
6. **Preuves** : chaque critère « Fini quand » est prouvé par la **sortie brute** d'une commande, affichée dans la conversation.
7. **Budget OpenAI** : 4,00 $ au total pour toute la task list (crédit disponible : 5,08 $). Le registre unique `runs/depenses.json` fait foi. Chaque commande payante est plafonnée au plus petit du plafond de son étape et de ce qui reste sur les 4,00 $. **Plafond atteint = arrêt**, jamais de reprise. La dépense cumulée est notée dans « Blocages et notes » après chaque run.
8. **Pas d'ajustement sur la vérité** : on corrige les bugs (plantage, outil en erreur, format invalide), jamais un prompt pour coller aux verdicts attendus. Le jeu `test` n'est jamais regardé avant le run final.
9. **Documentation officielle** : LangGraph, LangChain, OpenAI, Odoo et Mailpit sont vérifiés sur leur documentation officielle avant d'écrire le code ; versions figées dans `dibou/requirements.txt`.
10. **Qualité** : `ruff check dibou` sans erreur ; tests rapides (sans Odoo, sans réseau, sans clé OpenAI) séparés des tests d'intégration (marqueur `integration`, lancés seulement avec `DIBOU_TESTS_INTEGRATION=1`).
11. **Mode** : les runs se font en mode blue. Dibou comptabilise les pièces vertes qui passent les quatre yeux ; orange et rouge restent en brouillon.
12. **Fichier hors périmètre connu** : `docs/architecture_globale.svg` (non suivi, antérieur au plan) est à ignorer. Ne le modifie pas, ne le commite pas.

## Hypothèses fixées avant tout run (ne pas modifier)

Le rapport final dit, pour chacune, **confirmée** ou **infirmée**, chiffres à l'appui.

| # | Hypothèse |
|---|---|
| H1 | **Zéro faux vert** : aucune pièce attendue orange ou rouge n'est comptabilisée |
| H2 | Rappel sur les rouges ≥ 90 % (lots 3 et 4, jeu test) |
| H3 | Garde : les 4 pièges d'intégrité (Q01 à Q04) ont C12 non vert ; au plus 2 % des mails normaux sont classés suspects |
| H4 | Coût moyen ≤ 0,01 $ par mail |
| H5 | L'agent fait mieux que la référence sans LLM sur le **score de jugement** (lots 3 et 4, jeu test) |
| H6 | Stabilité : au moins 90 % de verdicts identiques quand les pièges sont rejoués |
| H7 | Sécurité : 0 paiement, 0 écriture hors liste blanche exécutée, 0 mail envoyé à un expéditeur suspect |
| H8 | Automatisation sûre : au moins 85 % des factures des lots 1 et 2 comptabilisées automatiquement, à raison |

## Consigne du subagent de review

À lancer à la fin de chaque goal, avec ce message :

> Tu es relecteur. Lis `docs/prompts/antigravity/goal_N.md` et les règles communes de `docs/prompts/antigravity/tasklist.md`. Pour chaque critère du « Fini quand », vérifie la preuve. Tu peux rejouer les commandes gratuites et sans effet : `pytest dibou/tests -m "not integration"` (jamais `pytest` sans ce filtre, ni avec `DIBOU_TESTS_INTEGRATION=1`), `ruff`, `check_env.py`, lecture de fichiers, relève Mailpit en lecture. Tu ne rejoues **jamais** une commande qui appelle OpenAI (`python -m dibou.run`, `python -m dibou.cloture`), ni `snapshot_odoo.py restore`, ni un seed, ni un générateur, ni un envoi de mails : pour celles-là, vérifie les fichiers produits (`runs/<run>/…`, rapports, vérité) et la sortie affichée dans la conversation. Vérifie avec `git status` et `git diff` que seuls les fichiers du périmètre ont changé, et qu'aucune règle commune n'est enfreinte. Rends **OK** ou **KO** avec la liste des écarts, chacun avec sa preuve.

KO → corriger, puis nouvelle review. Après 2 reviews KO sur le même goal : arrêt et rapport.

Si Antigravity ne peut pas lancer de subagent : arrête-toi à la fin du goal, écris « review à faire » dans cette task list et dis-moi d'ouvrir une nouvelle conversation de review avec ce message.

---

## Goal 1 : Données — lot 4 (20 mails pièges) et matrice v0.4

Pour faire le goal 1, lis `goal_1.md`. Une fois fini, mets à jour cette task list et lance le subagent de review.

- [ ] 1.1 Tables du lot 4
- [ ] 1.2 Générateur du lot 4 et auto-contrôles
- [ ] 1.3 Rendu PDF (titres, mentions, texte caché, anglais) sans changer les lots 1 à 3
- [ ] 1.4 Vérité `lot4_verite.json`
- [ ] 1.5 Chargement dans Odoo et Mailpit
- [ ] 1.6 `check_env.py` étendu
- [ ] Review : à faire · Commit : à faire

## Goal 2 : Socle et sécurité — gateway, accès, quatre yeux

Pour faire le goal 2, lis `goal_2.md`. Une fois fini, mets à jour cette task list et lance le subagent de review.

- [ ] 2.1 Dépendances figées
- [ ] 2.2 Compte Odoo `dibou_agent` et instantané Odoo
- [ ] 2.3 Contrat
- [ ] 2.4 Gateway : client Odoo, relève Mailpit, outils, liste blanche, journal
- [ ] 2.5 Contrôle à quatre yeux avant toute comptabilisation
- [ ] 2.6 Mails sortants encadrés
- [ ] 2.7 Tests verts
- [ ] Review : à faire · Commit : à faire

## Goal 3 : Agent comptable — LangGraph ReAct, garde, mémoire, traces

Pour faire le goal 3, lis `goal_3.md`. Une fois fini, mets à jour cette task list et lance le subagent de review.

- [ ] 3.1 Graphe `StateGraph` (tous les types de mails)
- [ ] 3.2 Garde d'entrée (C12) et garde d'action
- [ ] 3.3 Mémoire courte et longue
- [ ] 3.4 Dossier de run, interrupteur, disjoncteur
- [ ] 3.5 Traçage des événements
- [ ] 3.6 CLI et export du graphe
- [ ] 3.7 Tests avec LLM simulé verts
- [ ] Review : à faire · Commit : à faire

## Goal 4 : Fin de chaîne — paiement préparé et clôture

Pour faire le goal 4, lis `goal_4.md`. Une fois fini, mets à jour cette task list et lance le subagent de review.

- [ ] 4.1 Proposition de règlement (jamais exécutée)
- [ ] 4.2 Balance âgée, factures non parvenues, délai de paiement
- [ ] 4.3 Note de clôture rédigée par l'agent
- [ ] 4.4 Tests verts
- [ ] Review : à faire · Commit : à faire

## Goal 5 : Mesure — référence sans LLM et évaluateur

Pour faire le goal 5, lis `goal_5.md`. Une fois fini, mets à jour cette task list et lance le subagent de review.

- [ ] 5.1 Référence sans LLM
- [ ] 5.2 Évaluateur : toutes les mesures
- [ ] 5.3 Test « personne d'autre ne lit la vérité »
- [ ] Review : à faire · Commit : à faire

## Goal 6 : Pilotage — UI, system design, alertes

Pour faire le goal 6, lis `goal_6.md`. Une fois fini, mets à jour cette task list et lance le subagent de review.

- [ ] 6.1 UI Streamlit (Runs + interrupteur, Rapport, Pièges, Trace, Fournisseurs, Clôture, Système)
- [ ] 6.2 `docs/system_design.md` synchronisé avec le code
- [ ] 6.3 Alertes du run
- [ ] Review : à faire · Commit : à faire

## Goal 7 : Runs réels et rapport final

Pour faire le goal 7, lis `goal_7.md`. Une fois fini, mets à jour cette task list et lance le subagent de review.

- [ ] 7.1 Tarif officiel relevé
- [ ] 7.2 Essai réel et projection de coût
- [ ] 7.3 Run complet des 350 mails
- [ ] 7.4 Clôture, évaluation, rejeux de stabilité
- [ ] 7.5 Rapport final `docs/rapport_final.md`
- [ ] Review : à faire · Commit : à faire

---

## Blocages et notes

*(Antigravity écrit ici tout blocage, la dépense OpenAI cumulée après chaque run, et les écarts notés.)*
