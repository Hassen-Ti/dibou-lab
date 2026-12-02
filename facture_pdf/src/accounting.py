"""Plan comptable et catégories de dépense."""

from __future__ import annotations

import json
import sqlite3
import unicodedata
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
ACCOUNTING_MAPPING_PATH = ROOT_DIR / "data" / "mapping_comptes_categories.json"


def _strip_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in normalized if not unicodedata.combining(ch))


def _norm(text: str) -> str:
    return _strip_accents(text).lower()


def load_accounting_mapping(
    path: Path = ACCOUNTING_MAPPING_PATH,
) -> dict:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        text = path.read_text(encoding="cp1252")
    return json.loads(text)


def seed_accounting(conn: sqlite3.Connection, path: Path = ACCOUNTING_MAPPING_PATH) -> dict:
    """Peuple comptes + catégories et retourne index utiles pour le tagging des lignes."""
    raw = load_accounting_mapping(path)

    numero_to_id: dict[str, int] = {}
    for compte in raw["comptes_comptables"]:
        cur = conn.execute(
            """
            INSERT INTO comptes_comptables (numero, libelle, classe, type)
            VALUES (?, ?, ?, ?)
            """,
            (
                compte["numero"],
                compte["libelle"],
                compte["classe"],
                compte["type"],
            ),
        )
        numero_to_id[compte["numero"]] = int(cur.lastrowid)

    code_to_ids: dict[str, tuple[int, int]] = {}
    keyword_rules: list[tuple[str, str]] = []

    for cat in raw["categories_depense"]:
        compte_id = numero_to_id[cat["compte_numero"]]
        cur = conn.execute(
            """
            INSERT INTO categories_depense (
                code, libelle, description, compte_comptable_id
            ) VALUES (?, ?, ?, ?)
            """,
            (cat["code"], cat["libelle"], cat["description"], compte_id),
        )
        cat_id = int(cur.lastrowid)
        code_to_ids[cat["code"]] = (cat_id, compte_id)
        for kw in cat.get("mots_cles", []):
            keyword_rules.append((_norm(kw), cat["code"]))

    # Règles les plus spécifiques d'abord
    keyword_rules.sort(key=lambda x: len(x[0]), reverse=True)

    conn.commit()
    return {
        "code_to_ids": code_to_ids,
        "keyword_rules": keyword_rules,
        "default_code": "FOURNITURES_BUREAU",
    }


def resolve_category(designation: str, index: dict) -> tuple[int, int, str]:
    """Retourne (categorie_id, compte_id, code) pour une désignation."""
    hay = _norm(designation)
    matched = index["default_code"]
    for keyword, code in index["keyword_rules"]:
        if keyword and keyword in hay:
            matched = code
            break
    cat_id, compte_id = index["code_to_ids"][matched]
    return cat_id, compte_id, matched


def load_accounting_index(
    conn: sqlite3.Connection, path: Path = ACCOUNTING_MAPPING_PATH
) -> dict:
    """Reconstruit l'index à partir du JSON + IDs déjà en base (sans réinsérer)."""
    raw = load_accounting_mapping(path)
    code_to_ids: dict[str, tuple[int, int]] = {}
    for cat in raw["categories_depense"]:
        row = conn.execute(
            """
            SELECT id, compte_comptable_id
            FROM categories_depense
            WHERE code = ?
            """,
            (cat["code"],),
        ).fetchone()
        if row is None:
            raise ValueError(f"Catégorie absente en base : {cat['code']}")
        code_to_ids[cat["code"]] = (int(row["id"]), int(row["compte_comptable_id"]))

    keyword_rules: list[tuple[str, str]] = []
    for cat in raw["categories_depense"]:
        for kw in cat.get("mots_cles", []):
            keyword_rules.append((_norm(kw), cat["code"]))
    keyword_rules.sort(key=lambda x: len(x[0]), reverse=True)

    return {
        "code_to_ids": code_to_ids,
        "keyword_rules": keyword_rules,
        "default_code": "FOURNITURES_BUREAU",
    }
