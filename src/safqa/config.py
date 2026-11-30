"""Réglages de Safqa.

Tous les réglages viennent des variables d'environnement (ou du fichier .env).
Comme ça, le même code tourne sur ton PC, dans Docker et sur Cloud Run :
seules les variables changent, jamais le code.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Reglages(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Base de données PostgreSQL (avec l'extension pgvector)
    database_url: str = "postgresql://postgres:dev@localhost:5432/safqa"

    # "gemini" = vrai LLM (il faut une clé) ; "hors_ligne" = sans LLM, pour tester gratuitement
    fournisseur: str = "hors_ligne"
    gemini_api_key: str | None = None
    gemini_modele: str = "gemini-3.8-flash"  # vérifie le nom actuel sur ai.google.dev
    gemini_modele_embedding: str = "gemini-embedding-2"
    dimension_embedding: int = 768  # doit être la même partout (base + modèle)

    # Sécurité : si une clé est définie, l'envoi de dossiers et /statistiques exigent
    # l'en-tête X-API-Key (la lecture et les questions restent ouvertes)
    cle_api: str | None = None

    # Ingestion
    langues_ocr: str = "ara+fra"  # langues de Tesseract
    taille_max_morceau: int = 1200  # en caractères
    taille_max_fichier_mo: int = 25

    # Recherche
    nb_resultats: int = 6
    # Similarité cosinus minimale pour considérer un extrait comme pertinent (à calibrer)
    seuil_similarite: float = 0.6


@lru_cache
def reglages() -> Reglages:
    """Charge les réglages une seule fois (puis les garde en mémoire)."""
    return Reglages()
