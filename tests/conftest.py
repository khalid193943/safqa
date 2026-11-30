"""Réglages communs des tests.

Les tests « unitaires » n'ont besoin de rien. Les tests « d'intégration » ont besoin d'une
base PostgreSQL + pgvector : adresse dans TEST_DATABASE_URL (par défaut la base locale
safqa_test). Si la base n'est pas joignable, ces tests sont ignorés (et pas en échec).
"""

import os
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

RACINE = Path(__file__).resolve().parents[1]
EXEMPLES = RACINE / "data" / "exemples"
URL_TEST = os.getenv("TEST_DATABASE_URL", "postgresql://postgres:dev@localhost:5432/safqa_test")

# Les tests tournent toujours sans LLM et sans clé API (gratuit et reproductible)
os.environ.update(DATABASE_URL=URL_TEST, FOURNISSEUR="hors_ligne")
os.environ.pop("CLE_API", None)
os.chdir(RACINE)


def _base_disponible() -> bool:
    try:
        psycopg.connect(URL_TEST, connect_timeout=3).close()
        return True
    except psycopg.OperationalError:
        serveur, nom_base = URL_TEST.rsplit("/", 1)
        try:  # la base de test n'existe peut-être pas encore : on la crée
            with psycopg.connect(f"{serveur}/postgres", autocommit=True, connect_timeout=3) as c:
                c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(nom_base)))
            return True
        except psycopg.Error:
            return False


BASE_OK = _base_disponible()
besoin_base = pytest.mark.skipif(not BASE_OK, reason="PostgreSQL + pgvector indisponible")


@pytest.fixture(scope="session")
def fournisseur():
    from safqa.config import reglages
    from safqa.fournisseurs import obtenir_fournisseur

    reglages.cache_clear()
    return obtenir_fournisseur()


@pytest.fixture(scope="session")
def base(fournisseur):
    """Une base propre, avec les 5 dossiers d'exemple déjà ingérés."""
    from safqa.db import connecter, creer_schema
    from safqa.ingestion.pipeline import ingerer_dossier

    conn = connecter(URL_TEST)
    conn.execute("DROP TABLE IF EXISTS journal, morceaux, dossiers CASCADE")
    conn.commit()
    creer_schema(conn)
    resultats = ingerer_dossier(conn, EXEMPLES, fournisseur)
    assert all(r.statut == "ok" for r in resultats), resultats
    yield conn
    conn.close()
