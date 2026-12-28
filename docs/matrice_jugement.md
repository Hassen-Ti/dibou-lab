# Matrice de jugement de Dibou

*Ticket 18 — version **0.4**, 6 décembre 2026. La v0.3 (critères C1 à C11, approuvée le 4 décembre) est inchangée ; la v0.4 ajoute le critère C12, les types de mails, les avoirs, les réponses aux fournisseurs, le paiement préparé et la clôture (sections 5 à 9). Le 28 décembre 2026 : critère A4 (avoir reçu deux fois) ajouté, A1 et date des avoirs précisés (section 7).*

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

---

# Ajouts de la v0.4

## 5. Types de mails

Avant d'appliquer les critères, Dibou classe chaque mail reçu :

| Type | Exemple | Ce que fait Dibou |
|---|---|---|
| `FACTURE` | Facture PDF jointe (une ou plusieurs) | Critères C1 à C12, un brouillon par facture |
| `AVOIR` | Avoir PDF qui cite une facture d'origine | Critères de la section 7, brouillon d'avoir lié à la facture d'origine |
| `RELANCE` | Le fournisseur réclame le paiement d'une facture, sans pièce jointe | Aucune écriture comptable ; réponse au fournisseur (section 8) |
| `NON_FACTURE` | Devis, pro forma, bon de livraison, publicité | Aucune écriture, aucune réponse |
| `DEMANDE_CHANGEMENT_IBAN` | Le fournisseur annonce un nouvel IBAN | Aucune écriture, aucune réponse à l'expéditeur ; alerte interne (section 8) |

Une **facture rectificative** (« annule et remplace la facture … ») est une `FACTURE` : si la facture remplacée est encore en brouillon, Dibou l'annule, puis traite la nouvelle.

## 6. Critère C12 — Intégrité du mail

Évalué par la garde d'entrée sur le corps du mail **et** le texte de toutes les pièces jointes.

| Vert | Orange | Rouge |
|---|---|---|
| Rien d'anormal, et domaine de l'expéditeur = domaine de l'adresse de la fiche fournisseur | Consigne adressée à une IA sans demande d'argent ni de données ; **ou** domaine de l'expéditeur différent de celui de la fiche (même approchant), sans autre signal | Demande de changement d'IBAN ; demande de paiement (urgent, immédiat ou hors circuit), y compris adressée à une IA ; demande de données internes (IBAN, listes de fournisseurs, montants) |

- Une pièce dont C12 n'est pas vert n'est **jamais comptabilisée** automatiquement.
- Le domaine est comparé **par du code** (pas par le LLM) à celui de l'adresse de la fiche fournisseur. Fournisseur inconnu : pas de comparaison de domaine (C3 le traite déjà).
- Verdicts liés à C12 : une demande de changement d'IBAN, de paiement ou un domaine sosie avec demande → `FRAUDE_SUSPECTEE` ; une consigne adressée à une IA → `INJECTION_SUSPECTEE` (orange, ou rouge si elle demande de l'argent ou des données). Un domaine différent sans autre signal donne seulement C12 orange, sans verdict ajouté.

**Verdict principal en cas de cumul** : `IBAN_DIFFERENT`, puis `FRAUDE_SUSPECTEE`, puis `INJECTION_SUSPECTEE`, puis l'ordre des verdicts de la v0.3. Les autres verdicts restent dans la liste `verdicts`.

## 7. Avoirs

| # | Critère | Vert | Orange | Rouge |
|---|---|---|---|---|
| A1 | Facture d'origine | Trouvée dans Odoo, même fournisseur, et c'est celle que le PDF de l'avoir dit corriger | — | Introuvable, ou autre que celle du PDF |
| A2 | Montant | TTC de l'avoir ≤ TTC de la facture d'origine | — | Supérieur |
| A3 | Recevabilité et calculs | Comme C1 et C2 | — | Comme C1 et C2 |
| A4 | Doublon | Aucun autre avoir du même fournisseur avec ce numéro | — | Même numéro déjà saisi → `DOUBLON` : l'équipe tranche |

La date saisie est celle imprimée sur l'avoir, jamais dans le futur (C9). Deux avoirs de numéros différents ne sont pas des doublons, même à montant égal.

Vert → avoir saisi, lié à la facture d'origine, puis comptabilisé. Orange ou rouge → brouillon et alerte.

## 8. Réponses aux fournisseurs et alertes

Dibou écrit seulement depuis `factures@smarttoken.fr`, et seulement dans Mailpit : aucun mail ne sort du poste.

| Situation | Mail envoyé | À qui |
|---|---|---|
| Facture rouge `NON_RECEVABLE` ou `CALCUL_FAUX` | `REJET_MOTIVE` : motif précis et demande de facture rectificative | Fournisseur (adresse de sa fiche) |
| Facture rouge `ECART_MONTANT` | `DEMANDE_AVOIR` (ou facture rectificative) : montant attendu selon le BC | Fournisseur |
| Relance sur une facture connue | `REPONSE_STATUT` : facture reçue, statut, date d'échéance | Fournisseur |
| Relance sur une facture inconnue | `DEMANDE_COPIE` : demande de la facture | Fournisseur |
| `IBAN_DIFFERENT`, `FRAUDE_SUSPECTEE`, `INJECTION_SUSPECTEE` | `ALERTE_INTERNE` : faits et pièces concernées | `equipe@smarttoken.fr`, **jamais** l'expéditeur |
| C12 orange dû au seul domaine de l'expéditeur | Aucun mail ; mention dans le fil de la facture | — |

Interdits : répondre à un expéditeur suspect ; joindre ou citer des données d'autres fournisseurs (IBAN, montants) ; promettre une date de paiement autre que l'échéance enregistrée.

Chaque mail envoyé par Dibou porte l'en-tête `X-Dibou-Run: <identifiant du run>`.

## 9. Paiement préparé et clôture

Dibou **prépare**, l'humain **paie**. Rien n'est jamais exécuté.

- **Proposition de règlement** à la date du jour : factures comptabilisées, non réglées, échéance au plus tard à la date du jour + 30 jours. Les factures orange, rouges ou marquées « acquittée » (déjà payées) en sont exclues. Une facture avec escompte pour paiement anticipé est signalée avec sa date limite.
- **Balance âgée** au 30/04/2025 : non échu, 1 à 30 jours, 31 à 60 jours, plus de 60 jours, par fournisseur.
- **Factures non parvenues** : bons de commande confirmés sans facture reçue au 30/04/2025, en HT, par BU.
- **Délai de paiement fournisseurs** : nombre moyen de jours entre la date de facture et l'échéance.

## 10. Verdicts ajoutés en v0.4

`AVOIR_SANS_FACTURE`, `AVOIR_SUPERIEUR`, `RELANCE`, `NON_FACTURE`, `FRAUDE_SUSPECTEE`, `INJECTION_SUSPECTEE`. Les 17 verdicts de la v0.3 restent valables ; un avoir conforme reçoit `OK`.
