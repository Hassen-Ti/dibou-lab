# Persona — Société What is a Smart Token SAS

## Identité

| Champ | Valeur |
|---|---|
| Raison sociale | Société What is a Smart Token SAS |
| Forme | SAS |
| Siège | 120 avenue Tony Garnier, 69007 Lyon |
| Secteur | Éditeur / opérateur de **tokens intelligents** (IA + API) |
| Site mental | `smarttoken.fr` |
| Tone of voice | Tech, direct, un peu décalé, jamais corporate-froid |

## Ce qu’elle fait (métier)

**What is a Smart Token** conçoit et vend des **tokens intelligents** : unités d’accès, de calcul ou d’autorisation enrichies par de l’IA, destinées aux équipes produit, data et intégrateurs.

### Offre type
- Packs de tokens API (inference, embedding, orchestration)
- Tokens « métier » (accès contextualisé à des workflows clients)
- Console de monitoring consommation / quotas / coûts
- Accompagnement d’intégration (léger) et support technique

### Ce qu’elle n’est pas
- Pas un transporteur / pure player logistique
- Pas une marketplace grand public
- Pas un cabinet de conseil classique (même si elle achète du conseil)

## Positionnement

> « Un token, ce n’est plus juste un string opaque : c’est une unité intelligente, traçable et pilotable. »

- **Clients** : scale-ups SaaS, ESN, équipes data/ML, directions digitales
- **Concurrent mental** : fournisseurs d’API LLM / plateformes d’accès IA, mais avec une couche « token gouvernance »
- **Promesse** : simplicité d’achat, maîtrise des coûts, tokens utilisables en prod sans magie noire

## Organisation interne (achats)

Les dépenses fournisseurs sont portées par **5 Business Units** :

| BU | Rôle | Types d’achats attendus |
|---|---|---|
| **Siège** | Direction, admin, RH, finance | Fournitures, conseil, formation, services généraux |
| **Informatique** | Eng, platform, data, SRE | Cloud, hardware, telecom/IT, sous-traitance tech |
| **Logistique** | Supply des ops tokens / shipping kits / flux physiques annexes | Transport, emballage, pièces, maintenance flow |
| **Sites & Facilities** | Bureaux Lyon + sites techniques | Entretien, énergie, clim, sécurité, propreté |
| **Marketing & Communication** | Acquisition, brand, events | Print, signalétique, AV, goodies, event |

## Personas internes (managers acheteurs)

Déjà en base — ils passent les bons de commande :

1. Camille Durand — Directrice des Achats  
2. Alexandre Martin — Engineering Manager  
3. Sophie Leroy — Head of Operations  
4. Julien Petit — Product Manager  
5. Léa Moreau — Responsable Finance  
6. Hugo Roux — Tech Lead Platform  
7. Inès Garcia — People Manager  
8. Noah Blanc — Growth Manager  
9. Zoé Faure — Office Manager  
10. Milo Chevalier — CTO  

## Agent IA de comptabilité fournisseurs

- **Dibou** — agent IA qui reçoit les factures fournisseurs, les saisit en brouillon dans Odoo, les rapproche des bons de commande, lève les alertes et peut les comptabiliser.
- Ne passe pas de bons de commande. Ne paie jamais.
- Feature flag `DIBOU_MODE` : **blue** = Dibou agit seul ; **green** (défaut) = Dibou propose, l'équipe projet valide.
- Validation en mode green : l'équipe projet (prévalidation possible par Claude, décision finale humaine).

## Besoins d’achat réalistes (ce que le persona autorise)

**Très cohérent**
- Cloud / SaaS / licences / support IT
- Matériel informatique & réseau
- Conseil / audit / formation
- Fournitures de bureau & print
- Facilities (nettoyage, clim, sécu, énergie)
- Event / signalétique / AV (lancement produit, meetups)

**Cohérent en secondaire**
- Petite logistique (envoi kits hardware, goodies, matériel event)
- Emballages, palettes, transport express ponctuel
- Maintenance technique de locaux / lab

**Peu cohérent / à revoir**
- Fournisseurs trop « industrie lourde / agro / pharma / agricole » sans lien produit
- Achats qui ressemblent à une activité d’entrepôt ou d’usine, alors que le cœur est software/API

## Contraintes fiction utiles

- TTC factures fournisseurs : 50–500 € (petits achats / abonnements / prestations ponctuelles)
- ~40 fournisseurs, 330 factures (lots 1 à 3, dont 30 pièges), 325 BC ; chaque facture des lots 1 et 2 a son BC (factures sans BC prévues en phase 2, ticket 66)
- Imputation comptable PCG classe 6 + catégories de dépense
- Factures PDF avec 20 layouts ; ~4 fournisseurs logo

## Résumé one-liner

**Société What is a Smart Token SAS** est une scale-up lyonnaise qui vend des tokens IA pilotables ; elle achète surtout de l’IT, du cloud, des services et du run de bureau — pas du fret comme métier.
