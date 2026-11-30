"""Tests unitaires : outils de texte, découpage, fusion RRF, citations. Aucune base requise."""

from safqa.ingestion.decoupage import decouper
from safqa.ingestion.pdf import Page
from safqa.rag import verifier_citations
from safqa.recherche import fusion_rrf
from safqa.texte import detecter_langue, lire_montant, mots_cles, normaliser, proches


def test_normaliser_francais_et_arabe():
    assert normaliser("  Résiliation  du CONTRAT ") == "resiliation du contrat"
    assert normaliser("الضَّمَان المؤقّت") == normaliser("الضمان المؤقت")  # voyelles ignorées
    assert normaliser("إعلان") == normaliser("اعلان")  # formes d'alif unifiées
    assert normaliser("٢٠٢٦") == "2026"  # chiffres arabes-indiens → latins


def test_mots_cles_enleve_mots_vides_et_article_arabe():
    assert mots_cles("Quel est le montant de la caution ?") == ["montant", "caution"]
    assert "ضمان" in mots_cles("الضمان المؤقت")
    assert "ضمان" in mots_cles("للضمان")  # « لل » + mot


def test_proches():
    assert proches("caution", "cautionnement")
    assert proches("pieces", "piece")  # pluriel
    assert not proches("site", "situation")


def test_lire_montant_formats_marocains():
    assert lire_montant("24 000,00") == 24000.0
    assert lire_montant("24.000,00") == 24000.0
    assert lire_montant("1 200 000,00") == 1200000.0
    assert lire_montant("2.400.000,00") == 2400000.0
    assert lire_montant("600\n000,00") == 600000.0
    assert lire_montant("abc") is None


def test_detecter_langue():
    assert detecter_langue("Le cautionnement provisoire") == "fr"
    assert detecter_langue("حدد مبلغ الضمان المؤقت") == "ar"
    assert detecter_langue("Article 1 — المادة 1 : صاحب المشروع") == "fr+ar"


def test_decouper_un_article_par_morceau_et_tableau_en_place():
    pages = [
        Page(
            1,
            "AVIS D'APPEL D'OFFRES N° 1/2026\nLe cautionnement provisoire est fixé à 5 000 DH."
            "\nArticle 1 : Objet\nFourniture de matériel informatique pour l'école.\n"
            "[[TABLEAU 0]]",
            tableaux=[[["Lot", "Quantité"], ["1", "80"]]],
        ),
        Page(
            2,
            "suite de l'article 1 sur la page suivante, avec des détails.\n"
            "المادة 2: الوثائق المثبتة\nالتصريح بالشرف\nشهادة الوضعية الجبائية",
        ),
    ]
    morceaux = decouper(pages)
    sections = [m.section for m in morceaux]
    assert sections == ["Avis d'appel d'offres", "Article 1 : Objet", "المادة 2: الوثائق المثبتة"]
    article_1 = morceaux[1]
    assert article_1.type == "tableau" and "| 1 | 80 |" in article_1.texte
    assert "page suivante" in article_1.texte  # l'article continue sur la page 2
    assert morceaux[2].langue == "ar"


def test_decouper_coupe_les_articles_trop_longs_avec_chevauchement():
    lignes = "\n".join(f"Ligne numéro {i} de l'article avec du texte." for i in range(60))
    morceaux = decouper([Page(1, "Article 1 : Long\n" + lignes)], taille_max=500)
    assert len(morceaux) > 1
    derniere_ligne_1 = morceaux[0].texte.split("\n")[-1]
    assert morceaux[1].texte.split("\n")[0] == derniere_ligne_1  # chevauchement d'une ligne


def test_fusion_rrf_recompense_les_deux_listes():
    scores = fusion_rrf([[1, 2, 3], [3, 4, 1]])
    assert max(scores, key=scores.get) in (1, 3)
    assert scores[1] > scores[2] and scores[3] > scores[4]


def test_verifier_citations():
    assert verifier_citations("La caution est de 15 000 DH [1].", 3) == (True, [1])
    assert verifier_citations("Réponse sans source.", 3) == (False, [])
    assert verifier_citations("Inventé [7].", 3) == (False, [7])
