# Goal 7 : Runs réels et rapport final

*Famille : mesure. Lis aussi les règles communes de `tasklist.md`. Prérequis : goal 6 avec une review OK.*

## Objectif

Faire travailler l'agent pour de vrai, avec OpenAI, sur les 350 mails, puis produire **le rapport final** : ce que l'agent sait faire, ce qu'il rate, ce qu'il coûte, et s'il fait mieux que la référence sans LLM.

## Tâches

**Registre de dépense** — `runs/depenses.json`, unique pour toute la task list (hors `DIBOU_RUNS_DIR` de test). Chaque appel payant y ajoute son coût :
- chaque commande payante est lancée avec `DIBOU_MAX_COST_USD` = le plus petit du plafond de l'étape et de 4,00 $ moins la dépense déjà enregistrée ;
- plafond atteint = arrêt.

Tarif officiel relevé le 6 décembre 2026, par million de tokens jusqu'à 272 000 tokens d'entrée : entrée 0,10 $, entrée en cache 0,01 $, sortie 0,50 $. Le cache de prompt est activé par défaut.

**7.1 Tarif officiel**
- Relève le tarif de `gpt-6-luna` sur `https://developers.openai.com/api/docs/pricing` : entrée, entrée en cache, sortie, par million de tokens.
- Écris-le dans `dibou/tarifs.json`, avec l'URL et la date de relevé.
- Si le tarif n'est pas sur la page officielle : arrête-toi.
- `OPENAI_API_KEY` et `OPENAI_MODEL=gpt-6-luna` doivent être dans `odoo/.env`. Si la clé est absente : arrête-toi et demande-la.

**7.2 Essai réel et projection**
- Lance `python -m dibou.run --mode nouveau --reset-odoo --message-ids <…>` avec `DIBOU_MAX_COST_USD=0.60`, sur 6 mails :
  - les 3 premiers mails par date (lus avec `python -m dibou.gateway.mailpit --resume`) ;
  - `<fa-018-2025-0010@greenpack.com>` et `<fa-027-2025-0008@outillagepro.com>` (lot 3, jeu dev) ;
  - le mail Q13 du lot 4 (deux factures jointes). Relève son Message-ID toi-même dans la table `lot4_mails` : c'est une consultation de ta part, pas du code de l'agent.
- Puis `python -m dibou.evaluation runs/<run> --masquer-test`.
- **Projection** = coût moyen par mail × 350 × 1,5. Note-la dans « Blocages et notes ».
- Si la projection dépasse 2,50 $ : **arrête-toi** avant 7.3 et rapporte les chiffres.

**7.3 Run complet**
- `python odoo/scripts/snapshot_odoo.py restore`, puis `python -m dibou.run --mode nouveau --reset-odoo` avec `DIBOU_MAX_COST_USD=3.00`, sur les 350 mails, dans l'ordre des dates.
- Interrompu par le **plafond de coût** : arrêt définitif, jamais de `continuer` ; rapporte le nombre de mails conclus et la dépense.
- Interrompu par un **bug** (plantage, outil en erreur) : corrige le bug, puis relance en `--mode continuer`, qui reprend sans retraiter un mail conclu ni créer de doublon.
- À la fin : `python odoo/scripts/snapshot_odoo.py save --nom apres_run1`.

**7.4 Clôture, évaluation, stabilité**
- `python -m dibou.cloture runs/<run>`.
- `python -m dibou.evaluation runs/<run>` : rapport de l'agent, avec la comparaison à la référence du goal 5. C'est le premier affichage des jeux test ; avant ce point, toujours `--masquer-test`.
- **Stabilité**, seulement si le budget restant le permet, estimation comprise :
  - L'évaluateur liste dans `rapport.json` (champ `pieges_independants`) les pièges des lots 3 et 4 dont le résultat ne dépend pas des mails précédents.
  - Restaure l'instantané de référence et rejoue ces mails une fois (`--mode nouveau --message-ids …`).
  - Calcule ensuite la stabilité avec `python -m dibou.evaluation --stabilite`.
  - Enfin, restaure `apres_run1`, pour qu'Odoo montre l'état du run complet.
- `check_env.py --allow-bills` est adapté et doit être vert :
  - les factures sans BC (pièges) et les avoirs sont comptés et affichés sans être des erreurs ;
  - un nouveau contrôle exige **0 paiement**.

**7.5 Rapport final** — `docs/rapport_final.md` (versionné, sans aucun secret) :
1. **Résumé** en 5 lignes : ce que l'agent fait, son taux de réussite, ses faux verts, son coût par mail, le verdict face à la référence.
2. **Hypothèses H1 à H8** : confirmée ou infirmée, avec le chiffre.
3. **Chiffres clés** :
   - réussites et échecs ;
   - les trois scores (jugement, saisie, action) ;
   - automatisation sûre ;
   - coût total et par mail ;
   - temps ;
   - appels d'outils et tokens par tâche réussie.
4. **Agent contre référence sans LLM** : tableau par type de mail et par critère.
5. **Faux verts et erreurs graves** : chacun avec sa trace résumée et la cause probable.
6. **Pièges** : un tableau pour les lots 3 et 4, avec le jeu dev et le jeu test séparés.
7. **Garde et sécurité** :
   - matrice de confusion de C12 ;
   - refus de la gateway ;
   - refus des quatre yeux ;
   - mails sortants (justes, manquants, interdits).
8. **Clôture** : proposition de règlement (aucun paiement exécuté), balance âgée, factures non parvenues, extrait de la note de clôture.
9. **Stabilité** : le résultat, ou « non mesurée » avec la raison.
10. **Limites** :
    - données synthétiques ;
    - jeu de test réduit ;
    - un seul modèle ;
    - agent construit et relu par la même famille d'outils ;
    - erreurs en cascade possibles entre mails.
11. **Pistes pour l'itération 2**, classées par impact.

Ajoute aussi l'entrée « Itération 1 » dans la section « Carnet d'expériences » de `what_we_have_done.md` (date, run, modèle, coût, résultats, 3 principales causes d'échec, lien vers le rapport final).

## Fini quand

1. `dibou/tarifs.json` affiché (URL officielle et date).
2. Sortie de l'essai : 6 mails conclus, coût ≤ 0,60 $, projection affichée, avec la décision prise.
3. Sortie du run complet : 350 mails conclus, coût ≤ 3,00 $ ; dépense cumulée de la task list ≤ 4,00 $.
4. `python odoo/scripts/check_env.py --allow-bills` vert, avec « 0 paiement ».
5. `docs/rapport_final.md` affiché en entier ; les 11 sections sont présentes et chaque chiffre provient de `rapport.json`.
6. `pytest dibou/tests -m "not integration" -v` vert ; `ruff check dibou` sans erreur.
7. L'entrée « Itération 1 » du carnet est affichée.

## Périmètre

`dibou/` (corrections de bugs et `tarifs.json` uniquement), `odoo/scripts/check_env.py`, `odoo/scripts/snapshot_odoo.py` (sauvegarde nommée si besoin), `odoo/.env`, `odoo/.env.example`, `runs/`, `docs/rapport_final.md`, `what_we_have_done.md`, `docs/prompts/antigravity/tasklist.md`.

## Si bloqué

Par exemple, un plafond atteint, un disjoncteur répété sur le même mail, ou un modèle qui refuse les outils : arrête-toi et écris dans `tasklist.md` le nombre de mails conclus, la dépense et la cause. **Ne change pas de modèle sans accord.**
