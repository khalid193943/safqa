"""L'API web de Safqa (FastAPI).

Routes :
    GET  /                    page web de démonstration
    GET  /sante               l'API et la base répondent-elles ?
    POST /dossiers            envoyer un PDF d'appel d'offres (ingestion)
    GET  /dossiers            liste des dossiers et de leur fiche
    GET  /dossiers/{id}       fiche complète, avec les preuves
    POST /recherche           recherche hybride
    POST /question            question → réponse avec sources (RAG)
    POST /agent/checklist     profil d'entreprise → checklist de candidature (agent)
    GET  /statistiques        monitoring : volume, latence, erreurs (24 dernières heures)

Documentation interactive automatique : /docs
Sécurité : si CLE_API est définie, les routes qui ÉCRIVENT ou qui exposent l'usage
(POST /dossiers, GET /statistiques) exigent l'en-tête X-API-Key. La lecture et les
questions restent ouvertes : c'est ce qu'il faut pour une démo publique.
Isolation : l'en-tête X-Espace choisit l'espace du client (par défaut « public »).
"""

import json
import logging
import re
import secrets
import tempfile
import time
from contextlib import asynccontextmanager
from dataclasses import asdict
from importlib.resources import files
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse
from pgvector.psycopg import register_vector
from psycopg import Connection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from safqa import __version__
from safqa.agent import preparer_checklist
from safqa.config import reglages
from safqa.db import connecter, creer_schema
from safqa.fournisseurs import obtenir_fournisseur
from safqa.ingestion.pipeline import ingerer_fichier
from safqa.rag import repondre
from safqa.recherche import rechercher

log = logging.getLogger("safqa.api")
ETAT: dict = {}  # le pool de connexions et le fournisseur, créés au démarrage


@asynccontextmanager
async def cycle_de_vie(app: FastAPI):
    """Au démarrage : crée les tables, ouvre le pool de connexions, choisit le fournisseur."""
    with connecter() as conn:
        creer_schema(conn)
    ETAT["pool"] = ConnectionPool(
        reglages().database_url,
        kwargs={"row_factory": dict_row},
        configure=register_vector,
        min_size=1,
        max_size=10,
        open=True,
    )
    ETAT["fournisseur"] = obtenir_fournisseur()
    log.info("Safqa démarre avec le fournisseur « %s »", ETAT["fournisseur"].nom)
    yield
    ETAT["pool"].close()


app = FastAPI(
    title="Safqa (صفقة)",
    version=__version__,
    description="Assistant IA pour répondre aux appels d'offres publics marocains.",
    lifespan=cycle_de_vie,
)


# ------------------------------ dépendances -----------------------------------


def connexion():
    with ETAT["pool"].connection() as conn:
        yield conn


def verifier_cle(x_api_key: Annotated[str | None, Header()] = None) -> None:
    attendue = reglages().cle_api
    if attendue and not (x_api_key and secrets.compare_digest(x_api_key, attendue)):
        raise HTTPException(401, "Clé API manquante ou invalide (en-tête X-API-Key).")


def espace(x_espace: Annotated[str, Header()] = "public") -> str:
    if not re.fullmatch(r"[a-z0-9_-]{1,40}", x_espace):
        raise HTTPException(400, "X-Espace : lettres minuscules, chiffres, - ou _ seulement.")
    return x_espace


# Routes protégées par la clé : l'envoi de fichiers (OCR = coûteux) et les statistiques
PROTEGE = [Depends(verifier_cle)]
# Raccourcis : « conn: Conn » = une connexion du pool ; « esp: Espace » = l'espace du client
Conn = Annotated[Connection, Depends(connexion)]
Espace = Annotated[str, Depends(espace)]


# ------------------------------ monitoring ------------------------------------


@app.middleware("http")
async def journaliser(request: Request, call_next):
    """Mesure chaque appel et l'écrit dans les logs (JSON, lisible par Cloud Logging)
    et dans la table « journal ». On n'enregistre jamais le texte des questions."""
    debut = time.perf_counter()
    request.state.details = {}
    reponse = await call_next(request)
    latence = int((time.perf_counter() - debut) * 1000)
    route = request.scope.get("route")
    chemin = getattr(route, "path", request.url.path)
    entree = {
        "route": f"{request.method} {chemin}",
        "statut": reponse.status_code,
        "latence_ms": latence,
        **request.state.details,
    }
    log.info(json.dumps(entree, ensure_ascii=False))
    if chemin not in ("/", "/sante", "/statistiques") and "pool" in ETAT:
        await run_in_threadpool(_ecrire_journal, entree, request.state.details)
    return reponse


def _ecrire_journal(entree: dict, details: dict) -> None:
    try:
        with ETAT["pool"].connection() as conn:
            conn.execute(
                "INSERT INTO journal (route, statut_http, latence_ms, details) "
                "VALUES (%s, %s, %s, %s)",
                (entree["route"], entree["statut"], entree["latence_ms"], Jsonb(details)),
            )
    except Exception:  # le monitoring ne doit jamais casser l'API
        log.warning("Écriture du journal impossible", exc_info=True)


# ------------------------------ modèles ---------------------------------------


class QuestionEntree(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    dossier_id: int | None = None


class RechercheEntree(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    k: int = Field(6, ge=1, le=20)


class AgentEntree(BaseModel):
    profil: str = Field(
        min_length=3, max_length=300, examples=["Agence web à Casablanca : sites et applications"]
    )


# ------------------------------ routes ----------------------------------------


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def accueil():
    return files("safqa").joinpath("static/index.html").read_text(encoding="utf-8")


@app.get("/sante")
def sante(conn: Conn):
    conn.execute("SELECT 1")
    return {"statut": "ok", "version": __version__, "fournisseur": ETAT["fournisseur"].nom}


@app.post("/dossiers", dependencies=PROTEGE, status_code=201)
def envoyer_dossier(
    request: Request, fichier: Annotated[UploadFile, File()], conn: Conn, esp: Espace
):
    # Fonction « def » (et pas « async def ») : FastAPI la lance dans un thread à part,
    # donc l'OCR (lent) ne bloque pas les autres requêtes.
    if not (fichier.filename or "").lower().endswith(".pdf"):
        raise HTTPException(415, "Seuls les fichiers PDF sont acceptés.")
    contenu = fichier.file.read()
    if len(contenu) > reglages().taille_max_fichier_mo * 1024 * 1024:
        raise HTTPException(413, f"Fichier trop gros (max {reglages().taille_max_fichier_mo} Mo).")
    if not contenu.startswith(b"%PDF"):
        raise HTTPException(415, "Ce fichier n'est pas un vrai PDF.")
    with tempfile.TemporaryDirectory() as tmp:
        chemin = Path(tmp) / "dossier.pdf"
        chemin.write_bytes(contenu)
        nom = Path(fichier.filename).name[:200]
        resultat = ingerer_fichier(conn, chemin, ETAT["fournisseur"], esp, nom)
    request.state.details = {"statut_ingestion": resultat.statut, "pages_ocr": resultat.pages_ocr}
    if resultat.statut == "erreur":
        raise HTTPException(422, f"Lecture impossible : {resultat.erreur}")
    return asdict(resultat)


@app.get("/dossiers")
def lister_dossiers(conn: Conn, esp: Espace):
    lignes = conn.execute(
        "SELECT id, nom_fichier, statut, langue, nb_pages, pages_ocr, fiche, cree_le "
        "FROM dossiers WHERE espace_id = ANY(%s) ORDER BY id DESC",
        (["public", esp],),
    ).fetchall()
    for ligne in lignes:
        if ligne["fiche"]:
            ligne["fiche"].pop("preuves", None)
    return lignes


@app.get("/dossiers/{dossier_id}")
def lire_dossier(dossier_id: int, conn: Conn, esp: Espace):
    ligne = conn.execute(
        "SELECT d.*, (SELECT count(*) FROM morceaux m WHERE m.dossier_id = d.id) AS nb_morceaux "
        "FROM dossiers d WHERE d.id = %s AND d.espace_id = ANY(%s)",
        (dossier_id, ["public", esp]),
    ).fetchone()
    if not ligne:
        raise HTTPException(404, "Dossier introuvable.")
    ligne.pop("empreinte", None)
    return ligne


@app.post("/recherche")
def route_recherche(e: RechercheEntree, conn: Conn, esp: Espace):
    return [r.en_dict() for r in rechercher(conn, ETAT["fournisseur"], e.question, esp, e.k)]


@app.post("/question")
def route_question(e: QuestionEntree, request: Request, conn: Conn, esp: Espace):
    rep = repondre(
        conn, ETAT["fournisseur"], e.question, esp, e.dossier_id, reglages().nb_resultats
    )
    request.state.details = {"mode": rep.mode, "nb_sources": len(rep.sources)}
    return asdict(rep)


@app.post("/agent/checklist")
def route_checklist(e: AgentEntree, request: Request, conn: Conn, esp: Espace):
    res = preparer_checklist(conn, ETAT["fournisseur"], e.profil, esp)
    request.state.details = {"mode": res.mode, "nb_etapes": len(res.etapes)}
    return asdict(res)


@app.get("/statistiques", dependencies=PROTEGE)
def statistiques(conn: Conn):
    """Le tableau de bord minimal : par route, sur 24 h."""
    return conn.execute(
        """SELECT route, count(*) AS appels,
                  round(avg(latence_ms)) AS latence_moyenne_ms,
                  percentile_disc(0.95) WITHIN GROUP (ORDER BY latence_ms) AS latence_p95_ms,
                  round(100.0 * avg((statut_http >= 500)::int), 1) AS taux_erreur_pct,
                  count(*) FILTER (WHERE details->>'mode' = 'refus') AS refus
           FROM journal WHERE cree_le > now() - interval '24 hours'
           GROUP BY route ORDER BY appels DESC"""
    ).fetchall()
