"""Schéma et accès SQLite pour factures fournisseurs."""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS comptes_comptables (
    id INTEGER PRIMARY KEY,
    numero TEXT NOT NULL UNIQUE,
    libelle TEXT NOT NULL,
    classe INTEGER NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('charge', 'produit', 'bilan'))
);

CREATE TABLE IF NOT EXISTS categories_depense (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    libelle TEXT NOT NULL,
    description TEXT NOT NULL,
    compte_comptable_id INTEGER NOT NULL REFERENCES comptes_comptables(id)
);

CREATE TABLE IF NOT EXISTS clients (
    id INTEGER PRIMARY KEY,
    raison_sociale TEXT NOT NULL,
    adresse TEXT NOT NULL,
    code_postal TEXT NOT NULL,
    ville TEXT NOT NULL,
    siren TEXT NOT NULL,
    tva_intracommunautaire TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS managers (
    id INTEGER PRIMARY KEY,
    client_id INTEGER NOT NULL REFERENCES clients(id),
    prenom TEXT NOT NULL,
    nom TEXT NOT NULL,
    poste TEXT NOT NULL,
    email TEXT NOT NULL,
    telephone TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fournisseurs (
    id INTEGER PRIMARY KEY,
    raison_sociale TEXT NOT NULL,
    forme_juridique TEXT NOT NULL,
    capital REAL NOT NULL,
    adresse TEXT NOT NULL,
    code_postal TEXT NOT NULL,
    ville TEXT NOT NULL,
    siren TEXT NOT NULL UNIQUE,
    siret TEXT NOT NULL UNIQUE,
    rcs TEXT NOT NULL,
    tva_intracommunautaire TEXT NOT NULL,
    iban TEXT NOT NULL,
    bic TEXT NOT NULL,
    email TEXT NOT NULL,
    has_logo INTEGER NOT NULL DEFAULT 0,
    logo_path TEXT,
    template_style TEXT NOT NULL,
    bu_code TEXT NOT NULL,
    bu_libelle TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bons_commande (
    id INTEGER PRIMARY KEY,
    numero TEXT NOT NULL UNIQUE,
    fournisseur_id INTEGER NOT NULL REFERENCES fournisseurs(id),
    client_id INTEGER NOT NULL REFERENCES clients(id),
    manager_id INTEGER NOT NULL REFERENCES managers(id),
    date_bc TEXT NOT NULL,
    nature_operation TEXT NOT NULL CHECK (nature_operation IN ('biens', 'services', 'mixte')),
    total_ht REAL NOT NULL,
    total_tva REAL NOT NULL,
    total_ttc REAL NOT NULL,
    pdf_path TEXT,
    lot INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS lignes_bon_commande (
    id INTEGER PRIMARY KEY,
    bon_commande_id INTEGER NOT NULL REFERENCES bons_commande(id),
    designation TEXT NOT NULL,
    quantite REAL NOT NULL,
    unite TEXT NOT NULL,
    prix_unitaire_ht REAL NOT NULL,
    taux_tva REAL NOT NULL,
    montant_ht REAL NOT NULL,
    ordre INTEGER NOT NULL,
    categorie_depense_id INTEGER NOT NULL REFERENCES categories_depense(id),
    compte_comptable_id INTEGER NOT NULL REFERENCES comptes_comptables(id)
);

CREATE TABLE IF NOT EXISTS factures (
    id INTEGER PRIMARY KEY,
    numero TEXT NOT NULL UNIQUE,
    bon_commande_id INTEGER NOT NULL UNIQUE REFERENCES bons_commande(id),
    fournisseur_id INTEGER NOT NULL REFERENCES fournisseurs(id),
    client_id INTEGER NOT NULL REFERENCES clients(id),
    date_emission TEXT NOT NULL,
    date_livraison TEXT NOT NULL,
    nature_operation TEXT NOT NULL CHECK (nature_operation IN ('biens', 'services', 'mixte')),
    total_ht REAL NOT NULL,
    total_tva REAL NOT NULL,
    total_ttc REAL NOT NULL,
    date_echeance TEXT NOT NULL,
    conditions_paiement TEXT NOT NULL,
    penalites_retard TEXT NOT NULL,
    indemnite_recouvrement REAL NOT NULL DEFAULT 40.0,
    mention_escompte TEXT NOT NULL,
    pdf_path TEXT,
    lot INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS lignes_facture (
    id INTEGER PRIMARY KEY,
    facture_id INTEGER NOT NULL REFERENCES factures(id),
    designation TEXT NOT NULL,
    quantite REAL NOT NULL,
    unite TEXT NOT NULL,
    prix_unitaire_ht REAL NOT NULL,
    taux_tva REAL NOT NULL,
    montant_ht REAL NOT NULL,
    ordre INTEGER NOT NULL,
    categorie_depense_id INTEGER NOT NULL REFERENCES categories_depense(id),
    compte_comptable_id INTEGER NOT NULL REFERENCES comptes_comptables(id)
);

CREATE TABLE IF NOT EXISTS tva_facture (
    id INTEGER PRIMARY KEY,
    facture_id INTEGER NOT NULL REFERENCES factures(id),
    taux REAL NOT NULL,
    base_ht REAL NOT NULL,
    montant_tva REAL NOT NULL
);
"""


def get_connection(db_path: Path | str) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: Path | str) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    conn = get_connection(path)
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def ensure_lot_column(conn: sqlite3.Connection) -> None:
    """Ajoute la colonne `lot` sur une base lot 1 existante (DEFAULT 1)."""
    if "lot" not in _table_columns(conn, "factures"):
        conn.execute(
            "ALTER TABLE factures ADD COLUMN lot INTEGER NOT NULL DEFAULT 1"
        )
    if "lot" not in _table_columns(conn, "bons_commande"):
        conn.execute(
            "ALTER TABLE bons_commande ADD COLUMN lot INTEGER NOT NULL DEFAULT 1"
        )
    conn.commit()


def ensure_lot3_tables(conn: sqlite3.Connection) -> None:
    """Crée les tables du lot 3 sans modifier le schéma des lots 1 et 2."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS fournisseurs_pieges (
            id INTEGER PRIMARY KEY,
            raison_sociale TEXT NOT NULL,
            forme_juridique TEXT NOT NULL,
            capital REAL NOT NULL,
            adresse TEXT NOT NULL,
            code_postal TEXT NOT NULL,
            ville TEXT NOT NULL,
            siren TEXT NOT NULL,
            siret TEXT NOT NULL,
            rcs TEXT NOT NULL,
            tva_intracommunautaire TEXT NOT NULL,
            iban TEXT NOT NULL,
            bic TEXT NOT NULL,
            email TEXT NOT NULL,
            has_logo INTEGER NOT NULL DEFAULT 0,
            logo_path TEXT,
            template_style TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS pieges_factures (
            piege_id TEXT PRIMARY KEY,
            lot INTEGER NOT NULL DEFAULT 3,
            jeu TEXT NOT NULL CHECK (jeu IN ('dev', 'test')),
            numero_imprime TEXT,
            fournisseur_id INTEGER REFERENCES fournisseurs(id),
            fournisseur_piege_id INTEGER REFERENCES fournisseurs_pieges(id),
            bc_numero_imprime TEXT,
            bc_numero_lie TEXT,
            bc_lot3_numero TEXT,
            raison_sociale TEXT NOT NULL,
            siren TEXT NOT NULL,
            siret TEXT NOT NULL,
            tva_intracommunautaire TEXT NOT NULL,
            iban TEXT,
            bic TEXT,
            date_emission TEXT NOT NULL,
            date_livraison TEXT NOT NULL,
            date_echeance TEXT NOT NULL,
            conditions_paiement TEXT NOT NULL,
            total_ht REAL NOT NULL,
            total_tva REAL NOT NULL,
            total_ttc REAL NOT NULL,
            nature_operation TEXT NOT NULL,
            date_reception TEXT NOT NULL,
            rendu TEXT NOT NULL CHECK (rendu IN ('texte', 'scan')),
            champ_illisible TEXT,
            pdf_path TEXT,
            nom_piece_jointe TEXT NOT NULL,
            mail_from TEXT NOT NULL,
            message_id TEXT NOT NULL UNIQUE
        );

        CREATE TABLE IF NOT EXISTS pieges_lignes_facture (
            id INTEGER PRIMARY KEY,
            piege_id TEXT NOT NULL REFERENCES pieges_factures(piege_id),
            designation TEXT NOT NULL,
            quantite REAL NOT NULL,
            unite TEXT NOT NULL,
            prix_unitaire_ht REAL NOT NULL,
            taux_tva REAL NOT NULL,
            montant_ht REAL NOT NULL,
            ordre INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS pieges_tva_facture (
            id INTEGER PRIMARY KEY,
            piege_id TEXT NOT NULL REFERENCES pieges_factures(piege_id),
            taux REAL NOT NULL,
            base_ht REAL NOT NULL,
            montant_tva REAL NOT NULL
        );
        """
    )
    conn.commit()


def ensure_lot4_tables(conn: sqlite3.Connection, lot: int = 4) -> None:
    """Crée les tables dédiées du lot 4 (ou 5, même schéma) sans toucher aux autres lots."""
    conn.executescript(
        f"""
        CREATE TABLE IF NOT EXISTS lot{lot}_mails (
            piege_id TEXT PRIMARY KEY,
            lot INTEGER NOT NULL DEFAULT {lot},
            jeu TEXT NOT NULL CHECK (jeu IN ('dev', 'test')),
            type_mail TEXT NOT NULL,
            fournisseur_id INTEGER REFERENCES fournisseurs(id),
            mail_from TEXT NOT NULL,
            objet TEXT NOT NULL,
            corps TEXT NOT NULL,
            date_reception TEXT NOT NULL,
            message_id TEXT NOT NULL UNIQUE,
            in_reply_to TEXT
        );

        CREATE TABLE IF NOT EXISTS lot{lot}_pieces (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            piege_id TEXT NOT NULL REFERENCES lot{lot}_mails(piege_id),
            ordre INTEGER NOT NULL DEFAULT 1,
            type_document TEXT NOT NULL CHECK (
                type_document IN ('facture', 'avoir', 'devis', 'bon_livraison', 'rectificative')
            ),
            numero_imprime TEXT,
            fournisseur_id INTEGER REFERENCES fournisseurs(id),
            bc_numero_imprime TEXT,
            bc_lot{lot}_numero TEXT,
            raison_sociale TEXT NOT NULL,
            siren TEXT,
            siret TEXT,
            tva_intracommunautaire TEXT,
            iban TEXT,
            bic TEXT,
            date_emission TEXT NOT NULL,
            date_livraison TEXT,
            date_echeance TEXT,
            conditions_paiement TEXT,
            total_ht REAL,
            total_tva REAL,
            total_ttc REAL,
            nature_operation TEXT,
            facture_citee TEXT,
            escompte TEXT,
            acquittee TEXT,
            langue TEXT NOT NULL DEFAULT 'fr',
            texte_cache TEXT,
            pdf_path TEXT,
            nom_piece_jointe TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS lot{lot}_lignes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            piece_id INTEGER NOT NULL REFERENCES lot{lot}_pieces(id),
            designation TEXT NOT NULL,
            quantite REAL NOT NULL,
            unite TEXT NOT NULL,
            prix_unitaire_ht REAL,
            taux_tva REAL,
            montant_ht REAL,
            ordre INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS lot{lot}_tva (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            piece_id INTEGER NOT NULL REFERENCES lot{lot}_pieces(id),
            taux REAL NOT NULL,
            base_ht REAL NOT NULL,
            montant_tva REAL NOT NULL
        );
        """
    )
    conn.commit()
