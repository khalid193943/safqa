"""Tests de l'extraction : règles FR/AR sur du texte, puis sur les vrais PDF d'exemple."""

import json

import pytest
from conftest import EXEMPLES, RACINE

from safqa.evaluation import noter_fiche
from safqa.extraction import FicheAppelOffres, comparer, extraire_par_regles
from safqa.ingestion.pdf import Page, lire_pdf


def test_regles_francais():
    texte = (
        "AVIS D'APPEL D'OFFRES OUVERT N° 12/2026/ABC\n"
        "Le 03/02/2027 à 9 heures 30, il sera procédé, dans les bureaux de la Commune Test, "
        "à l'ouverture des plis relatifs à l'appel d'offres sur offres des prix pour : "
        "l'entretien des espaces verts.\n"
        "Le cautionnement provisoire est fixé à : 3 500,00 dirhams.\n"
        "L'estimation des coûts des prestations établie par le maître d'ouvrage est fixée à : "
        "120 000,00 DH TTC.\n"
    )
    fiche = extraire_par_regles([Page(1, texte)])
    assert fiche.numero_ao == "12/2026/ABC"
    assert fiche.date_limite == "2027-02-03T09:30"
    assert fiche.caution_provisoire_mad == 3500.0
    assert fiche.estimation_mad == 120000.0
    assert fiche.maitre_ouvrage == "Commune Test"
    assert fiche.objet.startswith("l'entretien des espaces verts")
    assert {p.champ for p in fiche.preuves} >= {"caution_provisoire_mad", "date_limite"}


def test_regles_arabe_tolerent_les_erreurs_ocr():
    texte = (
        "في يوم 20/01/2027 على الساعة (11:00) سيتم فتح الأظرفة\n"
        "حود هبلغ الصمان المؤقت فية 12.000,00 ذرهم."
    )  # « ض→ص » et « د→ذ » : erreurs d'OCR
    fiche = extraire_par_regles([Page(1, texte)])
    assert fiche.caution_provisoire_mad == 12000.0
    assert fiche.date_limite == "2027-01-20T11:00"


def test_alerte_si_centimes_inhabituels():
    texte = "Le cautionnement provisoire est fixé à : 12 000,08 dirhams."
    fiche = extraire_par_regles([Page(1, texte)])
    assert fiche.alertes and "Centimes" in fiche.alertes[0]


def test_controle_croise_llm_contre_regles():
    llm = FicheAppelOffres(caution_provisoire_mad=15000.0, date_limite="2026-12-22T10:00")
    regles = FicheAppelOffres(caution_provisoire_mad=1500.0, date_limite="2026-12-22T10:00")
    alertes = comparer(llm, regles)
    assert len(alertes) == 1 and "Caution" in alertes[0]


VERITES = json.loads((RACINE / "eval" / "verite_extraction.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("fichier", sorted(VERITES))
def test_extraction_sur_les_dossiers_exemples(fichier):
    """Sur les 5 PDF, les règles doivent retrouver les 7 champs.

    Pour les SCANS, on tolère 1 champ raté : le résultat de l'OCR peut changer un peu
    selon la version de Tesseract (ex. « 12.000,08 » au lieu de « 12.000,00 »). Un montant
    avec des centimes inhabituels doit alors être signalé par une alerte.
    """
    fiche = extraire_par_regles(lire_pdf(EXEMPLES / fichier))
    notes = noter_fiche(fiche, VERITES[fichier])
    rates = [champ for champ, ok in notes.items() if not ok]
    if "SCAN" not in fichier:
        assert rates == []
        return
    assert len(rates) <= 1, rates
    if rates == ["caution_provisoire_mad"] and fiche.caution_provisoire_mad:
        if round(fiche.caution_provisoire_mad) != fiche.caution_provisoire_mad:
            assert any("Caution" in a for a in fiche.alertes)
