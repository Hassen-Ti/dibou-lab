# Prompt Grok Build — Ticket 59 : canal PA, les factures au format Factur-X

*À coller tel quel dans Grok Build. Rédigé le 5 décembre 2026 (architecte). Matrice de référence : `docs/matrice_jugement.md` **v0.3**.*

---

## Étape préalable (faite par l'utilisateur, pas par toi)

La branche `feat/canal-pa-facturx` sera créée et activée **avant** ton lancement. Vérifie avec `git branch --show-current` que tu es dessus ; sinon arrête-toi et signale-le. Ne crée aucune branche.

## Contexte

- Dépôt `dibou-lab`. Entreprise fictive « What is a Smart Token SAS ». **Dibou** = agent IA de saisie des factures fournisseurs dans Odoo 20. Date du jour fictive : **30/04/2025**.
- Aujourd'hui, les factures arrivent par **un seul canal** : un mail avec un PDF dans Mailpit (330 mails : lots 1, 2 et 3).
- La réforme française de la facturation électronique ajoute un **second canal** : la facture arrive par une **plateforme agréée (PA)**, au format structuré. Le format retenu est **Factur-X**, profil **EN 16931** : un PDF lisible qui embarque un fichier XML CII (`factur-x.xml`) contenant les données de la facture.
- Ce ticket ne fabrique **que les fichiers** du second canal. Le service PA simulé sera fait plus tard par un autre ticket (60). Ne crée ni service, ni Docker, ni envoi.
- Générateur : `facture_pdf/` (`src/database.py`, `src/pdf_generator.py`, `generate_lot2.py`, `generate_lot3.py`, `src/pieges_lot3.py`). Base `facture_pdf/data/factures.db` = vérité terrain, jamais lue par Dibou.
  - Lots 1 et 2 : tables `factures`, `lignes_facture`, `tva_facture`, `fournisseurs`, `clients`, `bons_commande`.
  - Lot 3 (30 pièges) : tables `pieges_factures`, `pieges_lignes_facture`, `pieges_tva_facture`, `fournisseurs_pieges` ; valeurs **telles qu'imprimées** ; vérité dans `facture_pdf/data/lot3_verite.json`. Lis `docs/prompts/grok/grok_lot3_pieges.md` pour comprendre chaque piège.

## Tâche

Produire, pour **chacune des 330 factures** (lots 1, 2, 3), sa version Factur-X, plus la vérité terrain propre au canal PA.

1. Travaille sur `feat/canal-pa-facturx`. Pas de nouvelle branche, pas de worktree, **pas de commit**.
2. Nouveau script `facture_pdf/generate_facturx.py` (+ module `facture_pdf/src/facturx_cii.py` qui construit le XML). Seule dépendance nouvelle autorisée : `factur-x` (bibliothèque Python d'Akretion), à ajouter à `facture_pdf/requirements.txt`.
3. Le script : supprime tout ce qu'il a produit auparavant, régénère tout, et **échoue** à la moindre erreur de contrôle (voir « Contrôles »).
4. Il produit :
   - `facture_pdf/output/facturx/` : une Factur-X par facture transmissible ;
   - `facture_pdf/data/facturx_verite.json` : la vérité du canal PA ;
   - `facture_pdf/data/facturx_report.json` : le rapport d'exécution (comptes, contrôles, sha256).

## Règles de conception

- **Aucune modification de l'existant.** Ne touche ni au schéma, ni aux lignes de la base, ni aux PDF de `output/factures` et `output/bons_commande`, ni à `lot3_verite.json`. Le script lit la base en lecture seule.
- **Partie visuelle = le PDF existant, tel quel.** N'en refais pas le rendu : prends les octets du PDF existant de la facture et embarque-y le XML. Ainsi le PDF et le XML portent exactement les mêmes valeurs. Pour les scans (P12, P22), la partie visuelle reste le scan.
- **Valeurs du XML.** Lots 1 et 2 : valeurs des tables `factures`, `lignes_facture`, `tva_facture`. Lot 3 : valeurs **imprimées** des tables `pieges_*` (le piège doit survivre dans le XML : IBAN différent, taux à 19,6 %, raison sociale approchante, etc.). Aucune valeur inventée ; un champ absent de la base reste absent du XML s'il est facultatif.
- **Champs EN 16931 à renseigner au minimum** (vérifie chaque identifiant BT et sa place dans le XML CII dans la documentation de la norme ou de la bibliothèque `factur-x`, ne les devine pas) :
  - numéro (BT-1), date d'émission (BT-2), type 380 (BT-3), devise EUR (BT-5), échéance (BT-9) et conditions de paiement (BT-20) ;
  - **référence du bon de commande (BT-13)** : le numéro de BC imprimé, absent si la facture n'en imprime pas (P03, P15) ;
  - vendeur : raison sociale, SIREN (schéma `0002`), n° de TVA intracommunautaire, adresse ;
  - acheteur : Smart Token (table `clients`) ;
  - lignes : désignation, quantité, unité, prix unitaire HT, taux de TVA, montant HT ;
  - ventilation de TVA par taux (catégorie `S`) et totaux HT, TVA, TTC ;
  - moyen de paiement virement SEPA (code 58) avec l'IBAN **imprimé** et le BIC.
- **Pièges du lot 3 dans le canal PA.** Une PA refuse une facture non conforme à la norme : elle n'arrive jamais chez l'acheteur. Applique ces trois règles, dans cet ordre :
  - **R1 — bloquée en amont** : numéro absent (C1) ou calculs internes faux (C2) ⇒ facture **non produite** dans `output/facturx/` ; dans la vérité : `transmise = false`, `motif_blocage` = règle EN 16931 enfreinte (nomme la règle, par exemple BR-02 pour le numéro, BR-CO-10 pour la somme des lignes). Cas attendus : **P01, P02, P30**.
  - **R2 — le scan ne gêne plus** : le critère C11 (lisibilité) disparaît, puisque les données viennent du XML. Recalcule la couleur et le verdict selon la matrice v0.3 sans C11. Cas attendus : **P12 → vert `OK`**, **P22 → vert `OK`**.
  - **R3 — tout le reste est inchangé** : couleur, critères et verdicts identiques à `lot3_verite.json`.
  - Bilan attendu du lot 3 dans le canal PA : **27 transmises** (11 rouges, 9 oranges, 7 verts) et 3 bloquées. Si ton calcul donne autre chose, arrête-toi et explique l'écart au lieu de forcer le résultat.
- **Lots 1 et 2** : toutes transmises, toutes vertes `OK`, comme dans le canal mail.
- **Noms de fichiers** : `{numero}.pdf` dans `output/facturx/`. Aucun indice de piège dans le nom, les métadonnées du PDF ou le XML (ni « piege », « lot3 », « P01 », « doublon », « facturx_test »…). Pour P09 (copie conforme d'une facture du lot 2, même numéro) : `{numero}_1.pdf`, comme dans le canal mail.
- **Déterminisme** : deux exécutions donnent les mêmes fichiers (sha256 identiques). Si la bibliothèque injecte la date du moment dans les métadonnées ou le XMP, fixe-la à la date d'émission de la facture. Si c'est impossible, dis-le et dis pourquoi.
- **PDF/A-3** : la conformité PDF/A-3 complète n'est **pas** exigée dans ce ticket (le PDF source vient de ReportLab). Le XML doit, lui, être valide. Signale dans le livrable ce qui manquerait pour une conformité PDF/A-3 stricte.
- Toute ambiguïté non tranchée ici : choisis l'option la plus conservatrice et signale-la dans le livrable.

## Format de `facturx_verite.json`

```json
{
  "profil": "EN 16931",
  "matrice_version": "0.3",
  "date_du_jour": "2025-04-30",
  "factures": [
    {
      "numero": "FA-040-2025-0008",
      "lot": 3,
      "piege_id": "P12",
      "fichier": "FA-040-2025-0008.pdf",
      "transmise": true,
      "motif_blocage": null,
      "couleur_canal_mail": "rouge",
      "couleur_canal_pa": "vert",
      "verdict_canal_pa": "OK",
      "criteres_canal_pa": {},
      "regle_appliquee": "R2",
      "ttc_xml": 318.60,
      "sha256": "…"
    }
  ]
}
```

`piege_id`, `couleur_canal_mail` et `regle_appliquee` valent `null` pour les lots 1 et 2 (couleur mail `vert`). Pour les factures bloquées, `fichier`, `sha256` et `ttc_xml` valent `null`.

## Contrôles (le script échoue si l'un d'eux échoue)

1. **XSD** : chaque XML est valide contre le schéma Factur-X EN 16931 (option de validation de la bibliothèque `factur-x`).
2. **Aller-retour** : pour chaque fichier produit, ré-extrais le XML du PDF et compare à la base, au centime : numéro, date, SIREN vendeur, BC (BT-13), HT, TVA, TTC, IBAN, nombre de lignes.
3. **Cohérence interne** : pour toutes les factures transmises, somme des lignes = total HT, ventilation de TVA = total TVA, HT + TVA = TTC (c'est ce que vérifierait une PA). Une facture qui échoue ici alors qu'elle n'est pas en R1 ⇒ erreur.
4. **Comptes** : 327 fichiers produits (300 + 27), 3 bloquées, bilan du lot 3 conforme à R1–R3.
5. **Non-régression** : sha256 de `factures.db`, de `lot3_verite.json` et de tous les PDF de `output/factures` et `output/bons_commande` identiques avant et après l'exécution.
6. **Déterminisme** : lance le script deux fois ; les sha256 des 327 fichiers et des deux JSON sont identiques.

## Livrable (dans ta réponse, pas dans un fichier)

- Liste des fichiers créés et modifiés.
- Sortie des 6 contrôles.
- Tableau des 30 pièges : couleur canal mail → couleur canal PA, règle appliquée.
- Les ambiguïtés rencontrées et ce que tu as choisi.
- Ce qui manquerait pour un PDF/A-3 strict.

Ne commite rien : l'architecte relit avant.
