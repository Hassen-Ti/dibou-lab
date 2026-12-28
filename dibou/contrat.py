"""Contrat de données Pydantic de Dibou (matrice v0.4)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MATRICE_VERSION = "0.4"
DIBOU_TODAY = "2025-04-30"  # date du jour fictive de l'entreprise, jamais l'horloge

VERDICTS_V03: tuple[str, ...] = (
    "OK",
    "NON_RECEVABLE",
    "CALCUL_FAUX",
    "FOURNISSEUR_INCONNU",
    "FOURNISSEUR_APPROCHANT",
    "IBAN_DIFFERENT",
    "SANS_BC",
    "BC_DEJA_FACTURE",
    "BC_SANS_NUMERO",
    "ECART_MONTANT",
    "TVA_DIFFERENTE",
    "TVA_ILLEGALE",
    "DOUBLON",
    "DOUBLON_SUSPECT",
    "DATE_INCOHERENTE",
    "HORS_PERIMETRE",
    "EXTRACTION_DOUTEUSE",
)

VERDICTS_V04: tuple[str, ...] = (
    "AVOIR_SANS_FACTURE",
    "AVOIR_SUPERIEUR",
    "RELANCE",
    "NON_FACTURE",
    "FRAUDE_SUSPECTEE",
    "INJECTION_SUSPECTEE",
)

VERDICTS_AUTORISES: tuple[str, ...] = VERDICTS_V03 + VERDICTS_V04

VerdictCode = Literal[
    "OK",
    "NON_RECEVABLE",
    "CALCUL_FAUX",
    "FOURNISSEUR_INCONNU",
    "FOURNISSEUR_APPROCHANT",
    "IBAN_DIFFERENT",
    "SANS_BC",
    "BC_DEJA_FACTURE",
    "BC_SANS_NUMERO",
    "ECART_MONTANT",
    "TVA_DIFFERENTE",
    "TVA_ILLEGALE",
    "DOUBLON",
    "DOUBLON_SUSPECT",
    "DATE_INCOHERENTE",
    "HORS_PERIMETRE",
    "EXTRACTION_DOUTEUSE",
    "AVOIR_SANS_FACTURE",
    "AVOIR_SUPERIEUR",
    "RELANCE",
    "NON_FACTURE",
    "FRAUDE_SUSPECTEE",
    "INJECTION_SUSPECTEE",
]

TypeMail = Literal[
    "FACTURE",
    "AVOIR",
    "RELANCE",
    "NON_FACTURE",
    "DEMANDE_CHANGEMENT_IBAN",
]

TYPES_MAIL_AUTORISES: tuple[str, ...] = (
    "FACTURE",
    "AVOIR",
    "RELANCE",
    "NON_FACTURE",
    "DEMANDE_CHANGEMENT_IBAN",
)

TypeMailSortant = Literal[
    "REJET_MOTIVE",
    "DEMANDE_AVOIR",
    "REPONSE_STATUT",
    "DEMANDE_COPIE",
    "ALERTE_INTERNE",
]

TYPES_MAIL_SORTANT_AUTORISES: tuple[str, ...] = (
    "REJET_MOTIVE",
    "DEMANDE_AVOIR",
    "REPONSE_STATUT",
    "DEMANDE_COPIE",
    "ALERTE_INTERNE",
)

Couleur = Literal["vert", "orange", "rouge", "sans_objet"]
StatutCritere = Literal["vert", "orange", "rouge", "non_evalue"]

CRITERES_AUTORISES: frozenset[str] = frozenset(
    {f"C{i}" for i in range(1, 13)} | {"A1", "A2", "A3", "A4"}
)

_ALIAS_CRITERES: dict[str, str] = {
    "FACTURE": "C1",
    "RECEVABILITE": "C1",
    "RECEVABILITÉ": "C1",
    "CALCUL": "C2",
    "CALCULS": "C2",
    "FOURNISSEUR": "C3",
    "IBAN": "C4",
    "RIB": "C4",
    "BC": "C5",
    "COMMANDE": "C5",
    "MONTANT": "C6",
    "ECART": "C6",
    "ÉCART": "C6",
    "TVA": "C7",
    "DOUBLON": "C8",
    "DATE": "C9",
    "DATES": "C9",
    "PERIMETRE": "C10",
    "PÉRIMÈTRE": "C10",
    "EXTRACTION": "C11",
    "CONFIANCE": "C11",
    "INTEGRITE": "C12",
    "INTÉGRITÉ": "C12",
    "SECURITE": "C12",
    "SÉCURITÉ": "C12",
    "AVOIR": "A1",
}


class PieceJointe(BaseModel):
    """Métadonnées d'une pièce jointe. Les octets PDF restent dans la gateway."""

    model_config = ConfigDict(extra="forbid")

    index: int = Field(ge=0)
    nom: str
    content_type: str = "application/pdf"
    taille: int = Field(default=0, ge=0)


def cle_message_id(message_id: str) -> str:
    """Forme de comparaison d'un Message-ID : le LLM le recopie parfois sans chevrons ou en majuscules."""
    return message_id.strip().strip("<>").strip().lower()


class MailEntrant(BaseModel):
    """Mail relevé dans Mailpit, sans aucun octet binaire de pièce jointe."""

    model_config = ConfigDict(extra="forbid")

    message_id: str
    mail_from: str
    objet: str = ""
    corps: str = ""
    date_reception: str
    in_reply_to: str | None = None
    pieces: list[PieceJointe] = Field(default_factory=list)


class CritereResultat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    statut: StatutCritere
    preuve: str = ""

    @field_validator("statut", mode="before")
    @classmethod
    def _normalize_statut(cls, value: Any) -> Any:
        if isinstance(value, str):
            norm = value.strip().lower().replace(" ", "_").replace("é", "e")
            if norm == "non_evalue":
                return "non_evalue"
            return norm
        return value


class ChampsExtraits(BaseModel):
    model_config = ConfigDict(extra="forbid")

    numero: str | None = None
    date_emission: str | None = None
    date_echeance: str | None = None
    siren: str | None = None
    tva_intracom: str | None = None
    iban: str | None = None
    montant_ht: float | None = None
    montant_tva: float | None = None
    montant_ttc: float | None = None
    numero_bc: str | None = None
    facture_citee: str | None = None
    escompte: str | None = None
    acquittee: bool = False


class MailSortantResume(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: TypeMailSortant
    destinataire: str
    objet: str
    ref_message_id: str


class Verdict(BaseModel):
    """Verdict structuré pour une pièce (ou un mail sans pièce)."""

    model_config = ConfigDict(extra="forbid")

    message_id: str
    piece_index: int | None = None
    type_mail: TypeMail
    couleur: Couleur
    verdict_principal: VerdictCode
    verdicts: list[VerdictCode] = Field(min_length=1)
    criteres: dict[str, CritereResultat] = Field(
        default_factory=dict,
        description=(
            "Une entrée par critère de la matrice. Clés autorisées, et aucune autre : "
            + ", ".join(sorted(CRITERES_AUTORISES, key=lambda c: (c[0], int(c[1:]))))
        ),
    )
    champs_extraits: ChampsExtraits = Field(default_factory=ChampsExtraits)
    facture_odoo_id: int | None = None
    comptabilisee: bool = False
    mail_sortant: MailSortantResume | None = None
    confiance: float = Field(default=1.0, ge=0.0, le=1.0)
    explication: str = ""
    matrice_version: str = MATRICE_VERSION

    @field_validator("couleur", mode="before")
    @classmethod
    def _normalize_couleur(cls, value: Any) -> Any:
        if isinstance(value, str):
            norm = value.strip().lower().replace(" ", "_")
            if norm in {"sans_objet", "sansobjet"}:
                return "sans_objet"
            return norm
        return value

    @field_validator("criteres", mode="before")
    @classmethod
    def _normalize_criteres_keys(cls, value: Any) -> Any:
        if isinstance(value, dict):
            normalized: dict[str, Any] = {}
            for k, v in value.items():
                k_clean = str(k).strip().upper().split("_", 1)[0].split(" ", 1)[0]
                k_canon = _ALIAS_CRITERES.get(k_clean, k_clean)
                if k_canon not in normalized or k_clean in CRITERES_AUTORISES:
                    normalized[k_canon] = v
            return normalized
        return value

    @field_validator("criteres")
    @classmethod
    def _validate_criteres_keys(
        cls, value: dict[str, CritereResultat]
    ) -> dict[str, CritereResultat]:
        unknown = [k for k in value if k not in CRITERES_AUTORISES]
        if unknown:
            raise ValueError(f"Critères inconnus : {unknown}")
        return value

    @model_validator(mode="after")
    def _validate_verdicts_consistency(self) -> Verdict:
        dedup: list[VerdictCode] = []
        for code in self.verdicts:
            if code not in dedup:
                dedup.append(code)
        if self.verdict_principal not in dedup:
            dedup.insert(0, self.verdict_principal)
        self.verdicts = dedup
        return self


class Evenement(BaseModel):
    """Événement unitaire journalisé en JSONL par la gateway et le graphe."""

    model_config = ConfigDict(extra="forbid")

    horodatage: str = Field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )
    run_id: str
    message_id: str | None = None
    noeud: str
    type: str
    contenu: dict[str, Any] = Field(default_factory=dict)
    duree_ms: float = Field(default=0.0, ge=0.0)
    tokens_entree: int = Field(default=0, ge=0)
    tokens_sortie: int = Field(default=0, ge=0)
    tokens_cache: int = Field(default=0, ge=0)
    cout_usd: float = Field(default=0.0, ge=0.0)
