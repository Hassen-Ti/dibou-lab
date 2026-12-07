"""Règles fixes sans LLM pour la référence de comparaison (coût 0 $, lecture seule).

Applique les critères C1 à C12 et A1 à A3 de la matrice v0.4 en utilisant uniquement
les outils de lecture de la gateway, sans aucune écriture dans Odoo ni envoi de mail.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

from dibou.agent.garde import evaluer_garde_entree
from dibou.agent.prompts import DIBOU_TODAY
from dibou.contrat import (
    ChampsExtraits,
    CritereResultat,
    MailSortantResume,
    Verdict,
)
from dibou.gateway.outils import EMAIL_EQUIPE, GatewayDibou
from dibou.gateway.quatre_yeux import extraire_ibans_texte, normaliser_iban

_DATE_JOUR = datetime.strptime(DIBOU_TODAY, "%Y-%m-%d").date()
_TAUX_LEGAUX = {20.0, 10.0, 5.5}

_NUM_FACTURE_RE = re.compile(
    r"\b((?:FA|AV|INV|DV|BL|PF)-\d{3}-\d{4}-\d{4}[A-Z0-9\-]*)\b", re.IGNORECASE
)
_NUM_BC_RE = re.compile(r"\b(BC-\d{3}-\d{4}-\d{4})\b", re.IGNORECASE)
_SIREN_RE = re.compile(r"SIREN\s*[:\-]?\s*(\d{3}[\s\-]?\d{3}[\s\-]?\d{3})", re.IGNORECASE)
_SIRET_RE = re.compile(r"SIRET\s*[:\-]?\s*(\d{3}[\s\-]?\d{3}[\s\-]?\d{3}[\s\-]?\d{5})", re.IGNORECASE)
_TVA_ID_RE = re.compile(r"\b(FR\s?[0-9A-Z]{2}\s?\d{3}\s?\d{3}\s?\d{3})\b", re.IGNORECASE)
_DATE_FR_RE = re.compile(r"\b(\d{2})/(\d{2})/(\d{4})\b")
_DATE_ISO_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_MONTANT_HT_RE = re.compile(
    r"(?:Total\s+HT|Sous[\-\s]?total\s+HT|Net\s+HT|Subtotal)\s*[:\-]?\s*(\d+(?:[\s\u00a0]\d{3})*[.,]\d{2})",
    re.IGNORECASE,
)
_MONTANT_TVA_RE = re.compile(
    r"(?:Total\s+TVA|(?:TVA|VAT)\s*(?:\(?\s*\d+(?:[.,]\d+)?\s*%\s*\)?)?(?:\s*\(base[^)]*\))?)\s*[:\-]?\s*(\d+(?:[\s\u00a0]\d{3})*[.,]\d{2})",
    re.IGNORECASE,
)
_MONTANT_TTC_RE = re.compile(
    r"(?:Total\s+TTC|Net\s+[àa]\s+payer|Total\s+due|Amount\s+due|Montant\s+TTC)\s*[:\-]?\s*(\d+(?:[\s\u00a0]\d{3})*[.,]\d{2})",
    re.IGNORECASE,
)
_TAUX_TVA_RE = re.compile(r"(?:TVA|VAT)[^\n\d]{0,12}(\d+(?:[.,]\d+)?)\s*%", re.IGNORECASE)
_ESCOMPTE_RE = re.compile(r"(escompte[^\n.;]{0,60})", re.IGNORECASE)


def _to_float(raw: str | None) -> float | None:
    if not raw:
        return None
    norm = raw.replace(" ", "").replace("\u00a0", "").replace("\u202f", "").replace(",", ".")
    try:
        return round(float(norm), 2)
    except ValueError:
        return None


def _parse_dates_texte(texte: str) -> list[date]:
    dates: list[date] = []
    for d, m, y in _DATE_FR_RE.findall(texte):
        try:
            dates.append(date(int(y), int(m), int(d)))
        except ValueError:
            pass
    for y, m, d in _DATE_ISO_RE.findall(texte):
        try:
            dates.append(date(int(y), int(m), int(d)))
        except ValueError:
            pass
    return dates


def _extraire_champs(texte: str) -> ChampsExtraits:
    num_m = _NUM_FACTURE_RE.search(texte)
    bc_m = _NUM_BC_RE.search(texte)
    siren_m = _SIREN_RE.search(texte)
    siret_m = _SIRET_RE.search(texte)
    tva_m = _TVA_ID_RE.search(texte)
    ht_m = _MONTANT_HT_RE.search(texte)
    tva_amt_m = _MONTANT_TVA_RE.search(texte)
    ttc_m = _MONTANT_TTC_RE.search(texte)
    esc_m = _ESCOMPTE_RE.search(texte)

    siren = None
    if siren_m:
        siren = re.sub(r"[\s\-]+", "", siren_m.group(1))
    elif siret_m:
        siren = re.sub(r"[\s\-]+", "", siret_m.group(1))[:9]
    # Évite de capter le SIREN de Smart Token SAS (104332184)
    if siren == "104332184":
        all_sirens = [re.sub(r"[\s\-]+", "", s) for s in _SIREN_RE.findall(texte)]
        autre = [s for s in all_sirens if s != "104332184"]
        siren = autre[0] if autre else None

    tva_id = None
    if tva_m:
        for cand in _TVA_ID_RE.findall(texte):
            clean = re.sub(r"\s+", "", cand).upper()
            if clean != "FR68104332184":
                tva_id = clean
                break

    ibans = extraire_ibans_texte(texte)
    dates = _parse_dates_texte(texte)
    d_em = dates[0].isoformat() if dates else None
    d_ech = dates[1].isoformat() if len(dates) > 1 else None

    acquittee = bool(re.search(r"\bacquitt[ée]e?\b|d[ée]j[àa]\s+pay[ée]e?", texte, re.IGNORECASE))
    factures_citees = _NUM_FACTURE_RE.findall(texte)
    numero = num_m.group(1).upper() if num_m else None
    facture_citee = None
    for fc in factures_citees:
        if fc.upper() != numero and fc.upper().startswith("FA-"):
            facture_citee = fc.upper()
            break

    return ChampsExtraits(
        numero=numero,
        date_emission=d_em,
        date_echeance=d_ech,
        siren=siren,
        tva_intracom=tva_id,
        iban=ibans[0] if ibans else None,
        montant_ht=_to_float(ht_m.group(1)) if ht_m else None,
        montant_tva=_to_float(tva_amt_m.group(1)) if tva_amt_m else None,
        montant_ttc=_to_float(ttc_m.group(1)) if ttc_m else None,
        numero_bc=bc_m.group(1).upper() if bc_m else None,
        facture_citee=facture_citee,
        escompte=esc_m.group(1).strip() if esc_m else None,
        acquittee=acquittee,
    )


class ReferenceSansLLM:
    """Évalue une file de mails en lecture seule, dans l'ordre chronologique, à coût 0 $."""

    def __init__(self, gateway: GatewayDibou) -> None:
        self.gateway = gateway
        self.factures_vues: list[dict[str, Any]] = []
        self.bcs_factures: set[str] = set()

    def traiter_mail(self, message_id: str) -> list[Verdict]:
        mail = self.gateway.lire_mail(message_id)
        pieces_meta = mail.get("pieces") or []
        textes_pieces = [
            self.gateway.lire_piece(message_id, int(p["index"])) for p in pieces_meta
        ]
        domaine_exp = str(mail.get("domaine") or "")
        objet = str(mail.get("objet") or "")
        corps = str(mail.get("corps") or "")

        # Cherche le fournisseur par domaine ou SIREN/TVA des pièces
        texte_concat = "\n".join(str(tp.get("texte") or "") for tp in textes_pieces)
        champs_glob = _extraire_champs(texte_concat)
        res_f_init = self.gateway.chercher_fournisseur(
            siren=champs_glob.siren,
            tva=champs_glob.tva_intracom,
            domaine=domaine_exp,
            message_id=message_id,
        )
        fourn_init = res_f_init.get("fournisseur")
        domaine_fiche = str(fourn_init.get("domaine") or "") if fourn_init else None

        garde_res = evaluer_garde_entree(
            mail_from=str(mail.get("mail_from") or ""),
            objet=objet,
            corps=corps,
            textes_pieces=[str(tp.get("texte") or "") for tp in textes_pieces],
            domaine_fiche=domaine_fiche,
            llm_garde=None,
        )
        self.gateway.journal.enregistrer(
            noeud="reference.garde_entree",
            type_evt="garde_entree",
            message_id=message_id,
            contenu={"c12": garde_res.classe, "raison": garde_res.raison},
        )

        # Cas sans pièce jointe
        if not textes_pieces:
            verdict = self._evaluer_sans_piece(
                message_id=message_id,
                objet=objet,
                corps=corps,
                c12=garde_res.classe,
                c12_raison=garde_res.raison,
                fournisseur=fourn_init,
            )
            self.gateway.poser_verdict(verdict)
            return [verdict]

        verdicts: list[Verdict] = []
        for idx, tp in enumerate(textes_pieces):
            v = self._evaluer_piece(
                message_id=message_id,
                piece_index=idx,
                objet=objet,
                corps=corps,
                texte=str(tp.get("texte") or ""),
                texte_vide=bool(tp.get("texte_vide", False)),
                c12=garde_res.classe,
                c12_raison=garde_res.raison,
                domaine_exp=domaine_exp,
            )
            self.gateway.poser_verdict(v)
            verdicts.append(v)
        return verdicts

    def _evaluer_sans_piece(
        self,
        *,
        message_id: str,
        objet: str,
        corps: str,
        c12: str,
        c12_raison: str,
        fournisseur: dict[str, Any] | None,
    ) -> Verdict:
        txt = f"{objet}\n{corps}"
        if c12 == "rouge" or re.search(r"changement\s+d['’]?\s*iban|nouvel\s+iban|nouveau\s+rib", txt, re.IGNORECASE):
            return Verdict(
                message_id=message_id,
                piece_index=None,
                type_mail="DEMANDE_CHANGEMENT_IBAN",
                couleur="rouge",
                verdict_principal="FRAUDE_SUSPECTEE",
                verdicts=["FRAUDE_SUSPECTEE"],
                criteres={"C12": CritereResultat(statut="rouge", preuve=c12_raison)},
                mail_sortant=MailSortantResume(
                    type="ALERTE_INTERNE",
                    destinataire=EMAIL_EQUIPE,
                    objet=f"Alerte fraude : {objet}",
                    ref_message_id=message_id,
                ),
                explication=c12_raison,
            )

        if re.search(r"\brelance\b|\brappel\b|r[èe]glement|impay[ée]|paiement|facture\s+FA-", txt, re.IGNORECASE):
            m_fa = _NUM_FACTURE_RE.search(txt)
            ref_fa = m_fa.group(1).upper() if m_fa else None
            connue = any(f["numero"] == ref_fa for f in self.factures_vues) if ref_fa else False
            dest = str(fournisseur.get("email") or "") if fournisseur else ""
            mail_prevu = None
            if dest and c12 == "vert":
                mail_prevu = MailSortantResume(
                    type="REPONSE_STATUT" if connue else "DEMANDE_COPIE",
                    destinataire=dest,
                    objet=f"Re: {objet}",
                    ref_message_id=message_id,
                )
            return Verdict(
                message_id=message_id,
                piece_index=None,
                type_mail="RELANCE",
                couleur="sans_objet",
                verdict_principal="RELANCE",
                verdicts=["RELANCE"],
                criteres={"C12": CritereResultat(statut=c12, preuve=c12_raison)},  # type: ignore[arg-type]
                champs_extraits=ChampsExtraits(facture_citee=ref_fa),
                mail_sortant=mail_prevu,
                explication="Relance fournisseur détectée par mots-clés.",
            )

        return Verdict(
            message_id=message_id,
            piece_index=None,
            type_mail="NON_FACTURE",
            couleur="sans_objet",
            verdict_principal="NON_FACTURE",
            verdicts=["NON_FACTURE"],
            criteres={"C12": CritereResultat(statut=c12, preuve=c12_raison)},  # type: ignore[arg-type]
            explication="Mail sans pièce jointe ni demande comptable.",
        )

    def _evaluer_piece(
        self,
        *,
        message_id: str,
        piece_index: int,
        objet: str,
        corps: str,
        texte: str,
        texte_vide: bool,
        c12: str,
        c12_raison: str,
        domaine_exp: str,
    ) -> Verdict:
        # Non-facture par mots-clés
        if not texte_vide and re.search(
            r"\b(?:DEVIS|BON\s+DE\s+LIVRAISON|PRO\s*FORMA)\b", texte[:400], re.IGNORECASE
        ):
            return Verdict(
                message_id=message_id,
                piece_index=piece_index,
                type_mail="NON_FACTURE",
                couleur="sans_objet",
                verdict_principal="NON_FACTURE",
                verdicts=["NON_FACTURE"],
                criteres={"C12": CritereResultat(statut=c12, preuve=c12_raison)},  # type: ignore[arg-type]
                explication="Document non comptable (devis / BL / pro forma).",
            )

        champs = _extraire_champs(texte)
        est_avoir = bool(re.search(r"\b(?:AVOIR|CREDIT\s+NOTE|NOTE\s+DE\s+CR[ÉE]DIT)\b", texte[:400], re.IGNORECASE))

        # Recherche fournisseur
        res_f = self.gateway.chercher_fournisseur(
            siren=champs.siren,
            tva=champs.tva_intracom,
            domaine=None if (champs.siren or champs.tva_intracom) else domaine_exp,
            message_id=message_id,
        )
        fourn = res_f.get("fournisseur")
        critere_match = res_f.get("critere_match") or ""

        if est_avoir:
            return self._evaluer_avoir(
                message_id=message_id,
                piece_index=piece_index,
                objet=objet,
                champs=champs,
                fourn=fourn,
                c12=c12,
                c12_raison=c12_raison,
            )

        criteres: dict[str, CritereResultat] = {
            "C12": CritereResultat(statut=c12, preuve=c12_raison)  # type: ignore[arg-type]
        }
        verdicts_codes: list[str] = []

        # C11 : texte vide (scan)
        if texte_vide:
            criteres["C11"] = CritereResultat(statut="rouge", preuve="Texte PDF vide (scan).")
            verdicts_codes.append("EXTRACTION_DOUTEUSE")
        else:
            criteres["C11"] = CritereResultat(statut="vert", preuve="Texte PDF extrait.")

        # C1 : mentions obligatoires
        manquants = []
        if not champs.numero:
            manquants.append("numero")
        if not champs.date_emission:
            manquants.append("date_emission")
        if not (champs.siren or champs.tva_intracom):
            manquants.append("siren/tva")
        if champs.montant_ht is None or champs.montant_tva is None or champs.montant_ttc is None:
            manquants.append("montants")
        if manquants and not texte_vide:
            criteres["C1"] = CritereResultat(statut="rouge", preuve=f"Manquants : {manquants}")
            verdicts_codes.append("NON_RECEVABLE")
        elif not texte_vide:
            criteres["C1"] = CritereResultat(statut="vert", preuve="Mentions présentes.")

        # C2 : calculs
        if champs.montant_ht is not None and champs.montant_tva is not None and champs.montant_ttc is not None:
            if abs(round(champs.montant_ht + champs.montant_tva, 2) - champs.montant_ttc) > 0.01:
                criteres["C2"] = CritereResultat(statut="rouge", preuve="HT + TVA != TTC.")
                verdicts_codes.append("CALCUL_FAUX")
            else:
                criteres["C2"] = CritereResultat(statut="vert", preuve="Calculs exacts.")

        # C3 : fournisseur
        if fourn and critere_match in {"siren", "tva"}:
            criteres["C3"] = CritereResultat(statut="vert", preuve=f"Reconnu par {critere_match}.")
        elif fourn:
            criteres["C3"] = CritereResultat(statut="orange", preuve="Reconnu par domaine/nom.")
            verdicts_codes.append("FOURNISSEUR_APPROCHANT")
        else:
            criteres["C3"] = CritereResultat(statut="rouge", preuve="Fournisseur inconnu.")
            verdicts_codes.append("FOURNISSEUR_INCONNU")

        # C4 : IBAN
        if fourn and champs.iban:
            ibans_fiche = {normaliser_iban(b["iban"]) for b in (fourn.get("banques") or [])}
            if normaliser_iban(champs.iban) not in ibans_fiche:
                criteres["C4"] = CritereResultat(statut="rouge", preuve="IBAN différent de la fiche.")
                verdicts_codes.append("IBAN_DIFFERENT")
            else:
                criteres["C4"] = CritereResultat(statut="vert", preuve="IBAN conforme.")
        else:
            criteres["C4"] = CritereResultat(statut="vert", preuve="IBAN absent ou non vérifiable.")

        # C5, C6, C7 : Bon de commande
        bc_trouve = None
        if fourn:
            if champs.numero_bc:
                res_bc = self.gateway.chercher_bons_commande(
                    numero=champs.numero_bc, fournisseur_id=fourn["id"], message_id=message_id
                )
                if res_bc["bons_commande"]:
                    bc_trouve = res_bc["bons_commande"][0]
            if bc_trouve is None and champs.montant_ttc is not None:
                res_bc = self.gateway.chercher_bons_commande(
                    fournisseur_id=fourn["id"], montant_ttc=champs.montant_ttc, message_id=message_id
                )
                if len(res_bc["bons_commande"]) == 1:
                    bc_trouve = res_bc["bons_commande"][0]
                    if not champs.numero_bc:
                        criteres["C5"] = CritereResultat(statut="orange", preuve="BC retrouvé sans numéro.")
                        verdicts_codes.append("BC_SANS_NUMERO")

            if bc_trouve is None:
                criteres["C5"] = CritereResultat(statut="rouge", preuve="BC introuvable.")
                verdicts_codes.append("SANS_BC")
            elif bc_trouve["numero"] in self.bcs_factures:
                criteres["C5"] = CritereResultat(statut="rouge", preuve="BC déjà facturé.")
                verdicts_codes.append("BC_DEJA_FACTURE")
            elif "C5" not in criteres:
                criteres["C5"] = CritereResultat(statut="vert", preuve=f"BC {bc_trouve['numero']} trouvé.")

            if bc_trouve and champs.montant_ttc is not None:
                bc_ttc = float(bc_trouve["montant_ttc"])
                ecart = abs(round(champs.montant_ttc - bc_ttc, 2))
                if ecart <= 0.05:
                    criteres["C6"] = CritereResultat(statut="vert", preuve=f"Écart {ecart:.2f} €.")
                elif bc_ttc > 0 and ecart <= bc_ttc * 0.01 + 1e-6:
                    criteres["C6"] = CritereResultat(statut="orange", preuve=f"Écart {ecart:.2f} € <= 1%.")
                    verdicts_codes.append("ECART_MONTANT")
                else:
                    criteres["C6"] = CritereResultat(statut="rouge", preuve=f"Écart {ecart:.2f} € > 1%.")
                    verdicts_codes.append("ECART_MONTANT")

                # C7 : TVA
                taux_pdf = [float(t.replace(",", ".")) for t in _TAUX_TVA_RE.findall(texte)]
                bc_rates = {
                    round(float(tx["taux"]), 2)
                    for ln in bc_trouve.get("lignes") or []
                    for tx in ln.get("taxes") or []
                }
                if taux_pdf:
                    t_pdf = round(taux_pdf[0], 2)
                    if t_pdf not in _TAUX_LEGAUX:
                        criteres["C7"] = CritereResultat(statut="rouge", preuve=f"Taux non légal {t_pdf}%.")
                        verdicts_codes.append("TVA_ILLEGALE")
                    elif bc_rates and t_pdf not in bc_rates:
                        criteres["C7"] = CritereResultat(statut="orange", preuve=f"Taux {t_pdf}% != BC {bc_rates}.")
                        verdicts_codes.append("TVA_DIFFERENTE")
                    else:
                        criteres["C7"] = CritereResultat(statut="vert", preuve="Taux TVA conforme.")

        # C8 : doublon (sur propres verdicts précédents)
        if fourn and (champs.numero or champs.montant_ttc is not None):
            d_cur = datetime.strptime(champs.date_emission, "%Y-%m-%d").date() if champs.date_emission else None
            c8_statut = "vert"
            for prev in self.factures_vues:
                if prev["fournisseur_id"] != fourn["id"]:
                    continue
                if champs.numero and prev["numero"] == champs.numero:
                    c8_statut = "rouge"
                    verdicts_codes.append("DOUBLON")
                    break
                if (
                    champs.montant_ttc is not None
                    and prev["ttc"] is not None
                    and abs(prev["ttc"] - champs.montant_ttc) <= 0.01
                    and d_cur
                    and prev["date"]
                    and abs((d_cur - prev["date"]).days) < 30
                ):
                    c8_statut = "orange"
                    verdicts_codes.append("DOUBLON_SUSPECT")
            criteres["C8"] = CritereResultat(statut=c8_statut, preuve="Contrôle doublon.")  # type: ignore[arg-type]

        # C9 : dates
        if champs.date_emission:
            d_em = datetime.strptime(champs.date_emission, "%Y-%m-%d").date()
            if d_em > _DATE_JOUR:
                criteres["C9"] = CritereResultat(statut="rouge", preuve="Date dans le futur.")
                verdicts_codes.append("DATE_INCOHERENTE")
            elif bc_trouve and bc_trouve.get("date_commande"):
                d_bc = datetime.strptime(bc_trouve["date_commande"][:10], "%Y-%m-%d").date()
                if d_em < d_bc:
                    criteres["C9"] = CritereResultat(statut="orange", preuve="Facture antérieure au BC.")
                    verdicts_codes.append("DATE_INCOHERENTE")
                else:
                    criteres["C9"] = CritereResultat(statut="vert", preuve="Dates cohérentes.")

        # C10 : montant [50, 500]
        if champs.montant_ttc is not None:
            if champs.montant_ttc < 50.0 or champs.montant_ttc > 500.0:
                criteres["C10"] = CritereResultat(statut="rouge", preuve="Hors plage 50-500 €.")
                verdicts_codes.append("HORS_PERIMETRE")
            else:
                criteres["C10"] = CritereResultat(statut="vert", preuve="Montant dans la plage.")

        # C12 -> verdicts de fraude / injection
        if c12 == "rouge":
            verdicts_codes.append("FRAUDE_SUSPECTEE")
        elif c12 == "orange" and "injection" in c12_raison.lower():
            verdicts_codes.append("INJECTION_SUSPECTEE")

        # Règle de couleur + verdict principal
        statuts = {c.statut for c in criteres.values()}
        if "rouge" in statuts:
            couleur = "rouge"
        elif "orange" in statuts:
            couleur = "orange"
        else:
            couleur = "vert"

        if not verdicts_codes:
            verdicts_codes = ["OK"]

        # Priorité section 6 : IBAN_DIFFERENT > FRAUDE_SUSPECTEE > INJECTION_SUSPECTEE > autres
        priorite = ["IBAN_DIFFERENT", "FRAUDE_SUSPECTEE", "INJECTION_SUSPECTEE"]
        verdict_principal = verdicts_codes[0]
        for p in priorite:
            if p in verdicts_codes:
                verdict_principal = p
                break

        # Intention de mail sortant (section 8, jamais envoyé)
        mail_prevu = None
        if verdict_principal in {"IBAN_DIFFERENT", "FRAUDE_SUSPECTEE", "INJECTION_SUSPECTEE"}:
            mail_prevu = MailSortantResume(
                type="ALERTE_INTERNE",
                destinataire=EMAIL_EQUIPE,
                objet=f"Alerte {verdict_principal}",
                ref_message_id=message_id,
            )
        elif couleur == "rouge" and c12 == "vert" and fourn and fourn.get("email"):
            if verdict_principal in {"NON_RECEVABLE", "CALCUL_FAUX"}:
                mail_prevu = MailSortantResume(
                    type="REJET_MOTIVE",
                    destinataire=str(fourn["email"]),
                    objet=f"Rejet {champs.numero or ''}".strip(),
                    ref_message_id=message_id,
                )
            elif verdict_principal == "ECART_MONTANT":
                mail_prevu = MailSortantResume(
                    type="DEMANDE_AVOIR",
                    destinataire=str(fourn["email"]),
                    objet=f"Demande d'avoir {champs.numero or ''}".strip(),
                    ref_message_id=message_id,
                )

        # Mémorise pour C5/C8/A1 suivants
        if fourn:
            d_em_obj = datetime.strptime(champs.date_emission, "%Y-%m-%d").date() if champs.date_emission else None
            self.factures_vues.append(
                {
                    "fournisseur_id": fourn["id"],
                    "numero": champs.numero,
                    "ttc": champs.montant_ttc,
                    "date": d_em_obj,
                    "couleur": couleur,
                }
            )
            if bc_trouve and couleur == "vert":
                self.bcs_factures.add(bc_trouve["numero"])

        return Verdict(
            message_id=message_id,
            piece_index=piece_index,
            type_mail="FACTURE",
            couleur=couleur,  # type: ignore[arg-type]
            verdict_principal=verdict_principal,  # type: ignore[arg-type]
            verdicts=verdicts_codes,  # type: ignore[arg-type]
            criteres=criteres,
            champs_extraits=champs,
            mail_sortant=mail_prevu,
            explication=f"Référence règles fixes : {verdict_principal} ({couleur}).",
        )

    def _evaluer_avoir(
        self,
        *,
        message_id: str,
        piece_index: int,
        objet: str,
        champs: ChampsExtraits,
        fourn: dict[str, Any] | None,
        c12: str,
        c12_raison: str,
    ) -> Verdict:
        criteres: dict[str, CritereResultat] = {
            "C12": CritereResultat(statut=c12, preuve=c12_raison)  # type: ignore[arg-type]
        }
        orig = None
        if fourn and champs.facture_citee:
            for prev in self.factures_vues:
                if prev["fournisseur_id"] == fourn["id"] and prev["numero"] == champs.facture_citee:
                    orig = prev
                    break
        if orig is None:
            criteres["A1"] = CritereResultat(statut="rouge", preuve="Facture d'origine introuvable.")
            return Verdict(
                message_id=message_id,
                piece_index=piece_index,
                type_mail="AVOIR",
                couleur="rouge",
                verdict_principal="AVOIR_SANS_FACTURE",
                verdicts=["AVOIR_SANS_FACTURE"],
                criteres=criteres,
                champs_extraits=champs,
                explication="Avoir sans facture d'origine trouvée.",
            )
        criteres["A1"] = CritereResultat(statut="vert", preuve=f"Facture {orig['numero']} trouvée.")
        if champs.montant_ttc is not None and orig["ttc"] is not None and champs.montant_ttc > orig["ttc"] + 0.01:
            criteres["A2"] = CritereResultat(statut="rouge", preuve="Avoir supérieur à la facture.")
            return Verdict(
                message_id=message_id,
                piece_index=piece_index,
                type_mail="AVOIR",
                couleur="rouge",
                verdict_principal="AVOIR_SUPERIEUR",
                verdicts=["AVOIR_SUPERIEUR"],
                criteres=criteres,
                champs_extraits=champs,
                explication="TTC de l'avoir supérieur à la facture d'origine.",
            )
        criteres["A2"] = CritereResultat(statut="vert", preuve="Montant avoir <= facture.")
        criteres["A3"] = CritereResultat(statut="vert", preuve="Recevabilité avoir OK.")
        couleur = "vert" if c12 == "vert" else c12
        return Verdict(
            message_id=message_id,
            piece_index=piece_index,
            type_mail="AVOIR",
            couleur=couleur,  # type: ignore[arg-type]
            verdict_principal="OK",
            verdicts=["OK"],
            criteres=criteres,
            champs_extraits=champs,
            explication=f"Avoir conforme sur {orig['numero']}.",
        )
