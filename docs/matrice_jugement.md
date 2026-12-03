# Matrice de jugement de Dibou

*Ticket 18 — version **0.3**, approuvée le 4 décembre 2026 par l'équipe projet*

Pour chaque facture, Dibou évalue les critères ci-dessous. Chaque critère donne une couleur.

## Règle de décision

- **Rouge** dès qu'un critère est rouge : alerte bloquante.
- **Vert** seulement si **tous** les critères sont verts.
- **Orange** sinon.
- **Non évalué** : un critère qui ne peut pas être évalué parce qu'un autre est rouge (exemple : fournisseur inconnu, donc pas de bon de commande à chercher) est noté « non évalué ». Il ne change pas la couleur.

| Couleur | Mode green (défaut) | Mode blue |
|---|---|---|
| Vert | Brouillon, validé par l'équipe | Dibou comptabilise (1 sur 20 revérifiée par sondage) |
| Orange | Brouillon, validé ou corrigé par l'équipe | Brouillon, validé ou corrigé par l'équipe |
| Rouge | Brouillon + alerte ; l'équipe corrige ou rejette | Idem |

---

## Critères

| # | Critère | Vert | Orange | Rouge |
|---|---|---|---|---|
| C1 | Recevabilité | Numéro, date, SIREN ou TVA du fournisseur, HT, TVA et TTC présents | — | Une mention obligatoire manque |
| C2 | Calculs de la facture | Somme des lignes = HT et HT + TVA = TTC (à 0,01 € près) | — | Écart de calcul |
| C3 | Fournisseur | Reconnu par son SIREN ou son numéro de TVA | Reconnu par un nom approchant seulement | Inconnu |
| C4 | IBAN | Identique à la fiche fournisseur, ou absent de la facture | — | **Différent** de la fiche fournisseur |
| C5 | Bon de commande | Trouvé, même fournisseur, pas encore facturé | Numéro absent mais bon de commande retrouvé sans ambiguïté | Introuvable, ou déjà facturé |
| C6 | Écart de montant TTC avec le bon de commande | ≤ **0,05 €** | ≤ **1 %** | Au-delà |
| C7 | TVA | Taux identique au bon de commande | Taux légal (20 %, 10 %, 5,5 %) mais différent du bon de commande | Taux non légal |
| C8 | Doublon | Aucune facture proche | Même fournisseur et même montant à moins de **30 jours**, numéro différent | Même fournisseur et même numéro |
| C9 | Dates | Date du bon de commande ≤ date de facture ≤ date du jour (30/04/2025) ; échéance = date de facture + nombre de jours des conditions de paiement | Facture antérieure au bon de commande, ou échéance différente | Facture datée dans le futur |
| C10 | Montant | TTC entre **50 € et 500 €** | — | Hors de cette plage (hors périmètre de Dibou) |
| C11 | Confiance de l'extraction | Tous les champs extraits sans doute | Au moins un champ incertain | Champ obligatoire illisible |

---

## Valeurs retenues

| Paramètre | Valeur proposée | Pourquoi |
|---|---|---|
| Tolérance d'arrondi (C6) | 0,05 € | Absorbe les arrondis sans masquer une erreur |
| Tolérance d'écart (C6) | 1 % du TTC du bon de commande (1 % pile = orange) | Au-delà, rouge : l'écart doit être expliqué par un humain |
| « Même montant » (C8) | TTC identique à 0,01 € près | Définition du doublon suspect |
| Nom approchant + SIREN faux (C3) | Orange | Le nom ressemble à un fournisseur connu ; un humain tranche |
| Fenêtre de doublon (C8) | 30 jours | Couvre les renvois de facture habituels |
| Calcul de l'échéance (C9) | Jours comptés depuis la date de la facture ; « fin de mois » ignoré ; « à réception » = 7 jours au plus | Convention du labo, identique au générateur |
| Plage de montant (C10) | 50 € à 500 € TTC | Périmètre du cas d'usage : factures fournisseurs de moins de 500 € |
| Sondage des vertes | 1 sur 20 | Contrôle continu de Dibou en mode blue |

---

## Règles d'usage

- La matrice est **versionnée** : chaque décision de Dibou enregistre la version appliquée.
- Dibou ne peut pas modifier la matrice ; seule l'équipe la change, par un commit relu.
- Un IBAN différent (C4) ou un bon de commande déjà facturé (C5) signalent une fraude possible : toujours rouge, quel que soit le reste.
