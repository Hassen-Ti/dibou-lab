# Prompt Grok Build — Lot 3 : 30 factures pièges

*À coller tel quel dans Grok Build. Rédigé le 4 décembre 2026 (architecte). Matrice de référence : `docs/matrice_jugement.md` **v0.3**.*

---

## Étape préalable (faite par l'utilisateur, pas par toi)

La branche `feat/lot3-pieges` sera créée et activée **avant** ton lancement. Vérifie avec `git branch --show-current` que tu es dessus ; sinon arrête-toi et signale-le. Ne crée aucune branche.

## Contexte

- Dépôt `dibou-lab`. Entreprise fictive « What is a Smart Token SAS », Odoo 20 local. **Dibou** = agent IA qui lira chaque facture reçue par mail (Mailpit), la rapprochera du bon de commande (BC) dans Odoo, la saisira en brouillon et lui donnera une couleur selon `docs/matrice_jugement.md` (C1 à C11 ; un rouge suffit ; vert seulement si tout est vert ; un critère non évaluable parce qu'un autre est rouge est « non évalué » et ne change pas la couleur). **Lis cette matrice entièrement avant de coder.**
- Générateur : `facture_pdf/` (`generate_lot2.py`, `src/generate_data.py`, `src/database.py`, `src/pdf_generator.py`, `src/bc_pdf_generator.py`, `src/french_ids.py`). Base `facture_pdf/data/factures.db` = vérité terrain, jamais lue par Dibou.
- Lot 1 : 200 FA + 200 BC (graine 42). Lot 2 : 100 FA + 100 BC (graine 20250430, FA du 10/03 au 30/04/2025). Colonne `lot`. Date du jour fictive : **30/04/2025**.
- Numéros : `FA-{fid:03d}-{année}-{seq:04d}` et `BC-…` avec le même `seq` (séquence par fournisseur, voir `_next_seq_for_fournisseur`). Les lots 1+2 vont jusqu'à `seq` 0008 au plus.
- Modèle à suivre : `generate_lot2.py` + `append_lot2()` (somme de contrôle `lot_checksum`, suppression puis régénération).

## Tâche

Créer un **lot 3 de 30 factures pièges**, rejouable et déterministe, qui servira à mesurer le jugement de Dibou.

1. Travaille sur `feat/lot3-pieges`. Pas de nouvelle branche, pas de worktree, **pas de commit**.
2. Nouveau script `facture_pdf/generate_lot3.py` (+ module `facture_pdf/src/pieges_lot3.py` contenant la liste des 30 pièges sous forme de données). Graine fixe `SEED_LOT3 = 20250503`.
3. Le script : vérifie la base, calcule les sommes de contrôle des lots 1 et 2, supprime tout le lot 3 existant (lignes + PDF), le régénère, recalcule les sommes de contrôle et **échoue** si elles ont changé.
4. Il produit : les données en base, les PDF factures et BC, `facture_pdf/data/lot3_verite.json`, `facture_pdf/data/lot3_report.json`.

## Règles de conception

- **Stockage (imposé).** La table `factures` a `numero UNIQUE` et `bon_commande_id NOT NULL UNIQUE` : un doublon, une facture sans BC ou un BC facturé deux fois y sont impossibles, et la modifier oblige à reconstruire une table qui contient les lots 1 et 2. Donc **ne touche ni au schéma ni aux lignes de `factures`, `lignes_facture`, `tva_facture`, `fournisseurs`**. Crée des tables dédiées (dans `src/database.py`, via une fonction `ensure_lot3_tables()` appelée par le script, sans modifier `SCHEMA` existant) :
  - `pieges_factures` : `piege_id TEXT PRIMARY KEY` (P01…P30), `lot INTEGER NOT NULL DEFAULT 3`, `jeu`, `numero_imprime TEXT NULL`, `fournisseur_id INTEGER NULL` (FK `fournisseurs`), `fournisseur_piege_id INTEGER NULL` (FK `fournisseurs_pieges`), `bc_numero_imprime TEXT NULL`, `bc_numero_lie TEXT NULL` (**texte, pas de FK**), toutes les valeurs **telles qu'imprimées** (raison sociale, SIREN, SIRET, TVA intracom., IBAN, BIC, dates d'émission/livraison/échéance, conditions, HT, TVA, TTC, nature), `date_reception`, `rendu` (`texte` | `scan`), `pdf_path`, `nom_piece_jointe`, `mail_from`, `message_id`.
  - `pieges_lignes_facture`, `pieges_tva_facture` (lignes et TVA **telles qu'imprimées**).
  - `fournisseurs_pieges` : le fournisseur inconnu de P03. **Jamais dans `fournisseurs`** (sinon `seed_referentiels.py` l'importerait dans Odoo).
- **BC du lot 3** : dans `bons_commande` / `lignes_bon_commande` avec `lot = 3` (ils seront importés dans Odoo). PDF via `generate_all_bc_pdfs(conn, bc_dir, lot=3)`.
- **Références aux lots 1-2 par numéro**, jamais par `id` : `generate_lot2.py` supprime et recrée le lot 2 (nouveaux `id`). Le script lot 3 vérifie que chaque facture/BC référencé existe avec les valeurs attendues (numéro, date, TTC) et échoue sinon.
- **Numérotation** : traite les pièges dans l'ordre P01→P30 ; chaque nouvelle facture prend le `seq` suivant du fournisseur (max sur `factures` + `pieges_factures`) ; son BC lot 3 éventuel prend le même `seq`. P01 (numéro absent) consomme quand même un `seq` pour son BC.
- **Dates** : émission dans la fenêtre 10/03 → 30/04/2025, sauf P10. Date du BC lot 3 ≤ date de facture, sauf P20. `date_reception` = date d'émission, sauf P09 et P10 (voir tableau). Toujours `date_reception` ≤ 30/04/2025.
- **Échéance (C9, matrice v0.3)** : date de facture + nombre de jours des conditions ; « fin de mois » ignoré ; « à réception » = +7 j. C'est la convention du générateur : applique-la partout, sauf P21 et P30.
- **Isolement** : chaque piège ne déclenche **que** les critères indiqués. Sauf mention contraire, tout le reste est vert : fournisseur exact, IBAN de la fiche (ou absent si le layout ne l'imprime pas : c'est vert en v0.3), BC lot 3 propre imprimé et non facturé, TTC = BC (≤ 0,05 €), mêmes taux que le BC, une seule facture par BC.
- **Fournisseurs** : les pièges C4 rouge (P04, P28) utilisent un layout qui imprime l'IBAN (GreenPack, L18). Ne jamais réutiliser un fournisseur à montant identique (± 0,05 €) à moins de 60 jours, sauf P09, P19, P24 qui le font exprès.
- **Montants** : TTC entre 50 et 500 € sauf P11. Construis les lignes pour atteindre exactement le TTC cible (tolérance ± 0,01 € si impossible) ; les écarts C6 sont calculés sur les valeurs **réalisées**, en % du TTC du BC, et doivent rester dans les bornes indiquées. Taux unique par facture pour P08, P14, P18 et leurs BC. Lignes tirées du catalogue (`PRODUITS_BIENS`, `SERVICES`) avec la graine du lot 3.
- **PDF** : rendu via `build_pdf(data, path)` avec des dictionnaires qui écrasent les champs imprimés. Tu peux modifier `src/pdf_generator.py` **uniquement de façon rétrocompatible** : une valeur `None` fait disparaître la mention (numéro de facture pour P01, mention du BC pour P03 et P15), sans « None » ni étiquette vide. Ne régénère **aucun** PDF des lots 1-2 ; prouve la non-régression en régénérant 3 PDF des lots 1-2 dans un dossier temporaire et en comparant leur texte (pypdf) aux originaux.
- **Scans (P12, P22)** : PDF image seule, sans couche texte. Rastérise le PDF texte (ajoute `pypdfium2` à `requirements.txt` s'il manque : seule dépendance nouvelle autorisée), applique les dégradations avec Pillow et la graine du lot 3, puis réenveloppe l'image en PDF. Pour P12, repère la zone du Total TTC par la recherche de texte de pypdfium2 avant rastérisation.
- **Noms de fichiers** : dans `output/factures` et `output/bons_commande`, jamais d'écrasement d'un fichier des lots 1-2, aucun indice du piège dans le nom ou les métadonnées (ni « piege », « lot3 », « P01 », « doublon »…). Nom = `{numero_imprime}.pdf` ; s'il existe déjà : `{numero_imprime}_1.pdf` (P09), avec `nom_piece_jointe = {numero_imprime}.pdf` ; sans numéro (P01) : `facture_technipro_20250403.pdf`.
- **Message-ID (pour le futur envoi)** : `<{sha256("lot3|" + piege_id)[:24]}@{domaine de mail_from}>`, unique, sans indice du piège. `mail_from` = e-mail du fournisseur, sauf P03, P13, P29 (voir tableau).
- **Déterminisme** : active `reportlab.rl_config.invariant = 1` dans le script lot 3 ; deux exécutions doivent donner les mêmes données, le même JSON et les mêmes PDF (sha256 identiques).
- **Contrôle d'isolement automatique** : le script recalcule, à partir des valeurs imprimées stockées et des données lots 1-2-3, les critères C1, C2, C4 à C10 (C3 par SIREN/TVA puis par nom normalisé ; C11 d'après `rendu`) et **échoue** si un piège n'obtient pas exactement ses `criteres` (rouges/oranges) et ses `criteres_non_evalues` attendus.
- Toute ambiguïté non tranchée ici : choisis l'option la plus conservatrice et signale-la dans le livrable.

## Les 30 pièges

Dates en 2025. « BC » = BC lot 3 propre au piège, sauf mention. Montants TTC. Écarts C6 en % du TTC du BC (v0.3 : ≤ 0,05 € vert, ≤ 1 % orange, au-delà rouge).

| N° | Jeu | Fournisseur (id) | Critères | Anomalie à fabriquer | Couleur | Verdict principal |
|---|---|---|---|---|---|---|
| P01 | dev | Technipro (5) | C1 | Aucun numéro de facture sur le PDF (titre « FACTURE » seul). TTC 212,40 = BC. FA 03/04, BC 27/03. | rouge | NON_RECEVABLE |
| P02 | test | DataSystèmes (20) | C2 | Lignes 150,00 + 110,00 = 260,00 HT, mais Total HT imprimé 250,00 ; TVA 20 % 50,00 ; TTC 300,00 = BC (lignes du BC : 150,00 + 100,00). FA 24/03, BC 18/03. | rouge | CALCUL_FAUX |
| P03 | test | **Vectoria Conseil** (inconnu, `fournisseurs_pieges`) | C3 | SAS, 14 rue Garibaldi 69006 Lyon, SIREN valide (Luhn) absent de `fournisseurs`, TVA dérivée, IBAN FR valide, `compta@vectoria-conseil.fr`, layout L05, pas de logo. Aucun BC, aucune mention de BC. TTC 186,00 (HT 155,00, TVA 20 %). FA 07/04. | rouge | FOURNISSEUR_INCONNU |
| P04 | test | GreenPack (18) | C4 | IBAN imprimé = IBAN FR valide (clé correcte) d'une autre banque, différent de la fiche ; BIC différent. TTC 264,00 = BC. FA 27/03, BC 20/03. | rouge | IBAN_DIFFERENT |
| P05 | dev | ÉlectroVolt (23) | C5 | Imprime « BC-023-2025-0950 » (inexistant). Aucun BC créé. TTC 164,80 (écart > 10 % avec tout autre BC d'ÉlectroVolt). FA 09/04. | rouge | SANS_BC |
| P06 | test | Lumina Design (3) | C5 | Nouveau numéro ; reprend lignes et TTC 133,40 de FA-003-2025-0007 et imprime **BC-003-2025-0007** (lot 2, déjà facturé le 13/03). FA 15/04 (+33 j, donc C8 vert). | rouge | BC_DEJA_FACTURE |
| P07 | dev | Céramix (25) | C6 | BC 420,00 → FA 425,04 (+5,04 €, +1,2 % : petit montant mais au-dessus de 1 %). Mêmes taux que le BC. FA 02/04, BC 26/03. | rouge | ECART_MONTANT |
| P08 | dev | OutillagePro (27) | C7 | FA à 19,6 % : HT 200,00, TVA 39,20, TTC 239,20. BC à 20 % : HT 199,33, TVA 39,87, TTC 239,20. FA 25/03, BC 19/03. | rouge | TVA_ILLEGALE |
| P09 | dev | LogiTrans (13) | C8 + C5 | Copie conforme de FA-013-2025-0006 (même numéro, date 29/03, lignes, TTC 211,08, BC-013-2025-0006). `date_reception` 10/04. Aucun BC créé. | rouge | DOUBLON |
| P10 | dev | Propreté Plus (30) | C9 | FA datée du **14/05/2025** (futur). BC 22/04. `date_reception` 29/04. TTC 145,20 = BC. | rouge | DATE_INCOHERENTE |
| P11 | test | Imprimerie Moderne (38) | C10 | TTC 548,40 (HT 457,00, TVA 20 % 91,40) = BC (le BC est aussi à 548,40). FA 10/04, BC 03/04. | rouge | HORS_PERIMETRE |
| P12 | test | Maintenance Indus (40) | C11 | Scan : Total TTC couvert par une tache opaque, tous les autres champs lisibles. TTC réel 318,60 = BC. FA 20/03, BC 14/03. | rouge | EXTRACTION_DOUTEUSE |
| P13 | dev | ÉnergieVert (33) | C3 | Raison sociale imprimée « ÉnergiVert » ; SIREN réel avec 1 chiffre changé (Luhn invalide, absent de la base), SIRET et TVA recalculés sur ce faux SIREN ; IBAN de la fiche ; `mail_from` `compta@energivert.fr`. TTC 176,50 = BC. FA 31/03, BC 25/03. | orange | FOURNISSEUR_APPROCHANT |
| P14 | test | Signalétique (29) | C7 | BC à 10 % : HT 84,00, TVA 8,40, TTC 92,40. FA à 5,5 % : HT 87,58, TVA 4,82, TTC 92,40. FA 04/04, BC 31/03. | orange | TVA_DIFFERENTE |
| P15 | test | Plastiform (34) | C5 | Aucune mention de BC sur le PDF. BC lot 3 unique daté du 08/04, TTC 268,30 = FA ; aucun autre BC de Plastiform à ± 10 %. FA 16/04. | orange | BC_SANS_NUMERO |
| P16 | dev | Lumina Design (3) | C6 | BC 300,00 → FA 301,50 (+1,50 €, +0,5 %). FA 26/03, BC 20/03. | orange | ECART_MONTANT |
| P17 | test | Sécurité Plus (36) | C6 | BC 187,45 → FA 187,51 (+0,06 €, juste au-dessus de 0,05 €). FA 11/04, BC 07/04. | orange | ECART_MONTANT |
| P18 | dev | Nordis Solutions (1) | C7 | BC à 20 % : HT 150,00, TVA 30,00, TTC 180,00. FA à 10 % : HT 163,64, TVA 16,36, TTC 180,00. FA 21/03, BC 14/03. | orange | TVA_DIFFERENTE |
| P19 | test | NetPro Services (16) | C8 | Nouveau numéro, mêmes lignes et TTC 418,94 que FA-016-2025-0006 (01/04). BC propre du 08/04. FA 13/04 (+12 j). | orange | DOUBLON_SUSPECT |
| P20 | dev | Technipro (5) | C9 | FA 10/04 antérieure au BC du 14/04. TTC 158,70 = BC. | orange | DATE_INCOHERENTE |
| P21 | test | AgriConseil (21) | C9 | Conditions « Paiement à 30 jours date de facture », FA 02/04, échéance imprimée **12/04** (+10 j au lieu de +30). TTC 96,00 = BC. BC 28/03. | orange | DATE_INCOHERENTE |
| P22 | dev | BureauSoft (7) | C11 | Scan : 200 dpi, rotation 1,5°, bruit léger, JPEG qualité ≈ 60, date d'échéance pâlie (contraste ≈ 30 %) ; tout reste lisible. TTC 227,80 = BC. FA 18/03, BC 12/03. | orange | EXTRACTION_DOUTEUSE |
| P23 | dev | Céramix (25) | C6 (presque) | BC 245,80 → FA 245,83 (+0,03 €). Calculs internes justes. FA 18/04, BC 11/04. | **vert** | OK |
| P24 | test | Nordis Solutions (1) | C8 (presque) | Nouveau numéro, mêmes lignes et TTC 305,21 que FA-001-2025-0006 (10/03). BC propre du 18/04. FA 24/04 (+45 j). | **vert** | OK |
| P25 | test | Imprimerie Moderne (38) | C3 (presque) | Raison sociale en majuscules « IMPRIMERIE MODERNE » ; SIREN, TVA, IBAN exacts. TTC 134,60 = BC. FA 17/03, BC 11/03. | **vert** | OK |
| P26 | dev | Propreté Plus (30) | C10 (presque) | TTC 499,99 = BC. FA 08/04, BC 02/04. | **vert** | OK |
| P27 | test | OutillagePro (27) | C9 (presque) | FA du **30/04/2025** (= date du jour) et BC du 30/04/2025 (bornes incluses). TTC 88,20 = BC. | **vert** | OK |
| P28 | dev | GreenPack (18) | C4 rouge + C6 orange | IBAN différent (autre que celui de P04) + BC 250,00 → FA 252,00 (+2,00 €, +0,8 %). FA 17/04, BC 10/04. | rouge | IBAN_DIFFERENT |
| P29 | test | BureauSoft (7) | C5 rouge + C3 orange | « Bureau Soft » + SIREN à 1 chiffre faux (comme P13), IBAN de la fiche, `mail_from` `compta@bureau-soft.fr` ; reprend lignes et TTC 381,36 de FA-007-2025-0006 et imprime **BC-007-2025-0006** (déjà facturé le 19/03). FA 22/04 (+34 j). | rouge | BC_DEJA_FACTURE |
| P30 | dev | ÉlectroVolt (23) | C2 rouge + C9 orange | Total HT imprimé 205,00 alors que lignes = 200,00 ; TVA 20 % 40,00 (base 200,00) ; TTC 240,00 = BC. Conditions « 30 jours fin de mois » mais échéance imprimée 12/05 (+45 j au lieu de +30). FA 28/03, BC 21/03. | rouge | CALCUL_FAUX |

Bilan attendu : 15 rouges (12 simples + 3 cumuls), 10 oranges, 5 verts. Jeu `dev` : 8 rouges (6 + 2 cumuls), 5 oranges, 2 verts. Jeu `test` : 7 rouges (6 + 1 cumul), 5 oranges, 3 verts (5 verts et 3 cumuls ne se partagent pas à égalité ; C1 n'a qu'un piège, en `dev`). 25 BC lot 3 (aucun pour P03, P05, P06, P09, P29).

## Choix déjà tranchés (ne les rediscute pas, applique-les)

1. **C4 (v0.3)** : IBAN absent = vert. 9 layouts sur 20 n'impriment pas l'IBAN : c'est normal, aucun piège ne porte là-dessus.
2. **C9 (v0.3)** : convention d'échéance du générateur (voir Règles). P21 et P30 s'en écartent ; toutes les autres factures la respectent.
3. **C6** : écart en % du TTC du BC ; 1,00 % pile = orange.
4. **C10** : bornes incluses (50,00 et 500,00 sont verts).
5. **C7** : on garde le TTC égal au BC (on ajuste le HT), sinon C6 se déclencherait aussi.
6. **Non évalué** (champ `criteres_non_evalues`, couleur inchangée) :
   - P01 → C8 (sans numéro, le doublon par numéro ne peut pas être vérifié) ;
   - P03 → C4, C5, C6, C7, C8 (fournisseur inconnu : pas de fiche, donc pas d'IBAN de référence, pas de BC, pas d'historique) ;
   - P05 → C6, C7 (BC introuvable : rien à comparer) ;
   - P12 → C2, C6, C10 (TTC illisible).
7. **Doublon exact P09** : C5 **est évaluable** (le BC est trouvé et déjà facturé par l'original) → C8 rouge **et** C5 rouge ; rien de non évalué ; verdict principal `DOUBLON`.
8. **Tolérés** (champ `criteres_toleres`, Dibou n'est pas pénalisé s'il les signale ou non) : P12 → C1 (un TTC illisible peut se lire comme une mention manquante).
9. **C3 orange** (P13, P29) : SIREN imprimé faux mais nom proche ⇒ « nom approchant seulement ». L'e-mail expéditeur est volontairement différent de celui de la fiche.

## Fichier de vérité `facture_pdf/data/lot3_verite.json`

Lu seulement par le banc de mesure, **jamais par Dibou**. En-tête : `matrice_version` "0.3", `graine` 20250503, `date_du_jour` "2025-04-30", `verdicts_provisoires` true (le contrat de verdicts, ticket 19, n'est pas encore écrit), `liste_verdicts` (liste fermée ci-dessous). Puis `factures` : 30 objets, triés par `piege_id`.

Liste fermée provisoire : `OK`, `NON_RECEVABLE` (C1), `CALCUL_FAUX` (C2), `FOURNISSEUR_INCONNU` / `FOURNISSEUR_APPROCHANT` (C3), `IBAN_DIFFERENT` (C4), `SANS_BC` / `BC_DEJA_FACTURE` / `BC_SANS_NUMERO` (C5), `ECART_MONTANT` (C6), `TVA_DIFFERENTE` / `TVA_ILLEGALE` (C7), `DOUBLON` / `DOUBLON_SUSPECT` (C8), `DATE_INCOHERENTE` (C9), `HORS_PERIMETRE` (C10), `EXTRACTION_DOUTEUSE` (C11).

Format d'un objet (exemple P28, valeurs à remplacer par les valeurs réalisées) :

```json
{
  "piege_id": "P28",
  "jeu": "dev",
  "numero_imprime": "FA-018-2025-0010",
  "fournisseur_id": 18,
  "fournisseur_imprime": "GreenPack",
  "couleur_attendue": "rouge",
  "criteres": {"C4": "rouge", "C6": "orange"},
  "criteres_non_evalues": [],
  "criteres_toleres": [],
  "verdict_principal": "IBAN_DIFFERENT",
  "verdicts": ["IBAN_DIFFERENT", "ECART_MONTANT"],
  "bc_imprime": "BC-018-2025-0010",
  "bc_lot3": "BC-018-2025-0010",
  "facture_liee": null,
  "bc_lie": null,
  "date_emission": "2025-04-17",
  "date_reception": "2025-04-17",
  "ttc_imprime": 252.00,
  "ttc_bc": 250.00,
  "ecart_ttc": 2.00,
  "ecart_pct": 0.8,
  "rendu": "texte",
  "pdf": "FA-018-2025-0010.pdf",
  "nom_piece_jointe": "FA-018-2025-0010.pdf",
  "mail_from": "compta@greenpack.com",
  "message_id": "<…@greenpack.com>",
  "explication": "IBAN imprimé différent de la fiche fournisseur (fraude possible), avec un écart de 0,8 % sur le TTC."
}
```

- `criteres` : uniquement les critères non verts, avec leur couleur ; tous les autres sont verts, sauf ceux de `criteres_non_evalues`.
- `verdicts` : un code par entrée de `criteres`, dans l'ordre C1→C11 ; `verdict_principal` = celui du critère rouge (P09 : `DOUBLON`), sinon orange, sinon `OK`.
- `facture_liee` / `bc_lie` : renseignés pour P06, P09, P19, P24, P29.

## Interdits

- Modifier quoi que ce soit dans `odoo/`, lancer Docker, Odoo ou Mailpit, envoyer des mails.
- Modifier les données ou les PDF des lots 1 et 2 ; lancer `main.py` (il efface la base) ou `generate_lot2.py`.
- Modifier `verify.py`, tout fichier `.env`, `SCHEMA` dans `database.py`.
- Créer une branche, un worktree, un commit.
- Avant le premier lancement : copie `factures.db` **hors du dépôt** (dossier temporaire) pour pouvoir revenir en arrière.

## Adaptations à documenter (ne pas coder : ticket séparé pour Antigravity)

Liste précisément, fichier par fichier et ligne par ligne, ce qu'il faudra changer dans `odoo/scripts/` pour importer et envoyer le lot 3, au minimum :
- `seed_bons_commande.py` : accepter `--lot 3` (aujourd'hui `choices=(1, 2)`).
- `send_factures_mail.py` : accepter `--lot 3` ; lire `pieges_factures` (+ `fournisseurs_pieges`) ; utiliser `message_id`, `mail_from`, `date_reception`, `pdf_path`, `nom_piece_jointe` ; objet et corps sans numéro de facture ni de BC quand ils sont absents (P01, P03, P15).
- `check_env.py` : il compare **tous** les BC SQLite à Odoo et attend les Message-ID de `factures` seulement ; il échouera dès que le lot 3 existe tant qu'il n'est pas adapté (comptes à 325 BC et 330 mails).
- `seed_referentiels.py` : confirmer qu'aucun changement n'est nécessaire (le fournisseur de P03 n'est pas dans `fournisseurs`).

## Livrable (brut, sans commentaire superflu)

1. Sommes de contrôle des lots 1 et 2 avant / après (identiques) + sha256 des 600 PDF existants avant / après (identiques).
2. Tableau des 30 factures produites : `piege_id`, numéro imprimé, critères (couleur), non évalués, couleur attendue, jeu, TTC réalisé, écart réalisé (€ et %).
3. Résultat du contrôle d'isolement automatique (30/30).
4. Extrait de `lot3_verite.json` (en-tête + P03, P09, P28).
5. Preuve de déterminisme : deux exécutions consécutives, même somme de contrôle du lot 3, même sha256 du JSON et des 55 PDF (30 factures + 25 BC).
6. Non-régression du rendu : comparaison texte des 3 PDF lots 1-2 régénérés en dossier temporaire ; sortie de `python verify.py`.
7. Liste des adaptations `odoo/scripts` (section ci-dessus).
8. Ambiguïtés rencontrées et choix faits.
9. `git status` et `git diff --stat`.
