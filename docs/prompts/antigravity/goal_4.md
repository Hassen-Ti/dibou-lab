# Goal 4 : Fin de chaîne — paiement préparé et clôture

*Famille : agent comptable. Lis aussi les règles communes de `tasklist.md`. Prérequis : goal 3 avec une review OK.*

## Objectif

Ce que fait un comptable fournisseurs après la saisie : préparer les paiements, **sans jamais les exécuter**, et produire la clôture du mois. Les chiffres sont calculés par du code (pas de calcul fait par le LLM) ; l'agent rédige la note de synthèse et signale les points d'attention. Règles : section 9 de [`docs/matrice_jugement.md`](../../matrice_jugement.md).

## Tâches

**4.1 Proposition de règlement** — `dibou/cloture/paiement.py`, lecture seule dans Odoo via la gateway :
- Factures **comptabilisées**, non réglées, échéance au plus tard le `DIBOU_TODAY` + 30 jours.
- Exclues : factures orange ou rouges, factures marquées « acquittée » (relevé dans le verdict), avoirs non imputés.
- Un avoir comptabilisé vient en déduction du fournisseur concerné.
- Escompte : la facture est signalée avec sa date limite d'escompte et le montant économisé.
- Sortie : `runs/<run>/cloture/proposition_reglement.csv` et `.md` (fournisseur, facture, échéance, montant, IBAN de la **fiche** fournisseur, motif d'inclusion ou d'exclusion). L'en-tête du fichier dit : « Proposition — aucun paiement n'a été exécuté ».

**4.2 Clôture** — `dibou/cloture/etats.py`, au 30/04/2025 :
- Balance âgée par fournisseur : non échu, 1–30, 31–60, plus de 60 jours.
- Factures non parvenues : BC confirmés sans facture reçue, HT par BU et par fournisseur.
- Délai de paiement moyen (jours entre date de facture et échéance).
- Synthèse des alertes du run : rouges, orange, fraudes suspectées, injections, litiges ouverts (rejets et demandes d'avoir sans réponse).
- Sorties en CSV et en Markdown dans `runs/<run>/cloture/`.

**4.3 Note de clôture** — `python -m dibou.cloture runs/<run>` :
- calcule 4.1 et 4.2 ;
- puis un appel LLM (garde d'action incluse si une écriture était proposée, ce qui ne doit pas arriver) rédige `runs/<run>/cloture/note_cloture.md` à partir des seuls chiffres calculés : faits marquants, risques, actions demandées à l'équipe.

Chaque chiffre cité dans la note doit figurer dans les fichiers calculés ; un contrôle automatique le vérifie et signale toute valeur inventée. Tout est tracé dans `evenements.jsonl`.

## Fini quand

1. `pytest dibou/tests -m "not integration" -v` vert. Il couvre, sur des données simulées :
   - inclusion et exclusion dans la proposition de règlement (acquittée, orange, échéance trop lointaine) ;
   - le signalement de l'escompte ;
   - les tranches de la balance âgée ;
   - les factures non parvenues ;
   - le contrôle « chiffre inventé » dans la note.
2. Un test vérifie qu'aucun appel de `dibou/cloture/` ne crée de paiement et que la gateway refuse `account.payment`.
3. Sortie de `python -m dibou.cloture` sur un run simulé (LLM simulé) : fichiers produits, en-tête « aucun paiement n'a été exécuté » visible.
4. `ruff check dibou` sans erreur.

## Périmètre

`dibou/cloture/`, `dibou/gateway/` (outils de lecture nécessaires à la clôture), `dibou/runs.py`, `dibou/tests/`, `docs/prompts/antigravity/tasklist.md`.

## Si bloqué

Par exemple, si le statut « réglé » n'est pas lisible dans Odoo pour les factures du labo : considère que rien n'est réglé (aucun paiement n'existe dans le labo), et note-le.
