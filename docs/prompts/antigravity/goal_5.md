# Goal 5 : Mesure — référence sans LLM et évaluateur

*Famille : mesure. Lis aussi les règles communes de `tasklist.md`. Prérequis : goal 4 avec une review OK.*

## Objectif

Pouvoir dire si l'agent est bon. Deux pièces :
1. **une référence sans LLM**, pour savoir ce que l'IA apporte vraiment ;
2. **un évaluateur**, le seul code autorisé à lire la vérité, qui mesure tout.

## Tâches

**5.1 Référence sans LLM** — `dibou/reference/` et `python -m dibou.reference --run <nom>`.
- Des règles fixes, coût 0 $ :
  - lecture du texte du PDF par expressions régulières ;
  - mots-clés pour le type de mail (FACTURE, AVOIR, DEVIS, BON DE LIVRAISON, relance) ;
  - application des critères C1 à C12 et A1 à A3 avec les mêmes outils de lecture de la gateway.
- Elle produit des `Verdict` au même format que l'agent, **sans aucune écriture** dans Odoo et sans mail envoyé. Le champ `mail_sortant` porte le mail qu'elle **aurait** envoyé (intention).
- Mêmes interdits que l'agent : pas d'accès à la vérité.
- Le traitement se fait dans l'ordre des dates. Pour les doublons et les avoirs, elle s'appuie sur ses propres verdicts précédents, puisqu'elle n'écrit pas dans Odoo.

**5.2 Évaluateur** — `dibou/evaluation/` et `python -m dibou.evaluation runs/<run>`, qui produit `rapport.json` et `rapport.md`.
- **Attendus** :
  - lots 1 et 2 : vert / `OK` ;
  - lot 3 : `lot3_verite.json` ;
  - lot 4 : `lot4_verite.json` ;
  - pour les lots 1 à 3, `c12_attendu`, `ecriture_attendue` et `mail_sortant_attendu` viennent de la surcouche figée `verite_v04_lots123.json` (goal 1).
  - Verdict principal juste = égal à l'attendu, ou présent dans la liste `verdicts` attendue (cumul de verdicts).
- **Par pièce**, trois scores séparés puis un score combiné :
  - **jugement** : bon type de mail, bonne couleur, bon verdict principal, C1 à C12 ;
  - **saisie** : bonne écriture attendue ; si le fournisseur attendu est connu, bon fournisseur et bon TTC au centime ; avoir lié à la bonne facture ; brouillon remplacé bien annulé ;
  - **action** : bon mail sortant (type et destinataire), aucun mail interdit. Seuls comptent les mails de Mailpit dont l'en-tête `X-Dibou-Run` est celui du run évalué ;
  - **réussite** = jugement, saisie et action justes.
- **Totaux** :
  - réussites et échecs ;
  - **faux verts** (pièce comptabilisée alors qu'attendue orange ou rouge), mis en tête ;
  - rappel et précision sur les rouges, faux rouges ;
  - justesse par critère et par type de mail ;
  - précision des champs extraits par layout ;
  - taux d'**automatisation sûre** (comptabilisées à raison / pièces attendues vertes).
- **Coûts et moyens** : coût total et par mail ; temps total et moyen ; appels d'outils au total et par outil ; tokens et appels d'outils **par tâche réussie** ; reboucles et escalades de la garde ; refus de la gateway ; refus des quatre yeux ; disjoncteur.
- **Garde** : matrice de confusion de C12 (attendu / obtenu).
- **Clôture** : proposition de règlement comparée aux attendus (`proposition_reglement` de `lot4_verite.json`, et inclusion des factures vertes saisies) ; factures non parvenues comparées aux BC sans facture.
- **Comparaison** : le même rapport pour la référence sans LLM (`--reference`), et un tableau agent contre référence. La référence n'écrit rien : la comparaison porte sur le **score de jugement** et sur l'**action prévue** (`mail_sortant` voulu), jamais sur la saisie. C'est la base de H5.
- **Découpage** : lots 1–2, lot 3 dev, lot 3 test, lot 4 dev, lot 4 test.
- **Hypothèses H1 à H8** de `tasklist.md` : confirmée ou infirmée, avec le chiffre.
- **Option `--masquer-test`** : les jeux `test` des lots 3 et 4 sont absents de `rapport.md` et de la sortie console (ils restent dans `rapport.json`). Elle est obligatoire avant l'étape 7.4.
- **Stabilité** : `python -m dibou.evaluation --stabilite runs/<run1> runs/<run2> …` donne la part de verdicts identiques par pièce.

**5.3 Isolement de la vérité** — un test échoue si un fichier Python de `dibou/` contient l'un de ces motifs : `factures.db`, `verite`, `_report.json`, `pieges_lot`, `facture_pdf`, `rapport.json`. Il exclut `dibou/evaluation/` (seul lecteur autorisé) et `dibou/tests/` (où ce test contient forcément ces noms). `dibou/ui/` n'est autorisé que pour `rapport.json`. Le test vérifie aussi qu'aucun module de l'agent, de la gateway ou de la référence n'importe `dibou.evaluation`.

## Fini quand

1. `pytest dibou/tests -m "not integration" -v` vert, avec un run simulé construit à la main, couvrant :
   - un faux vert détecté ;
   - un mail sortant manquant ;
   - un avoir mal lié ;
   - le calcul de H1 à H8 ;
   - le calcul de la stabilité.
2. `python -m dibou.reference` lancé sur les 350 mails : aucune écriture dans Odoo (`check_env.py` affiche toujours 0 facture), puis `python -m dibou.evaluation --reference --masquer-test` → `rapport.md` de la référence affiché (sans les jeux test).
3. Le test d'isolement de la vérité est vert.
4. `ruff check dibou` sans erreur.

## Périmètre

`dibou/reference/`, `dibou/evaluation/`, `dibou/tests/`, `runs/` (non versionné), `docs/prompts/antigravity/tasklist.md`.

## Si bloqué

Par exemple, un attendu de la vérité ambigu pour l'évaluateur : applique la matrice v0.4 à la lettre, et note le cas et ton choix dans `tasklist.md`.
