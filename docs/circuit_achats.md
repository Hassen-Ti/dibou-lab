# Circuit achats → facture → paiement

*Ticket 17 du backlog — 3 décembre 2026*

Ce document décrit qui fait quoi pour chaque facture fournisseur dans l'entreprise fictive *What is a Smart Token SAS*, et où intervient Dibou.

---

## 1. Le circuit

```mermaid
flowchart TD
    A["1. Commander<br/>Manager · Odoo Achats"] --> B["2. Envoyer la facture<br/>Fournisseur · mail"]
    B --> C["3. Vérifier la recevabilité<br/>Dibou · PDF"]
    C --> D["4. Identifier et rapprocher<br/>Dibou · Odoo"]
    D --> E["5. Saisir en brouillon<br/>Dibou · Odoo Facturation"]
    E --> F{"Couleur<br/>de la matrice"}
    F -- vert --> G["7. Comptabiliser<br/>blue : Dibou · green : équipe"]
    F -- orange --> H["6. Valider ou corriger<br/>Équipe projet"]
    F -- rouge --> I["Alerte bloquante<br/>Équipe projet"]
    H --> G
    I --> H
    G --> J["8. Payer<br/>Finance · hors périmètre"]
```

---

## 2. Les étapes

| # | Étape | Qui | Où | Ce que fait Dibou |
|---|---|---|---|---|
| 1 | Commander | Manager acheteur | Odoo Achats : bon de commande confirmé | Rien (il lit les bons de commande) |
| 2 | Recevoir la facture | Fournisseur → `factures@smarttoken.fr` | Mailpit | Lit le mail et récupère le PDF |
| 3 | Vérifier la recevabilité | Dibou | PDF | Contrôle les mentions obligatoires : numéro, date, SIREN, TVA, montants HT / TVA / TTC |
| 4 | Identifier et rapprocher | Dibou | Odoo : fournisseurs, bons de commande | Retrouve le fournisseur et le bon de commande ; compare montants et TVA ; cherche les doublons ; compare l'IBAN à la fiche fournisseur |
| 5 | Saisir | Dibou | Odoo Facturation, en **brouillon** | Crée la facture : fournisseur, référence, dates, lignes, compte de charge, TVA, BU, PDF joint, bon de commande lié |
| 6 | Valider ou corriger | Équipe projet | Odoo | Propose un verdict, une couleur et une explication |
| 7 | Comptabiliser | Mode green : équipe · mode blue : Dibou, factures **vertes** uniquement | Odoo | Seulement en mode blue |
| 8 | Payer | Finance | Hors périmètre du labo | **Jamais** |

---

## 3. Les acteurs

| Acteur | Qui | Peut | Ne peut pas |
|---|---|---|---|
| Managers acheteurs | 10 utilisateurs Odoo (Camille Durand, Milo Chevalier…) | Créer et confirmer des bons de commande | Saisir, valider ou payer une facture |
| Fournisseurs | 40 sociétés fictives | Envoyer leurs factures par mail | — |
| Dibou, mode green | Compte Odoo `dibou_green` *(à créer, ticket 31)* | Lire ; créer des factures en brouillon | Valider, payer, modifier une fiche fournisseur |
| Dibou, mode blue | Compte Odoo `dibou_blue` *(à créer, ticket 33)* | Idem + comptabiliser les factures vertes | Payer, modifier une fiche fournisseur |
| Équipe projet | Toi (décision finale), Claude (prévalidation) | Valider, corriger, rejeter une facture | — |
| Finance | Léa Moreau, Responsable Finance (persona) | Payer | Hors périmètre du labo |

---

## 4. Séparation des tâches

Une même personne ne fait jamais deux de ces trois rôles sur une facture :

| Commander | Valider / comptabiliser | Payer |
|---|---|---|
| Managers | Équipe projet ou Dibou (blue) | Finance |

Dans une vraie entreprise, le « bon à payer » en cas d'écart est donné par le manager qui a commandé. **Dans le labo, l'équipe projet joue ce rôle.**

---

## 5. Plafonds de validation

| Couleur | Qui décide | Plafond |
|---|---|---|
| Vert | Dibou en mode blue | *À fixer dans la matrice de jugement (ticket 18)* |
| Orange | Équipe projet | Jusqu'à 500 € TTC (toutes les factures du labo) |
| Rouge | Équipe projet, après correction ou rejet | — |
