# Journal des itérations — objectif 100 % sur les lots 1 à 4

*Ouvert le 26 décembre 2026. Une ligne par cause : hypothèse, changement, score avant, score après.*

## Règles

- Jeu de test : 351 pièces, lots 1 à 4. Le lot 5 reste fermé ([jeu_test_lot5.md](jeu_test_lot5.md)).
- Tests existants, évaluateur, matrice et vérité terrain : inchangés.
- Un score n'est écrit ici que s'il vient d'un vrai run de l'agent.

## Itération 3 — score après : **non mesuré**

Score avant (itération 2, `runs/20261222-172134`) : **293/351 (83,5 %)**, stabilité 70 %. Ce run date aussi d'avant les corrections du 26 décembre (quatre yeux, drapeaux, IBAN) : une nouvelle mesure de départ est nécessaire.

L'agent n'a pas été relancé : l'environnement de travail n'avait ni accès à `api.openai.com`, ni clé. Les causes ci-dessous sont reproduites et corrigées **sans LLM** ; leur effet sur le score reste à mesurer.

| # | Catégorie | Cause racine | Preuve | Changement | Commit |
|---|---|---|---|---|---|
| 1 | Outils | Un BC cité par son numéro était masqué par les autres filtres (dates) : faux `SANS_BC` | 17 des 29 échecs des lots 1–2 dans le rapport ; vrai Odoo : 0/56 BC trouvés avant, 56/56 après | Le numéro suffit ; les écarts sont signalés, tous les arguments journalisés | `0e8734a` |
| 2 | Architecture (prompt) | La garde d'action jugeait la conformité à la section 8 sans en avoir le texte | 18 reboucles sur 18, 0 mail fournisseur envoyé | Section 8 lue dans la matrice et ajoutée au prompt | `6c3847f` |
| 3 | Outils (schéma) | Le schéma du verdict n'annonçait pas les codes de critères | Q06 et Q08 : clés `TVA` et `FACTURE` refusées | Codes autorisés décrits dans le schéma | `7b950b4` |
| 4 | Logique et état | L'agent pouvait s'arrêter sans verdict ; un repli était posé sans le relancer | Test : pièce 1 sans verdict | Deux relances au plus, puis repli sur la pièce manquante | `d575746` |
| 5 | Logique et état | Un verdict vert corrigé en rouge était **quand même comptabilisé** | Test : facture `posted` avec un dernier verdict rouge | Seul le dernier verdict compte (graphe et quatre yeux) | `2e5384a` |
| 6 | Outils | Rien n'imposait le brouillon ni le mail prévus par la matrice | Saisie ou action fausses sur les rouges (P05, P28, P30, Q04, Q17…) | Verdict refusé tant qu'ils manquent (deux fois au plus) ; règle conforme aux 351 attendus | `ecd12e4` |

Framework : aucune trace ne met LangGraph en cause, il est conservé.

Contrôles : 114 tests passent, dont l'intégration sur un vrai Odoo et un vrai Mailpit.

## Mesurer

Environnement chargé, `DIBOU_MODE=blue` et clé OpenAI dans `odoo/.env`. Au dernier run : environ 0,75 $ et 2 h 45 pour 350 mails.

```powershell
python odoo/scripts/snapshot_odoo.py restore --nom reference
python -m dibou.run --mode nouveau
python -m dibou.evaluation runs/<run>
```

Pour attribuer un gain à une correction : mesurer d'abord `b2d6925` (avant), puis la tête de branche. En cas de baisse, annuler les commits un par un, en partant du dernier.

## Hypothèses suivantes, à confirmer par les traces

1. **Refus des quatre yeux non renvoyé à l'agent** : la facture reste bien en brouillon, mais le verdict reste vert, donc faux (vu sur P19). Piste : renvoyer le motif à l'agent une fois.
2. **Calculs et dates laissés au LLM** (P07, Q14, Q16, P29) : fournir les contrôles déterministes comme un outil. C'est aussi la première piste contre l'instabilité.
3. **Effort de raisonnement** `medium` au lieu de `low` : plus cher, à essayer en dernier.

## Risques

- Les corrections 4 et 6 ajoutent des appels au LLM : coût et durée à surveiller.
- 100 % stable n'est pas garanti avec un LLM : deux runs identiques ont donné 70 % de verdicts identiques.
- Les lots 1 à 4 ont servi à corriger : seul le lot 5 dira si l'agent généralise.
