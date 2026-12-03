# Backlog — dibou-lab

*Mis à jour le 4 décembre 2026*

| Statut | Signification | Nombre |
|---|---|---|
| ✅ Fait | Terminé et vérifié | 30 |
| 🔄 En cours | Quelqu'un travaille dessus | 0 |
| ⬜ Pas encore fait | Pas démarré | 20 |
| ❌ Erreur | Cassé, à corriger | 0 |

**Qui** : Toi · Claude (conception, revue) · Antigravity (environnement, Odoo) · Grok Build (agent Dibou) — répartition proposée.
**Lecture** : les tickets sont classés par ordre de priorité, le plus urgent en haut. Le numéro est un identifiant, pas un rang.
**Interrupteurs prévus** : [interrupteurs.md](interrupteurs.md)
**Détails, décisions et risques** : [docs/backlog_v0.1_archive.md](docs/backlog_v0.1_archive.md)

---

## 1. À traiter tout de suite (en cours et erreurs)

*Aucun ticket en cours ni en erreur — le jalon technique `env-v0.1` est complet et vérifié.*

---

## 2. Prochaines étapes : cadrage `env-v0.1` (documents, pas de code)

| # | Statut | Ticket | Terminé quand… | Qui |
|---|---|---|---|---|
| 53 | ⬜ Pas encore fait | Lot 3 : 30 factures pièges + fichier de vérité | 30 factures conçues contre la matrice (rouges, oranges, presque-pièges qui doivent rester verts, cumuls) ; fichier de réponses attendues, jeu dev / test 15 / 15 ; lots 1 et 2 inchangés. Prompt prêt : [docs/prompts/grok_lot3_pieges.md](docs/prompts/grok_lot3_pieges.md) | Grok Build |
| 54 | ⬜ Pas encore fait | Charger le lot 3 dans Odoo et Mailpit | BC du lot 3 dans Odoo, 30 mails dans Mailpit (doublons exacts inclus), `check_env.py` mis à jour | Antigravity |
| 19 | ⬜ Pas encore fait | Contrat de verdicts et contrat de saisie | Liste fermée des verdicts ; liste des champs d'une facture brouillon, confirmés sur Odoo 20 | Claude |
| 20 | ⬜ Pas encore fait | Finaliser le persona | Fournisseurs incohérents (Alimenta, ChimiePro, HydroTech) tranchés ; chaque manager rattaché à une BU | Claude + Toi |

---

## 3. Ensuite : Dibou saisit toutes les factures (mode green)

*Dibou lit chaque mail, extrait le PDF, rapproche du bon de commande et saisit la facture en **brouillon**. Rien n'est validé sans l'équipe. Puis on suit les résultats.*

| # | Statut | Ticket | Terminé quand… | Qui |
|---|---|---|---|---|
| 48 | ⬜ Pas encore fait | Socle des interrupteurs (`DIBOU_MODE`, `DIBOU_WRITE_LEVEL`, `DIBOU_KILL_SWITCH`, `DIBOU_AI`) | Lus depuis l'environnement ; valeur absente ou invalide = valeur sûre (testé) ; chaque décision enregistre leurs valeurs | Grok Build |
| 31 | ⬜ Pas encore fait | Compte Odoo `dibou_green` : brouillons seulement | Il crée et modifie des brouillons et joint le PDF ; toute validation est refusée (test automatique) ; `DIBOU_MODE` absent = green | Antigravity + Grok Build |
| 28 | ⬜ Pas encore fait | Lire la boîte mail et extraire les PDF | Les données de chaque facture sont extraites, avec contrôle HT + TVA = TTC | Grok Build |
| 23 | ⬜ Pas encore fait | Rapprochement et verdict à règles fixes | Pour chaque facture : bon de commande trouvé, fournisseur reconnu, montants cohérents ; un verdict au format du contrat | Grok Build |
| 32 | ⬜ Pas encore fait | Saisir les 300 factures en brouillon dans Odoo | Dans l'ordre des dates, PDF joint, bon de commande lié ; relancer ne crée aucun doublon ; chaque validation note qui l'a faite (toi ou Claude) | Grok Build |
| 25 | ⬜ Pas encore fait | Journal des décisions | Chaque décision note facture, verdict, version, mode et validateur | Grok Build |
| 52 | ⬜ Pas encore fait | Tableau de suivi de Dibou | Par lot : factures saisies, en alerte, en erreur ; écart avec la base SQLite champ par champ ; lisible d'un coup d'œil | Grok Build |
| 29 | ⬜ Pas encore fait | Mesurer la qualité de la saisie | Précision par champ et par layout, comparée à la base SQLite | Grok Build |
| 21 | ⬜ Pas encore fait | Compte Odoo en lecture seule pour le suivi | Une tentative d'écriture est refusée, avec un test automatique | Antigravity |

---

## 4. Après : mesurer, durcir, comptabiliser

| # | Statut | Ticket | Terminé quand… | Qui |
|---|---|---|---|---|
| 24 | ⬜ Pas encore fait | Banc de mesure | Résultats par type d'anomalie, avec les faux négatifs mis en évidence | Grok Build |
| 26 | ⬜ Pas encore fait | Ajouter l'IA sur les cas flous | Essais limités ; en cas de doute, renvoi à l'humain | Grok Build |
| 27 | ⬜ Pas encore fait | Comparer règles fixes et IA | Tableau de résultats et décision écrite : l'IA apporte-t-elle quelque chose ? | Claude + Grok Build |
| 49 | ⬜ Pas encore fait | Déclencheur d'événements (`DIBOU_TRIGGER` : `manual`, `poll`, `event`) | Dibou se réveille à l'arrivée d'un nouveau mail ; chaque mail traité une seule fois ; plafond par heure ; rattrapage au démarrage | Grok Build |
| 33 | ⬜ Pas encore fait | Comptabilisation automatique (mode blue) | Compte `dibou_blue` avec le droit de valider ; seules les factures vertes sont comptabilisées ; coupe-circuit vers green | Antigravity + Grok Build |
| 34 | ⬜ Pas encore fait | Comparer blue et green | Même lot rejoué deux fois ; écarts mesurés par champ | Claude + Grok Build |
| 35 | ⬜ Pas encore fait | Dibou dans Docker, mode ombre, contrôle par sondage | Une commande lance tout ; 1 facture sur 20 revérifiée ; seuil d'alerte actif | Antigravity + Grok Build |

---

## 5. Fait

| # | Statut | Ticket |
|---|---|---|
| 36 | ✅ Fait | Générateur de données : 200 factures PDF, 200 bons de commande PDF, base SQLite, 20 layouts |
| 37 | ✅ Fait | Docker : PostgreSQL 16 et Odoo 20 CE, volumes persistants |
| 38 | ✅ Fait | Mots de passe sortis du code (`.env` et `.env.example`) |
| 39 | ✅ Fait | Société paramétrée (SIREN, TVA, adresse, euro, français) |
| 40 | ✅ Fait | Modules Facturation, Achats, Localisation France ; plan comptable de 649 comptes ; comptabilité analytique |
| 41 | ✅ Fait | Plan analytique et les 5 BU |
| 42 | ✅ Fait | 40 fournisseurs et leurs IBAN dans Odoo |
| 43 | ✅ Fait | Boîte mail Mailpit (`factures@smarttoken.fr`) |
| 44 | ✅ Fait | Script d'envoi des mails, testé sur 5 factures |
| 45 | ✅ Fait | Dépôt GitHub créé, cloné, `.gitignore` en place, dossiers rangés dans `dibou-lab/` |
| 46 | ✅ Fait | Persona : Dibou défini (agent IA, jamais de paiement, interrupteur blue/green) |
| 47 | ✅ Fait | Décisions d'architecture prises (blue/green, matrice de jugement) |
| 4 | ✅ Fait | Décision : date du jour fictive de l'entreprise = **30 avril 2025** (variable `DIBOU_TODAY`) |
| 5 | ✅ Fait | Décision : Odoo démarre sans aucune facture ; Dibou saisit lui-même les 300 factures (lot 1 puis lot 2) reçues par mail, dans l'ordre des dates |
| 1 | ✅ Fait | Premier commit et push sur GitHub |
| 50 | ✅ Fait | Lot 2 généré : 100 FA + 100 BC (10/03–30/04/2025), délai BC→FA variable 1–21 j, checksum lot 1 inchangé, `generate_lot2.py` + colonne `lot` |
| 10 | ✅ Fait | 12 comptes de charge PCG (6 chiffres) et 13 catégories/articles de dépense créés dans Odoo (`seed_bons_commande.py`) |
| 11 | ✅ Fait | 10 managers créés comme utilisateurs Odoo (droits Achats uniquement, 0 droit Facturation) et rattachés aux 300 BC (`seed_managers.py`) |
| 12 | ✅ Fait | 300 bons de commande (lots 1 et 2) importés et confirmés dans Odoo, 0 écart de totaux vs SQLite au centime, aucune facture dans Odoo (`seed_bons_commande.py`) |
| 9 | ✅ Fait | `send_factures_mail.py` rendu idempotent via l'API Mailpit (`MessageID`) : 2 exécutions consécutives donnent 300 mails, pas 600 |
| 14 | ✅ Fait | 300 factures PDF (lots 1 et 2) envoyées dans Mailpit (`factures@smarttoken.fr`), classées par date d'émission (19/01/2024 → 30/04/2025) |
| 2 | ✅ Fait | `seed_referentiels.py` vérifié : SIRET & BIC confirmés sur F-001/F-002/F-003, second lancement sans doublon (5 BU, 40 fournisseurs, 40 IBAN) |
| 3 | ✅ Fait | `pypdf>=4.0` ajouté à `facture_pdf/requirements.txt` ; `facture_pdf/verify.py` passe 5/5 (300 PDF, 0 écart BC≠FA) |
| 7 | ✅ Fait | Versions Docker figées dans `odoo/docker-compose.yml` (`postgres:16.16`, `odoo:20.0-20261123`, `axllent/mailpit:v1.34.1`) |
| 8 | ✅ Fait | Ports Docker restreints à `127.0.0.1` uniquement (`8069`, `8025`, `1025`) et `ODOO_URL=http://127.0.0.1:8069` |
| 15 | ✅ Fait | Script de contrôle global `odoo/scripts/check_env.py` : 26/26 contrôles au vert (Odoo, BU, fournisseurs, managers, 300 BC au centime, compta équilibrée, 300 mails Mailpit) |
| 16 | ✅ Fait | Commande unique idempotente `odoo/scripts/setup_env.py` testée et validée de bout en bout |
| 6 | ✅ Fait | `README.md` d'installation de zéro rédigé à la racine du dépôt |
| 17 | ✅ Fait | Circuit achats → facture → paiement, acteurs et séparation des tâches : [docs/circuit_achats.md](docs/circuit_achats.md) |
| 18 | ✅ Fait | Matrice de jugement v0.2 approuvée (11 critères, montant entre 50 et 500 €) : [docs/matrice_jugement.md](docs/matrice_jugement.md) |
