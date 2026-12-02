# Backlog — dibou-lab

*Mis à jour le 2 décembre 2026*

| Statut | Signification | Nombre |
|---|---|---|
| ✅ Fait | Terminé et vérifié | 14 |
| 🔄 En cours | Quelqu'un travaille dessus | 2 |
| ⬜ Pas encore fait | Pas démarré | 34 |
| ❌ Erreur | Cassé, à corriger | 1 |

**Qui** : Toi · Claude (conception, revue) · Antigravity (environnement, Odoo) · Grok Build (agent Dibou) — répartition proposée.
**Lecture** : les tickets sont classés par ordre de priorité, le plus urgent en haut. Le numéro est un identifiant, pas un rang.
**Interrupteurs prévus** : [interrupteurs.md](interrupteurs.md)
**Détails, décisions et risques** : [docs/backlog_v0.1_archive.md](docs/backlog_v0.1_archive.md)

---

## 1. À traiter tout de suite (en cours et erreurs)

| # | Statut | Ticket | Terminé quand… | Qui |
|---|---|---|---|---|
| 1 | 🔄 En cours | Premier commit et push | GitHub affiche le code ; aucun secret versionné (`.env`, `odoo.conf`, `factures.db`) | Toi |
| 2 | 🔄 En cours | Vérifier le script `seed_referentiels.py` | Le BIC et le SIRET sont bien enregistrés sur 3 fournisseurs ; un second lancement ne crée aucun doublon | Antigravity |
| 3 | ❌ Erreur | Réparer `facture_pdf/verify.py` | Il cherche les PDF dans `output/pdfs` (ancien chemin) et `pypdf` manque dans `requirements.txt` ; il passe après correction | Antigravity |

---

## 2. Prochaines étapes : finir l'entreprise fictive (jalon `env-v0.1`)

| # | Statut | Ticket | Terminé quand… | Qui |
|---|---|---|---|---|
| 50 | ⬜ Pas encore fait | Générer le lot 2 : 100 factures et 100 bons de commande récents | Factures du 10 mars au 30 avril 2025 ; délai bon de commande → facture variable ; le lot 1 reste identique (somme de contrôle avant/après) ; aucune anomalie | Grok Build |
| 6 | ⬜ Pas encore fait | Écrire le README d'installation | Quelqu'un qui n'a que le README reconstruit l'environnement, dans le bon ordre | Antigravity |
| 7 | ⬜ Pas encore fait | Fixer les versions des images Docker | Mailpit n'est plus en `latest` ; Odoo est figé | Antigravity |
| 8 | ⬜ Pas encore fait | Limiter les ports à ton PC | Odoo et Mailpit répondent sur `127.0.0.1` seulement | Antigravity |
| 9 | ⬜ Pas encore fait | Rendre l'envoi des mails rejouable | Lancer l'envoi deux fois donne 200 mails, pas 400 | Antigravity |
| 10 | ⬜ Pas encore fait | Créer catégories de dépense et comptes de charge | 12 comptes et 13 catégories dans Odoo, chacune liée à son compte | Antigravity |
| 11 | ⬜ Pas encore fait | Créer les 10 managers dans Odoo | Chacun a son rôle et sa BU ; aucun ne peut valider une facture | Antigravity |
| 12 | ⬜ Pas encore fait | Importer les 200 bons de commande du lot 1 | Totaux identiques à la base SQLite, au centime | Antigravity |
| 13 | ⬜ Pas encore fait | Saisir les 200 factures du lot 1 (l'historique) | Comptabilisées, rattachées à leur bon de commande, PDF en pièce jointe ; les factures du lot 2 ne sont pas dans Odoo | Antigravity |
| 51 | ⬜ Pas encore fait | Importer les 100 bons de commande du lot 2 | Confirmés dans Odoo, totaux identiques à la base SQLite ; aucune facture associée | Antigravity |
| 14 | ⬜ Pas encore fait | Envoyer les 100 factures du lot 2 dans la boîte mail | Seules les factures du lot 2 sont dans Mailpit ; date du mail = date d'émission | Antigravity |
| 15 | ⬜ Pas encore fait | Écrire un script de contrôle de l'environnement | Il signale tout écart (facture sans bon de commande, totaux faux, compta déséquilibrée) | Antigravity |
| 16 | ⬜ Pas encore fait | Une commande qui reconstruit toute l'entreprise | Deux exécutions donnent le même état ; tag `env-v0.1` posé | Antigravity |

### Cadrage en parallèle (documents, pas de code)

| # | Statut | Ticket | Terminé quand… | Qui |
|---|---|---|---|---|
| 17 | ⬜ Pas encore fait | Tableau des acteurs et schéma du circuit achat-paiement | Qui fait quoi, qui valide quoi, jusqu'à quel montant | Claude |
| 18 | ⬜ Pas encore fait | Matrice de jugement (vert / orange / rouge) | Critères, seuils et tolérance d'écart écrits et approuvés par toi | Claude + Toi |
| 19 | ⬜ Pas encore fait | Contrat de verdicts et contrat de saisie | Liste fermée des verdicts ; liste des champs d'une facture brouillon, confirmés sur Odoo 20 | Claude |
| 20 | ⬜ Pas encore fait | Finaliser le persona | Fournisseurs incohérents (Alimenta, ChimiePro, HydroTech) tranchés ; chaque manager rattaché à une BU | Claude + Toi |

---

## 3. Ensuite : Dibou lit et contrôle (V1, lecture seule)

| # | Statut | Ticket | Terminé quand… | Qui |
|---|---|---|---|---|
| 21 | ⬜ Pas encore fait | Compte Odoo en lecture seule pour Dibou | Une tentative d'écriture est refusée, avec un test automatique | Antigravity |
| 48 | ⬜ Pas encore fait | Socle des interrupteurs (`DIBOU_MODE`, `DIBOU_WRITE_LEVEL`, `DIBOU_KILL_SWITCH`, `DIBOU_AI`) | Lus depuis l'environnement ; valeur absente ou invalide = valeur sûre (testé) ; chaque décision enregistre leurs valeurs | Grok Build |
| 22 | ⬜ Pas encore fait | Golden set : injecter les anomalies dans le lot 2 | Doublon, écart de montant, nom différent, TVA fausse, sans bon de commande ; fichier de réponses attendues ; 50 factures pour la mise au point, 50 pour le test (jamais utilisées pour régler) | Antigravity |
| 23 | ⬜ Pas encore fait | Baseline à règles fixes, sans IA | Elle sort un verdict pour chaque facture, au format du contrat | Grok Build |
| 24 | ⬜ Pas encore fait | Banc de mesure | Résultats par type d'anomalie, avec les faux négatifs mis en évidence | Grok Build |
| 25 | ⬜ Pas encore fait | Journal des décisions | Chaque décision note facture, verdict, version, mode et validateur | Grok Build |
| 26 | ⬜ Pas encore fait | Ajouter l'IA sur les cas flous | Essais limités ; en cas de doute, renvoi à l'humain | Grok Build |
| 27 | ⬜ Pas encore fait | Comparer baseline et IA | Tableau de résultats et décision écrite : l'IA apporte-t-elle quelque chose ? | Claude + Grok Build |

---

## 4. Plus tard : Dibou saisit et comptabilise (V2 et V3)

| # | Statut | Ticket | Terminé quand… | Qui |
|---|---|---|---|---|
| 28 | ⬜ Pas encore fait | Lire la boîte mail et extraire les PDF | Les données de chaque facture sont extraites, avec contrôle HT + TVA = TTC | Grok Build |
| 49 | ⬜ Pas encore fait | Déclencheur d'événements (`DIBOU_TRIGGER` : `manual`, `poll`, `event`) | Dibou se réveille à l'arrivée d'un nouveau mail ; chaque mail traité une seule fois ; plafond par heure ; rattrapage au démarrage | Grok Build |
| 29 | ⬜ Pas encore fait | Mesurer la qualité de l'extraction | Précision par champ et par layout, comparée à la base SQLite | Grok Build |
| 30 | ⬜ Pas encore fait | Saisie simulée | Dibou écrit un JSON de saisie, sans rien écrire dans Odoo | Grok Build |
| 31 | ⬜ Pas encore fait | Comptes `dibou_green` et `dibou_blue`, choisis par `DIBOU_MODE` | Green ne peut pas comptabiliser (testé) ; le mode par défaut est green | Antigravity + Grok Build |
| 32 | ⬜ Pas encore fait | Créer les brouillons dans Odoo et file de validation | Brouillon avec PDF joint ; chaque validation note qui l'a faite (toi ou Claude) | Grok Build |
| 33 | ⬜ Pas encore fait | Comptabilisation automatique (mode blue) | Seules les factures vertes sont comptabilisées ; coupe-circuit vers green | Grok Build |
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
| 47 | ✅ Fait | Décisions d'architecture prises (blue/green, versions V1 à V3, matrice de jugement) |
| 4 | ✅ Fait | Décision : date du jour fictive de l'entreprise = **30 avril 2025** (variable `DIBOU_TODAY`) |
| 5 | ✅ Fait | Décision : le lot 1 (200 factures) est l'historique dans Odoo ; le lot 2 (100 factures, mars-avril 2025) est la pile à traiter dans la boîte mail |
