"""Génération de 40 fournisseurs et 200 factures françaises fictives."""

from __future__ import annotations

import hashlib
import json
import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from .accounting import load_accounting_index, resolve_category, seed_accounting
from .database import ensure_lot_column
from .french_ids import BICS, generate_iban_fr, generate_siren_valid, generate_siret, generate_tva_intracom
from .layouts import LAYOUT_IDS
from .logos import generate_logos

SEED = 42
SEED_LOT2 = 20250430
NB_FOURNISSEURS = 40
NB_FACTURES = 200
NB_FACTURES_LOT2 = 100
NB_FOURNISSEURS_LOGO = 4
TTC_MIN = 50.0
TTC_MAX = 500.0
LOT2_START = date(2025, 3, 10)
LOT2_END = date(2025, 4, 30)
BC_DELAY_MIN_DAYS = 1
BC_DELAY_MAX_DAYS = 21
ROOT_DIR = Path(__file__).resolve().parent.parent
BU_MAPPING_PATH = ROOT_DIR / "data" / "mapping_fournisseurs_bu.json"


def load_bu_mapping(path: Path = BU_MAPPING_PATH) -> tuple[dict[str, str], dict[str, str]]:
    """Retourne (fournisseur → bu_code, bu_code → libellé)."""
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        text = path.read_text(encoding="cp1252")
    raw = json.loads(text)
    code_to_label = {bu["code"]: bu["libelle"] for bu in raw["business_units"]}
    mapping: dict[str, str] = raw["mapping"]
    missing_labels = set(mapping.values()) - set(code_to_label)
    if missing_labels:
        raise ValueError(f"BU inconnues dans le mapping : {sorted(missing_labels)}")
    return mapping, code_to_label

FORMES = [
    ("SARL", 5_000, 80_000),
    ("SAS", 10_000, 250_000),
    ("SASU", 1_000, 50_000),
    ("EURL", 1_000, 30_000),
    ("SA", 37_000, 500_000),
]

VILLES = [
    ("75001", "Paris", "Paris"),
    ("69001", "Lyon", "Lyon"),
    ("13001", "Marseille", "Marseille"),
    ("31000", "Toulouse", "Toulouse"),
    ("44000", "Nantes", "Nantes"),
    ("33000", "Bordeaux", "Bordeaux"),
    ("59000", "Lille", "Lille"),
    ("67000", "Strasbourg", "Strasbourg"),
    ("34000", "Montpellier", "Montpellier"),
    ("35000", "Rennes", "Rennes"),
    ("06000", "Nice", "Nice"),
    ("21000", "Dijon", "Dijon"),
    ("37000", "Tours", "Tours"),
    ("51000", "Reims", "Reims"),
    ("80000", "Amiens", "Amiens"),
    ("76000", "Rouen", "Rouen"),
    ("54000", "Nancy", "Nancy"),
    ("38000", "Grenoble", "Grenoble"),
    ("49000", "Angers", "Angers"),
    ("87000", "Limoges", "Limoges"),
]

RUES = [
    "12 rue de la République",
    "45 avenue Victor Hugo",
    "8 boulevard Haussmann",
    "27 rue du Commerce",
    "3 place de la Liberté",
    "56 rue des Entrepreneurs",
    "19 avenue Jean Jaurès",
    "72 rue Pasteur",
    "14 allée des Peupliers",
    "91 rue de l'Industrie",
    "5 impasse des Lilas",
    "33 cours Lafayette",
    "61 rue Nationale",
    "2 chemin des Vignes",
    "88 avenue de la Gare",
]

NOMS_ENTREPRISES = [
    "Technipro", "MécaPlus", "BureauSoft", "EcoFournitures", "Alimenta",
    "HydroTech", "PrintExpress", "Sécura", "LogiTrans", "ChimiePro",
    "BatiMat", "NetPro Services", "OptiCom", "GreenPack", "MetalForm",
    "DataSystèmes", "AgriConseil", "PharmaDistrib", "ÉlectroVolt", "TextileNord",
    "Céramix", "PapierPlus", "OutillagePro", "ClimAir", "Signalétique",
    "Propreté Plus", "FormaConseil", "Médicalis", "ÉnergieVert", "Plastiform",
    "Audiovisuel Pro", "Sécurité Plus", "JardinConcept", "Imprimerie Moderne",
    "Fournitures Bureau", "Maintenance Indus", "Services RH", "ComptaExpert",
    "Nordis Solutions", "Atlantica Services", "Lumina Design", "Ferforge Industrie",
]

# 4 derniers = fournisseurs avec logo (indices 36-39 après shuffle on fixed list)
FOURNISSEURS_LOGO_NOMS = [
    "Nordis Solutions",
    "Atlantica Services",
    "Lumina Design",
    "Ferforge Industrie",
]

PRODUITS_BIENS = [
    ("Fournitures de bureau assorties", "lot", 20.0),
    ("Cartouches d'encre laser", "u", 45.0),
    ("Papier A4 80g ramette", "ramette", 4.5),
    ("Classeur à levier A4", "u", 3.2),
    ("Câble réseau Cat6 5m", "u", 8.9),
    ("Écran LED 24 pouces", "u", 120.0),
    ("Clavier-souris sans fil", "kit", 28.0),
    ("Disque SSD 500 Go", "u", 55.0),
    ("Toner compatible noir", "u", 35.0),
    ("Boîte archive carton", "u", 2.8),
    ("Masques chirurgicaux boîte x50", "boîte", 6.5),
    ("Gants nitrile boîte x100", "boîte", 9.0),
    ("Produit nettoyant multi-surfaces", "L", 4.2),
    ("Ampoule LED E27 10W", "u", 3.5),
    ("Rouleau film étirable", "u", 7.8),
    ("Palette bois Europe", "u", 12.0),
    ("Vis inox M6 x50", "boîte", 5.5),
    ("Peinture acrylique blanche 5L", "pot", 22.0),
    ("Tuyau PVC Ø32 2m", "u", 6.0),
    ("Filtre à air climatisation", "u", 18.0),
]

SERVICES = [
    ("Prestation de maintenance préventive", "h", 55.0),
    ("Intervention technique sur site", "h", 65.0),
    ("Formation utilisateurs (demi-journée)", "session", 280.0),
    ("Audit de conformité", "forfait", 350.0),
    ("Conseil organisationnel", "j", 450.0),
    ("Hébergement cloud mensuel", "mois", 89.0),
    ("Support téléphonique forfait", "mois", 120.0),
    ("Nettoyage locaux bureaux", "prestation", 95.0),
    ("Transport et livraison express", "trajet", 45.0),
    ("Installation matériel informatique", "forfait", 150.0),
    ("Mise à jour logicielle", "forfait", 75.0),
    ("Contrôle qualité lot", "forfait", 110.0),
    ("Rédaction documentation technique", "h", 48.0),
    ("Location matériel événementiel", "jour", 85.0),
    ("Prestations de secrétariat", "h", 32.0),
]

TAUX_TVA = [20.0, 10.0, 5.5]

CONDITIONS_PAIEMENT = [
    "Paiement à 30 jours date de facture",
    "Paiement à 45 jours fin de mois",
    "Paiement à 30 jours fin de mois",
    "Paiement à réception de facture",
    "Paiement à 60 jours date de facture",
]

PENALITES = (
    "En cas de retard de paiement, seront exigibles une pénalité de retard "
    "égale à trois fois le taux d'intérêt légal, ainsi qu'une indemnité "
    "forfaitaire pour frais de recouvrement de 40 € (art. L441-10 et D441-5 du Code de commerce)."
)

ESCOMPTE = "Pas d'escompte pour paiement anticipé."


def _round2(x: float) -> float:
    return round(x + 1e-12, 2)


def _email(raison: str, rng: random.Random) -> str:
    slug = (
        raison.lower()
        .replace(" ", "")
        .replace("é", "e")
        .replace("è", "e")
        .replace("ê", "e")
        .replace("à", "a")
        .replace("ô", "o")
        .replace("ç", "c")
        .replace("'", "")
    )
    domains = ["fr", "com", "eu"]
    return f"compta@{slug[:20]}.{rng.choice(domains)}"


MANAGERS = [
    ("Camille", "Durand", "Directrice des Achats"),
    ("Alexandre", "Martin", "Engineering Manager"),
    ("Sophie", "Leroy", "Head of Operations"),
    ("Julien", "Petit", "Product Manager"),
    ("Léa", "Moreau", "Responsable Finance"),
    ("Hugo", "Roux", "Tech Lead Platform"),
    ("Inès", "Garcia", "People Manager"),
    ("Noah", "Blanc", "Growth Manager"),
    ("Zoé", "Faure", "Office Manager"),
    ("Milo", "Chevalier", "CTO"),
]


def create_client(conn: sqlite3.Connection, rng: random.Random) -> int:
    cp, ville, _ = ("69007", "Lyon", "Lyon")
    siren = generate_siren_valid(rng)
    cur = conn.execute(
        """
        INSERT INTO clients (raison_sociale, adresse, code_postal, ville, siren, tva_intracommunautaire)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            "Société What is a Smart Token SAS",
            "120 avenue Tony Garnier",
            cp,
            ville,
            siren,
            generate_tva_intracom(siren),
        ),
    )
    return int(cur.lastrowid)


def create_managers(conn: sqlite3.Connection, client_id: int, rng: random.Random) -> list[int]:
    ids: list[int] = []
    for prenom, nom, poste in MANAGERS:
        email = f"{prenom.lower()}.{nom.lower()}@smarttoken.fr"
        for a, b in (("é", "e"), ("è", "e"), ("ê", "e"), ("à", "a"), ("ô", "o"), ("ï", "i")):
            email = email.replace(a, b)
        telephone = f"04 78 {rng.randint(10, 99):02d} {rng.randint(10, 99):02d} {rng.randint(10, 99):02d}"
        cur = conn.execute(
            """
            INSERT INTO managers (client_id, prenom, nom, poste, email, telephone)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (client_id, prenom, nom, poste, email, telephone),
        )
        ids.append(int(cur.lastrowid))
    return ids


def create_fournisseurs(
    conn: sqlite3.Connection,
    rng: random.Random,
    logos_dir: Path,
) -> list[int]:
    logos = generate_logos(logos_dir)
    bu_by_name, bu_labels = load_bu_mapping()
    noms = list(NOMS_ENTREPRISES[:NB_FOURNISSEURS])
    # S'assurer que les 4 noms logo sont inclus
    for nom in FOURNISSEURS_LOGO_NOMS:
        if nom not in noms:
            noms[-1] = nom
    # Placer les 4 avec logo en tête pour mapping logos
    ordered = [n for n in FOURNISSEURS_LOGO_NOMS] + [
        n for n in noms if n not in FOURNISSEURS_LOGO_NOMS
    ]
    ordered = ordered[:NB_FOURNISSEURS]

    unmapped = [n for n in ordered if n not in bu_by_name]
    if unmapped:
        raise ValueError(f"Fournisseurs absents du mapping BU : {unmapped}")

    ids: list[int] = []
    used_sirens: set[str] = set()

    for i, nom in enumerate(ordered):
        forme, cap_min, cap_max = FORMES[i % len(FORMES)]
        capital = float(rng.randint(cap_min // 1000, cap_max // 1000) * 1000)
        cp, ville, rcs_ville = VILLES[i % len(VILLES)]
        adresse = RUES[i % len(RUES)]

        while True:
            siren = generate_siren_valid(rng)
            if siren not in used_sirens:
                used_sirens.add(siren)
                break
        siret = generate_siret(siren, rng)
        tva = generate_tva_intracom(siren)
        iban = generate_iban_fr(rng)
        bic = BICS[i % len(BICS)]
        email = _email(nom, rng)
        has_logo = 1 if i < NB_FOURNISSEURS_LOGO else 0
        logo_path = str(logos[i]) if has_logo else None
        # 20 layouts × 2 fournisseurs chacun (i et i+20 partagent le même layout)
        style = LAYOUT_IDS[i % len(LAYOUT_IDS)]
        bu_code = bu_by_name[nom]
        bu_libelle = bu_labels[bu_code]

        cur = conn.execute(
            """
            INSERT INTO fournisseurs (
                raison_sociale, forme_juridique, capital, adresse, code_postal, ville,
                siren, siret, rcs, tva_intracommunautaire, iban, bic, email,
                has_logo, logo_path, template_style, bu_code, bu_libelle
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                nom,
                forme,
                capital,
                adresse,
                cp,
                ville,
                siren,
                siret,
                f"RCS {rcs_ville}",
                tva,
                iban,
                bic,
                email,
                has_logo,
                logo_path,
                style,
                bu_code,
                bu_libelle,
            ),
        )
        ids.append(int(cur.lastrowid))

    return ids


def _pick_lines(
    rng: random.Random,
    nature: str,
    target_ttc: float,
) -> list[dict]:
    """Construit 1–5 lignes dont le TTC total ≈ target_ttc (borné 50–500)."""
    n_lines = rng.randint(1, 5)
    if nature == "biens":
        catalog = PRODUITS_BIENS
    elif nature == "services":
        catalog = SERVICES
    else:
        catalog = PRODUITS_BIENS + SERVICES

    # Répartition approximative du HT cible
    target_ht = target_ttc / 1.20  # approximation initiale
    weights = [rng.random() + 0.3 for _ in range(n_lines)]
    s = sum(weights)
    parts = [w / s * target_ht for w in weights]

    lines: list[dict] = []
    for part in parts:
        designation, unite, base_pu = rng.choice(catalog)
        taux = rng.choice(TAUX_TVA)
        # Quantité et PU pour approcher le montant HT souhaité
        if part < 15:
            qty = 1.0
            pu = max(5.0, _round2(part))
        else:
            qty = float(rng.choice([1, 2, 3, 4, 5, 10]))
            pu = max(1.0, _round2(part / qty))
        montant_ht = _round2(qty * pu)
        lines.append(
            {
                "designation": designation,
                "quantite": qty,
                "unite": unite,
                "prix_unitaire_ht": pu,
                "taux_tva": taux,
                "montant_ht": montant_ht,
            }
        )

    # Ajuster la dernière ligne pour coller au TTC cible dans [50, 500]
    def compute_ttc(ls: list[dict]) -> float:
        return _round2(sum(_round2(l["montant_ht"] * (1 + l["taux_tva"] / 100)) for l in ls))

    ttc = compute_ttc(lines)
    if ttc < TTC_MIN or ttc > TTC_MAX:
        # Scale all PU proportionally then fine-tune last line
        scale = ((TTC_MIN + TTC_MAX) / 2) / max(ttc, 0.01)
        for l in lines:
            l["prix_unitaire_ht"] = max(0.5, _round2(l["prix_unitaire_ht"] * scale))
            l["montant_ht"] = _round2(l["quantite"] * l["prix_unitaire_ht"])
        ttc = compute_ttc(lines)

    # Fine-tune dernière ligne
    for _ in range(20):
        ttc = compute_ttc(lines)
        if TTC_MIN <= ttc <= TTC_MAX:
            break
        last = lines[-1]
        delta_ttc = ((TTC_MIN + TTC_MAX) / 2) - ttc
        delta_ht = delta_ttc / (1 + last["taux_tva"] / 100)
        new_montant = max(1.0, _round2(last["montant_ht"] + delta_ht))
        last["montant_ht"] = new_montant
        last["prix_unitaire_ht"] = _round2(new_montant / last["quantite"])

    ttc = compute_ttc(lines)
    if ttc < TTC_MIN or ttc > TTC_MAX:
        # Fallback: une seule ligne calibrée
        taux = 20.0
        ht = _round2(rng.uniform(TTC_MIN, TTC_MAX) / 1.20)
        designation, unite, _ = rng.choice(catalog)
        lines = [
            {
                "designation": designation,
                "quantite": 1.0,
                "unite": unite,
                "prix_unitaire_ht": ht,
                "taux_tva": taux,
                "montant_ht": ht,
            }
        ]

    return lines


def _totals(lines: list[dict]) -> tuple[float, float, float, list[tuple[float, float, float]]]:
    by_rate: dict[float, float] = {}
    for l in lines:
        by_rate[l["taux_tva"]] = by_rate.get(l["taux_tva"], 0.0) + l["montant_ht"]
    total_ht = _round2(sum(lines[i]["montant_ht"] for i in range(len(lines))))
    tva_rows = []
    total_tva = 0.0
    for taux, base in sorted(by_rate.items()):
        base_r = _round2(base)
        mt = _round2(base_r * taux / 100)
        tva_rows.append((taux, base_r, mt))
        total_tva = _round2(total_tva + mt)
    total_ttc = _round2(total_ht + total_tva)
    return total_ht, total_tva, total_ttc, tva_rows


def create_factures(
    conn: sqlite3.Connection,
    rng: random.Random,
    fournisseur_ids: list[int],
    client_id: int,
    manager_ids: list[int],
    accounting_index: dict,
) -> None:
    # Répartition : ~5 factures / fournisseur, logo fournisseurs un peu plus
    counts = [NB_FACTURES // NB_FOURNISSEURS] * NB_FOURNISSEURS
    reste = NB_FACTURES - sum(counts)
    for i in range(reste):
        counts[i] += 1

    # S'assurer ~20 factures logo (4 fournisseurs × 5)
    logo_total = sum(counts[:NB_FOURNISSEURS_LOGO])
    if logo_total < 20:
        need = 20 - logo_total
        for i in range(need):
            # Prendre à un fournisseur sans logo
            donor = NB_FOURNISSEURS_LOGO + (i % (NB_FOURNISSEURS - NB_FOURNISSEURS_LOGO))
            if counts[donor] > 1:
                counts[donor] -= 1
                counts[i % NB_FOURNISSEURS_LOGO] += 1

    start = date(2024, 1, 15)
    facture_idx = 0

    for f_idx, fid in enumerate(fournisseur_ids):
        for n in range(counts[f_idx]):
            facture_idx += 1
            nature = rng.choice(["biens", "services", "mixte"])
            target_ttc = rng.uniform(TTC_MIN, TTC_MAX)
            lines = _pick_lines(rng, nature, target_ttc)
            total_ht, total_tva, total_ttc, tva_rows = _totals(lines)

            # Si hors bornes après arrondis, recalibrer
            if not (TTC_MIN <= total_ttc <= TTC_MAX):
                lines = _pick_lines(rng, nature, rng.uniform(80, 400))
                total_ht, total_tva, total_ttc, tva_rows = _totals(lines)

            day_offset = facture_idx * 2 + rng.randint(0, 3)
            date_bc = start + timedelta(days=day_offset - 7)
            date_emission = start + timedelta(days=day_offset)
            date_livraison = date_emission - timedelta(days=rng.randint(0, 5))
            conditions = CONDITIONS_PAIEMENT[f_idx % len(CONDITIONS_PAIEMENT)]
            if "60 jours" in conditions:
                echeance = date_emission + timedelta(days=60)
            elif "45 jours" in conditions:
                echeance = date_emission + timedelta(days=45)
            elif "réception" in conditions:
                echeance = date_emission + timedelta(days=7)
            else:
                echeance = date_emission + timedelta(days=30)

            annee = date_emission.year
            numero_bc = f"BC-{fid:03d}-{annee}-{n + 1:04d}"
            numero_fa = f"FA-{fid:03d}-{annee}-{n + 1:04d}"

            manager_id = manager_ids[(facture_idx - 1) % len(manager_ids)]
            cur = conn.execute(
                """
                INSERT INTO bons_commande (
                    numero, fournisseur_id, client_id, manager_id,
                    date_bc, nature_operation, total_ht, total_tva, total_ttc, pdf_path
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    numero_bc,
                    fid,
                    client_id,
                    manager_id,
                    date_bc.isoformat(),
                    nature,
                    total_ht,
                    total_tva,
                    total_ttc,
                    None,
                ),
            )
            bc_id = int(cur.lastrowid)

            for ordre, line in enumerate(lines, start=1):
                cat_id, compte_id, _code = resolve_category(
                    line["designation"], accounting_index
                )
                line["categorie_depense_id"] = cat_id
                line["compte_comptable_id"] = compte_id
                conn.execute(
                    """
                    INSERT INTO lignes_bon_commande (
                        bon_commande_id, designation, quantite, unite,
                        prix_unitaire_ht, taux_tva, montant_ht, ordre,
                        categorie_depense_id, compte_comptable_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        bc_id,
                        line["designation"],
                        line["quantite"],
                        line["unite"],
                        line["prix_unitaire_ht"],
                        line["taux_tva"],
                        line["montant_ht"],
                        ordre,
                        cat_id,
                        compte_id,
                    ),
                )

            cur = conn.execute(
                """
                INSERT INTO factures (
                    numero, bon_commande_id, fournisseur_id, client_id,
                    date_emission, date_livraison, nature_operation,
                    total_ht, total_tva, total_ttc, date_echeance,
                    conditions_paiement, penalites_retard, indemnite_recouvrement,
                    mention_escompte, pdf_path
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    numero_fa,
                    bc_id,
                    fid,
                    client_id,
                    date_emission.isoformat(),
                    date_livraison.isoformat(),
                    nature,
                    total_ht,
                    total_tva,
                    total_ttc,
                    echeance.isoformat(),
                    conditions,
                    PENALITES,
                    40.0,
                    ESCOMPTE,
                    None,
                ),
            )
            fa_id = int(cur.lastrowid)

            for ordre, line in enumerate(lines, start=1):
                conn.execute(
                    """
                    INSERT INTO lignes_facture (
                        facture_id, designation, quantite, unite,
                        prix_unitaire_ht, taux_tva, montant_ht, ordre,
                        categorie_depense_id, compte_comptable_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        fa_id,
                        line["designation"],
                        line["quantite"],
                        line["unite"],
                        line["prix_unitaire_ht"],
                        line["taux_tva"],
                        line["montant_ht"],
                        ordre,
                        line["categorie_depense_id"],
                        line["compte_comptable_id"],
                    ),
                )

            for taux, base, mt in tva_rows:
                conn.execute(
                    """
                    INSERT INTO tva_facture (facture_id, taux, base_ht, montant_tva)
                    VALUES (?, ?, ?, ?)
                    """,
                    (fa_id, taux, base, mt),
                )


def populate(conn: sqlite3.Connection, logos_dir: Path, seed: int = SEED) -> None:
    rng = random.Random(seed)
    accounting_index = seed_accounting(conn)
    client_id = create_client(conn, rng)
    manager_ids = create_managers(conn, client_id, rng)
    fournisseur_ids = create_fournisseurs(conn, rng, logos_dir)
    create_factures(
        conn, rng, fournisseur_ids, client_id, manager_ids, accounting_index
    )
    conn.commit()


def lot_checksum(conn: sqlite3.Connection, lot: int = 1) -> str:
    """Empreinte stable des factures/BC d'un lot (hors pdf_path)."""
    rows = conn.execute(
        """
        SELECT f.numero, f.date_emission, f.date_livraison, f.date_echeance,
               round(f.total_ht, 2), round(f.total_tva, 2), round(f.total_ttc, 2),
               f.nature_operation, f.conditions_paiement,
               b.numero AS bc, b.date_bc, b.manager_id, f.fournisseur_id
        FROM factures f
        JOIN bons_commande b ON b.id = f.bon_commande_id
        WHERE f.lot = ?
        ORDER BY f.numero
        """,
        (lot,),
    ).fetchall()
    payload = "\n".join("|".join(str(x) for x in row) for row in rows)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def delete_lot(conn: sqlite3.Connection, lot: int, factures_dir: Path, bc_dir: Path) -> int:
    """Supprime un lot (données + PDF) pour permettre un rejeu idempotent."""
    fa_rows = conn.execute(
        "SELECT id, numero, pdf_path FROM factures WHERE lot = ?", (lot,)
    ).fetchall()
    bc_rows = conn.execute(
        "SELECT id, numero, pdf_path FROM bons_commande WHERE lot = ?", (lot,)
    ).fetchall()
    fa_ids = [int(r["id"]) for r in fa_rows]
    bc_ids = [int(r["id"]) for r in bc_rows]

    for row in fa_rows:
        for candidate in (
            Path(row["pdf_path"]) if row["pdf_path"] else None,
            factures_dir / f"{row['numero']}.pdf",
        ):
            if candidate and candidate.exists():
                candidate.unlink()
                break
    for row in bc_rows:
        for candidate in (
            Path(row["pdf_path"]) if row["pdf_path"] else None,
            bc_dir / f"{row['numero']}.pdf",
        ):
            if candidate and candidate.exists():
                candidate.unlink()
                break

    if fa_ids:
        placeholders = ",".join("?" * len(fa_ids))
        conn.execute(
            f"DELETE FROM tva_facture WHERE facture_id IN ({placeholders})", fa_ids
        )
        conn.execute(
            f"DELETE FROM lignes_facture WHERE facture_id IN ({placeholders})", fa_ids
        )
        conn.execute(f"DELETE FROM factures WHERE id IN ({placeholders})", fa_ids)
    if bc_ids:
        placeholders = ",".join("?" * len(bc_ids))
        conn.execute(
            f"DELETE FROM lignes_bon_commande WHERE bon_commande_id IN ({placeholders})",
            bc_ids,
        )
        conn.execute(
            f"DELETE FROM bons_commande WHERE id IN ({placeholders})", bc_ids
        )
    conn.commit()
    return len(fa_ids)


def _next_seq_for_fournisseur(conn: sqlite3.Connection, fid: int, local_seq: dict[int, int]) -> int:
    if fid not in local_seq:
        row = conn.execute(
            """
            SELECT MAX(CAST(substr(numero, -4) AS INTEGER)) AS mx
            FROM factures
            WHERE fournisseur_id = ?
            """,
            (fid,),
        ).fetchone()
        local_seq[fid] = int(row["mx"] or 0)
    local_seq[fid] += 1
    return local_seq[fid]


def create_factures_lot2(
    conn: sqlite3.Connection,
    rng: random.Random,
    accounting_index: dict,
    n: int = NB_FACTURES_LOT2,
) -> None:
    """Ajoute n factures/BC récents (mars–avril 2025), sans anomalie."""
    fournisseur_ids = [
        int(r["id"])
        for r in conn.execute("SELECT id FROM fournisseurs ORDER BY id").fetchall()
    ]
    manager_ids = [
        int(r["id"])
        for r in conn.execute("SELECT id FROM managers ORDER BY id").fetchall()
    ]
    client_row = conn.execute("SELECT id FROM clients ORDER BY id LIMIT 1").fetchone()
    if not fournisseur_ids or not manager_ids or client_row is None:
        raise RuntimeError("Base incomplète : fournisseurs/managers/client requis.")
    client_id = int(client_row["id"])

    counts = [n // len(fournisseur_ids)] * len(fournisseur_ids)
    reste = n - sum(counts)
    for i in range(reste):
        counts[i] += 1

    span_days = (LOT2_END - LOT2_START).days
    local_seq: dict[int, int] = {}
    facture_idx = 0

    for f_idx, fid in enumerate(fournisseur_ids):
        for _ in range(counts[f_idx]):
            facture_idx += 1
            nature = rng.choice(["biens", "services", "mixte"])
            target_ttc = rng.uniform(TTC_MIN, TTC_MAX)
            lines = _pick_lines(rng, nature, target_ttc)
            total_ht, total_tva, total_ttc, tva_rows = _totals(lines)
            if not (TTC_MIN <= total_ttc <= TTC_MAX):
                lines = _pick_lines(rng, nature, rng.uniform(80, 400))
                total_ht, total_tva, total_ttc, tva_rows = _totals(lines)

            if n == 1:
                day_offset = 0
            else:
                day_offset = int(round((facture_idx - 1) * span_days / (n - 1)))
            date_emission = LOT2_START + timedelta(days=day_offset)
            # Léger jitter déterministe, borné dans la fenêtre
            jitter = rng.randint(-1, 1)
            date_emission = min(
                LOT2_END, max(LOT2_START, date_emission + timedelta(days=jitter))
            )

            delay = rng.randint(BC_DELAY_MIN_DAYS, BC_DELAY_MAX_DAYS)
            date_bc = date_emission - timedelta(days=delay)
            liv_back = rng.randint(0, min(5, delay))
            date_livraison = date_emission - timedelta(days=liv_back)
            if date_livraison < date_bc:
                date_livraison = date_bc

            conditions = CONDITIONS_PAIEMENT[f_idx % len(CONDITIONS_PAIEMENT)]
            if "60 jours" in conditions:
                echeance = date_emission + timedelta(days=60)
            elif "45 jours" in conditions:
                echeance = date_emission + timedelta(days=45)
            elif "réception" in conditions:
                echeance = date_emission + timedelta(days=7)
            else:
                echeance = date_emission + timedelta(days=30)

            seq = _next_seq_for_fournisseur(conn, fid, local_seq)
            annee = date_emission.year
            numero_bc = f"BC-{fid:03d}-{annee}-{seq:04d}"
            numero_fa = f"FA-{fid:03d}-{annee}-{seq:04d}"
            manager_id = manager_ids[(facture_idx - 1) % len(manager_ids)]

            cur = conn.execute(
                """
                INSERT INTO bons_commande (
                    numero, fournisseur_id, client_id, manager_id,
                    date_bc, nature_operation, total_ht, total_tva, total_ttc,
                    pdf_path, lot
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    numero_bc,
                    fid,
                    client_id,
                    manager_id,
                    date_bc.isoformat(),
                    nature,
                    total_ht,
                    total_tva,
                    total_ttc,
                    None,
                    2,
                ),
            )
            bc_id = int(cur.lastrowid)

            for ordre, line in enumerate(lines, start=1):
                cat_id, compte_id, _code = resolve_category(
                    line["designation"], accounting_index
                )
                line["categorie_depense_id"] = cat_id
                line["compte_comptable_id"] = compte_id
                conn.execute(
                    """
                    INSERT INTO lignes_bon_commande (
                        bon_commande_id, designation, quantite, unite,
                        prix_unitaire_ht, taux_tva, montant_ht, ordre,
                        categorie_depense_id, compte_comptable_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        bc_id,
                        line["designation"],
                        line["quantite"],
                        line["unite"],
                        line["prix_unitaire_ht"],
                        line["taux_tva"],
                        line["montant_ht"],
                        ordre,
                        cat_id,
                        compte_id,
                    ),
                )

            cur = conn.execute(
                """
                INSERT INTO factures (
                    numero, bon_commande_id, fournisseur_id, client_id,
                    date_emission, date_livraison, nature_operation,
                    total_ht, total_tva, total_ttc, date_echeance,
                    conditions_paiement, penalites_retard, indemnite_recouvrement,
                    mention_escompte, pdf_path, lot
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    numero_fa,
                    bc_id,
                    fid,
                    client_id,
                    date_emission.isoformat(),
                    date_livraison.isoformat(),
                    nature,
                    total_ht,
                    total_tva,
                    total_ttc,
                    echeance.isoformat(),
                    conditions,
                    PENALITES,
                    40.0,
                    ESCOMPTE,
                    None,
                    2,
                ),
            )
            fa_id = int(cur.lastrowid)

            for ordre, line in enumerate(lines, start=1):
                conn.execute(
                    """
                    INSERT INTO lignes_facture (
                        facture_id, designation, quantite, unite,
                        prix_unitaire_ht, taux_tva, montant_ht, ordre,
                        categorie_depense_id, compte_comptable_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        fa_id,
                        line["designation"],
                        line["quantite"],
                        line["unite"],
                        line["prix_unitaire_ht"],
                        line["taux_tva"],
                        line["montant_ht"],
                        ordre,
                        line["categorie_depense_id"],
                        line["compte_comptable_id"],
                    ),
                )

            for taux, base, mt in tva_rows:
                conn.execute(
                    """
                    INSERT INTO tva_facture (facture_id, taux, base_ht, montant_tva)
                    VALUES (?, ?, ?, ?)
                    """,
                    (fa_id, taux, base, mt),
                )


def append_lot2(
    conn: sqlite3.Connection,
    factures_dir: Path,
    bc_dir: Path,
    seed: int = SEED_LOT2,
) -> dict:
    """
    Ajoute le lot 2 sans toucher au lot 1.
    Idempotent : recrée le lot 2 s'il existait déjà.
    """
    ensure_lot_column(conn)
    checksum_before = lot_checksum(conn, lot=1)
    deleted = delete_lot(conn, lot=2, factures_dir=factures_dir, bc_dir=bc_dir)

    rng = random.Random(seed)
    accounting_index = load_accounting_index(conn)
    create_factures_lot2(conn, rng, accounting_index, n=NB_FACTURES_LOT2)
    conn.commit()

    checksum_after = lot_checksum(conn, lot=1)
    if checksum_before != checksum_after:
        raise RuntimeError(
            "Checksum lot 1 modifié après append_lot2 "
            f"({checksum_before} → {checksum_after})"
        )

    n_lot2 = conn.execute(
        "SELECT COUNT(*) AS c FROM factures WHERE lot = 2"
    ).fetchone()["c"]
    date_range = conn.execute(
        """
        SELECT MIN(date_emission) AS mn, MAX(date_emission) AS mx
        FROM factures WHERE lot = 2
        """
    ).fetchone()

    return {
        "checksum_lot1": checksum_before,
        "deleted_previous_lot2": deleted,
        "n_lot2": int(n_lot2),
        "date_min": date_range["mn"],
        "date_max": date_range["mx"],
    }
