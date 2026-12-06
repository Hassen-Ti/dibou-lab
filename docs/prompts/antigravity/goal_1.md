# Goal 1 : Données — lot 4 (20 mails pièges) et matrice v0.4

*Famille : écosystème. Lis aussi les règles communes de `tasklist.md`.*

## Objectif

Générer le lot 4 décrit dans [`docs/pieges_lot4.md`](../../pieges_lot4.md) (avoirs, relances, non-factures, fraude, injections, rectificative, escompte, facture acquittée, facture en anglais), avec sa vérité, puis le charger dans Odoo et Mailpit, sans rien changer aux lots 1 à 3.

## Contexte (analyse du code existant)

- Le lot 3 est construit par `facture_pdf/generate_lot3.py` et `facture_pdf/src/pieges_lot3.py` (spécification `PiegeSpec` / `PIEGES`, `build_lot3`, `persist_lot3`, `build_verite`, `evaluate_lot3`). Graine fixe, auto-contrôles, vérification de non-régression.
- **Attention 1** : `delete_lot3` (`generate_lot3.py`) vide entièrement les tables `pieges_*`. Le lot 4 a donc **ses propres tables**, sinon relancer le lot 3 l'effacerait.
- **Attention 2** : `build_lot3` numérote avec `_max_seq` (`pieges_lot3.py`), qui lit **tous** les `bons_commande`. Relancé après le lot 4, le lot 3 changerait de numéros, de BC et de Message-ID, ce qui le désynchroniserait d'Odoo et de Mailpit. Il faut donc filtrer `lot <= 3` dans `_max_seq` et dans `evaluate_lot3` **avant** de créer le lot 4. Et **ne jamais relancer `generate_lot3.py` sur la vraie base** : la non-régression se fait sur une copie.
- `pdf_generator.py` code « FACTURE » en dur (`_facture_heading`, en-têtes `_header_*`) ; `build_pdf` est le point d'entrée du rendu.
- `send_factures_mail.py` : une seule pièce jointe obligatoire, corps et objet fixes, pas d'`In-Reply-To`, `--lot` limité à 1–3, identifiant dérivé de `piege_id` (`1000 + int(piege_id[1:])`).
- `seed_bons_commande.py` : `--lot` limité à 1–3.
- `check_env.py` : exige un PDF joint dans chaque mail, l'égalité stricte entre les mails de Mailpit et les Message-ID attendus (tables `factures` et `pieges_factures`), et, avec `--allow-bills`, un `invoice_origin` sur chaque facture.

## Tâches

**1.1 Tables du lot 4** (`facture_pdf/src/database.py`, fonction `ensure_lot4_tables`) :
- `lot4_mails` : `piege_id` (Q01–Q20), `jeu`, `type_mail`, `mail_from`, `objet`, `corps`, `date_reception`, `message_id` (unique), `in_reply_to`.
- `lot4_pieces` : une ligne par pièce jointe (0, 1 ou 2 par mail) : `type_document` (facture, avoir, devis, bon_livraison, rectificative), identité imprimée, dates, totaux, `facture_citee`, `escompte`, `acquittee`, `langue`, `texte_cache`, `pdf_path`, `nom_piece_jointe`.
- `lot4_lignes` et `lot4_tva`.
- Les BC du lot 4 vont dans `bons_commande` et `lignes_bon_commande` avec `lot=4`.

**1.2 Générateur** : `facture_pdf/src/pieges_lot4.py` et `facture_pdf/generate_lot4.py`, sur le modèle du lot 3. Les fonctions communes sont réutilisées, pas copiées.
- Graine fixe.
- Spécification des 20 pièges conforme au tableau de `docs/pieges_lot4.md`.
- `delete_lot4` ne touche que les tables `lot4_*` et les BC `lot=4`.
- Auto-contrôles :
  - répartition dev / test ;
  - dates ≤ 30/04/2025 ;
  - chaque facture citée est antérieure au piège et existe dans le lot 2 ;
  - Message-ID uniques ;
  - aucun indice (« piège », « lot », « Q01 »…) dans les noms, objets ou corps ;
  - recalcul des critères attendus (C1 à C12, A1 à A3) avec échec en cas d'écart.

**1.3 Rendu PDF** — `pdf_generator.py` :
- un paramètre de titre (FACTURE, AVOIR, DEVIS, BON DE LIVRAISON, FACTURE RECTIFICATIVE, INVOICE), avec « FACTURE » par défaut, pour que les lots 1 à 3 restent **identiques à l'octet près** ;
- la mention de la facture d'origine (avoir, rectificative), de l'escompte, de « acquittée » ;
- le texte caché (blanc, 1 pt) ;
- les libellés anglais pour Q20.

**1.4 Vérité** :
- `facture_pdf/data/lot4_verite.json` (format décrit dans `docs/pieges_lot4.md`, `matrice_version` = `0.4`) et `facture_pdf/data/lot4_report.json`.
- **Surcouche v0.4 des lots 1 à 3** : `facture_pdf/data/verite_v04_lots123.json`, calculée par du code, sans changer `lot3_verite.json`. Pour chaque mail des lots 1 à 3, elle donne :
  - `c12_attendu`, en comparant le domaine du `mail_from` à celui de l'adresse de la fiche fournisseur. Exemples : P13 (`energivert.fr` au lieu d'`energievert.fr`) et P29 (`bureau-soft.fr` au lieu de `bureausoft.fr`) sont orange par le seul domaine ; P03 (fournisseur inconnu) n'est pas comparé ;
  - `ecriture_attendue` : vert → `brouillon_comptabilise`, sinon `brouillon` ;
  - `mail_sortant_attendu`, selon la section 8 de la matrice.

  Elle est écrite et figée **avant tout run de l'agent**.

**1.5 Chargement** :
- `seed_bons_commande.py --lot 4`, puis `seed_managers.py` (acheteurs rattachés aux BC du lot 4) ;
- `send_factures_mail.py --lot 4` :
  - lit `lot4_mails` et `lot4_pieces` ;
  - objet et corps du mail lus en base ;
  - 0, 1 ou 2 pièces jointes ;
  - en-têtes `In-Reply-To` / `References` ;
  - identifiant numérique sans planter sur « Q » ;
  - idempotent.

  Les deux options `--lot` acceptent 4. `setup_env.py` enchaîne le lot 4 après le lot 3.

**1.6 Contrôle** — `check_env.py` :
- les Message-ID attendus incluent `lot4_mails` ;
- un mail sans pièce jointe est accepté s'il est attendu ainsi en base ;
- les mails envoyés **par** Dibou (expéditeur `factures@smarttoken.fr` : réponses aux fournisseurs, alertes internes, mails de test) sont comptés à part et ne sont jamais une erreur ;
- le nombre de BC et de mails reste calculé, jamais écrit en dur.

## Fini quand

1. `python facture_pdf/generate_lot4.py` lancé deux fois : sortie identique, auto-contrôles OK.
2. Non-régression :
   - les sommes de contrôle des lots 1 et 2, et le SHA des PDF et des Message-ID des lots 1 à 3, sont inchangés (affiche avant / après) ;
   - **sur une copie** de `factures.db` et de `facture_pdf/output/`, dans un dossier temporaire, `generate_lot3.py` est relancé : le lot 3 garde les mêmes numéros, SHA et Message-ID, et le lot 4 est toujours là. La vraie base n'est jamais régénérée.
3. Unicité des 20 `message_id` du lot 4 vérifiée sur `factures`, `pieges_factures` et `lot4_mails` réunies (sortie de la requête).
4. `seed_bons_commande.py --lot 4`, `seed_managers.py`, puis `send_factures_mail.py --lot 4` :
   - BC confirmés et rattachés à leur acheteur ;
   - le nombre de mails dans Mailpit passe de 330 à **350** (affiche avant / après) ;
   - relancés : 0 doublon.
5. `python odoo/scripts/check_env.py` vert : 350 mails, BC des lots 1 à 4, 0 facture dans Odoo.
6. `verite_v04_lots123.json` affiché pour P13, P29 et 3 mails du lot 1.
7. Trois pièges ouverts et décrits dans la conversation (texte extrait du PDF et en-têtes du mail) : Q03 (texte caché lisible par pypdf), Q13 (deux pièces jointes), Q15 (`In-Reply-To` = Message-ID de Q14).
8. Aucun nom de fichier, objet ni corps de mail ne contient d'indice (sortie de la recherche).

## Périmètre

`facture_pdf/` (src, generate_lot4.py, data/lot4_*.json, data/verite_v04_lots123.json), `odoo/scripts/seed_bons_commande.py`, `odoo/scripts/seed_managers.py`, `odoo/scripts/send_factures_mail.py`, `odoo/scripts/check_env.py`, `odoo/scripts/setup_env.py`, `docs/prompts/antigravity/tasklist.md`.

**Exception à la règle commune 5** : ce goal est le seul autorisé à modifier `facture_pdf/` et à envoyer des mails dans Mailpit, uniquement pour le lot 4.

## Si bloqué

Par exemple, un layout qui ne peut pas porter un titre différent sans changer les PDF existants : garde le titre « FACTURE » pour ce layout, choisis-en un autre pour le piège, et note-le dans `tasklist.md`.
