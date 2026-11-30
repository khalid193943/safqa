"""Connexion à PostgreSQL et création des tables.

On utilise psycopg (version 3) et l'extension pgvector, qui ajoute le type `vector`
pour ranger les embeddings directement dans la base.
"""

from importlib.resources import files

import psycopg
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row

from safqa.config import reglages


def connecter(url: str | None = None) -> psycopg.Connection:
    """Ouvre une connexion. Les lignes reviennent sous forme de dictionnaires."""
    conn = psycopg.connect(url or reglages().database_url, row_factory=dict_row)
    conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    register_vector(conn)  # permet d'envoyer des tableaux numpy comme vecteurs
    return conn


def creer_schema(conn: psycopg.Connection) -> None:
    """Crée les tables si elles n'existent pas encore (on peut le relancer sans risque)."""
    sql = files("safqa").joinpath("schema.sql").read_text(encoding="utf-8")
    sql = sql.replace("{dim}", str(reglages().dimension_embedding))
    conn.execute(sql)
    conn.commit()
