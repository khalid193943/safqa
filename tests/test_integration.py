"""Tests d'intégration : base réelle (PostgreSQL + pgvector), pipeline complet, API."""

from datetime import date

import pytest
from conftest import EXEMPLES, besoin_base
from fastapi.testclient import TestClient

from safqa.agent import outil_jours_restants, preparer_checklist
from safqa.evaluation import evaluer_recherche_et_reponses
from safqa.ingestion.pipeline import ingerer_fichier
from safqa.rag import REFUS, repondre
from safqa.recherche import rechercher

pytestmark = besoin_base


def test_ingestion_idempotente(base, fournisseur):
    fichier = EXEMPLES / "AO_01-2026_site-web_FR.pdf"
    assert ingerer_fichier(base, fichier, fournisseur).statut == "deja_present"
    nb = base.execute("SELECT count(*) AS n FROM dossiers WHERE statut = 'ok'").fetchone()["n"]
    assert nb == 5


def test_scans_passes_par_ocr(base):
    lignes = base.execute("SELECT nom_fichier, pages_ocr FROM dossiers").fetchall()
    ocr = {ligne["nom_fichier"]: ligne["pages_ocr"] for ligne in lignes}
    assert ocr["AO_02-2026_maintenance-informatique_SCAN.pdf"] == 1
    assert ocr["AO_01-2026_site-web_FR.pdf"] == 0


def test_recherche_trouve_le_bon_dossier(base, fournisseur):
    res = rechercher(base, fournisseur, "visite des lieux maintenance informatique")
    assert res[0].nom_fichier.startswith("AO_02")
    res = rechercher(base, fournisseur, "مبلغ الضمان المؤقت لأشغال التهيئة")
    assert any(r.nom_fichier.startswith("AO_03") for r in res[:3])


def test_rag_refuse_hors_sujet(base, fournisseur):
    rep = repondre(base, fournisseur, "Quel est le prix du ciment à Casablanca ?")
    assert rep.mode == "refus" and rep.reponse == REFUS


def test_rag_cite_ses_sources(base, fournisseur):
    rep = repondre(base, fournisseur, "Quand a lieu la visite des lieux pour la maintenance ?")
    assert rep.mode == "extractif"
    assert "18/12/2026" in rep.reponse
    assert rep.sources and rep.sources[0]["fichier"].startswith("AO_02")


def test_rag_bascule_en_mode_extractif_si_le_llm_tombe(base, fournisseur):
    """Si le LLM renvoie une erreur (quota, réseau), on répond quand même, par extraits."""

    class LLMEnPanne:
        nom, peut_generer = "panne", True

        def embed(self, textes, tache="RETRIEVAL_DOCUMENT"):
            return fournisseur.embed(textes, tache)

        def generer(self, *args, **kwargs):
            raise RuntimeError("429 quota dépassé")

    rep = repondre(base, LLMEnPanne(), "Quand a lieu la visite des lieux pour la maintenance ?")
    assert rep.mode == "extractif" and "18/12/2026" in rep.reponse


def test_agent_checklist(base, fournisseur):
    res = preparer_checklist(
        base, fournisseur, "agence web : création de site web", aujourd_hui=date(2026, 11, 30)
    )
    assert res.mode == "plan_fixe"
    assert "22/12/2026 à 10:00" in res.checklist and "dans 22 jours" in res.checklist
    assert "- [ ] la déclaration sur l'honneur" in res.checklist
    assert [e["outil"] for e in res.etapes][0] == "chercher_appels_offres"


def test_jours_restants():
    assert outil_jours_restants("2026-12-22T10:00", date(2026, 11, 30)) == 22
    assert outil_jours_restants("pas une date") is None


def test_evaluation_seuils_minimum(base, fournisseur):
    """Garde-fou de la CI : si la recherche se dégrade, le test échoue et rien n'est livré."""
    groupes = evaluer_recherche_et_reponses(base, fournisseur)["groupes"]
    assert groupes["fr"]["rappel@5"] >= 0.9
    assert groupes["ar"]["rappel@5"] >= 0.8
    assert groupes["hors_sujet"]["bonnes_reponses"] == 1.0


@pytest.fixture(scope="module")
def client(base):
    from safqa.api import app

    with TestClient(app) as c:
        yield c


def test_api_parcours_complet(client):
    assert client.get("/sante").json()["statut"] == "ok"
    assert "Safqa" in client.get("/").text

    dossiers = client.get("/dossiers").json()
    assert len(dossiers) == 5 and "preuves" not in dossiers[0]["fiche"]

    rep = client.post("/question", json={"question": "Quel est le prix du ciment ?"}).json()
    assert rep["mode"] == "refus"

    res = client.post("/agent/checklist", json={"profil": "maintenance informatique"}).json()
    assert "OFEVE" in res["checklist"]

    stats = client.get("/statistiques").json()
    assert any(s["route"] == "POST /question" for s in stats)


def test_api_refuse_les_mauvais_fichiers(client):
    r = client.post("/dossiers", files={"fichier": ("a.txt", b"bonjour", "text/plain")})
    assert r.status_code == 415
    r = client.post("/dossiers", files={"fichier": ("faux.pdf", b"pas un pdf", "application/pdf")})
    assert r.status_code == 415


def test_api_isolation_des_espaces(client):
    """Un dossier envoyé dans l'espace « client-a » est invisible pour « client-b »."""
    contenu = (EXEMPLES / "AO_04-2026_fournitures-informatiques_FR-AR.pdf").read_bytes()
    r = client.post(
        "/dossiers",
        headers={"X-Espace": "client-a"},
        files={"fichier": ("prive.pdf", contenu, "application/pdf")},
    )
    assert r.status_code == 201 and r.json()["statut"] == "ok"

    def noms(esp):
        return [d["nom_fichier"] for d in client.get("/dossiers", headers={"X-Espace": esp}).json()]

    noms_a, noms_b = noms("client-a"), noms("client-b")
    assert "prive.pdf" in noms_a and "prive.pdf" not in noms_b
    assert client.get("/dossiers", headers={"X-Espace": "Mauvais Espace!"}).status_code == 400


def test_api_cle_protege_l_envoi_mais_pas_la_lecture(client, monkeypatch):
    """Avec CLE_API : envoyer un dossier exige la clé ; lire et poser des questions, non."""
    from safqa.config import reglages

    contenu = (EXEMPLES / "AO_01-2026_site-web_FR.pdf").read_bytes()
    fichier = {"fichier": ("ao.pdf", contenu, "application/pdf")}
    monkeypatch.setenv("CLE_API", "secret-de-test")
    reglages.cache_clear()
    try:
        assert client.post("/dossiers", files=fichier).status_code == 401
        assert client.get("/statistiques").status_code == 401
        avec_cle = {"X-API-Key": "secret-de-test"}
        assert client.post("/dossiers", files=fichier, headers=avec_cle).status_code == 201
        assert client.get("/dossiers").status_code == 200
        assert client.post("/question", json={"question": "Quelle caution ?"}).status_code == 200
    finally:
        monkeypatch.delenv("CLE_API")
        reglages.cache_clear()
