"""Les « fournisseurs » d'IA : qui calcule les embeddings et qui génère le texte.

Deux fournisseurs, avec les mêmes méthodes, pour que le reste du code ne change jamais :

- FournisseurGemini   : le vrai LLM de Google (il faut GEMINI_API_KEY).
- FournisseurHorsLigne: aucun appel réseau, gratuit. Ses embeddings sont « lexicaux »
  (basés sur les mots), et il ne sait pas générer de texte. Il sert aux tests, à la CI
  et à faire tourner le projet sans clé. Les modules savent alors passer en mode
  « règles » (extraction par regex, réponse par extraits).

C'est le principe d'un « adaptateur » : on peut ajouter OpenAI ou Mistral plus tard
en écrivant une seule nouvelle classe.
"""

import hashlib
import re
from typing import Protocol

import numpy as np
from pydantic import BaseModel

from safqa.config import Reglages, reglages
from safqa.texte import mots_cles


class Fournisseur(Protocol):
    nom: str
    peut_generer: bool

    def embed(self, textes: list[str], tache: str = "RETRIEVAL_DOCUMENT") -> list[np.ndarray]: ...

    def generer(
        self, prompt: str, schema: type[BaseModel] | None = None, temperature: float = 0.0
    ) -> str: ...


def _unitaire(v: np.ndarray) -> np.ndarray:
    """Ramène un vecteur à une longueur 1 (utile pour la similarité cosinus)."""
    n = np.linalg.norm(v)
    return v / n if n > 0 else v


class FournisseurHorsLigne:
    """Embeddings par « hachage de mots » : chaque mot allume une case du vecteur.

    Deux textes qui partagent des mots sont proches. Ce n'est pas du vrai « sens »
    (« résiliation » et « fin du contrat » ne se ressemblent pas ici), mais c'est
    gratuit, rapide et toujours identique : parfait pour les tests.
    """

    nom = "hors_ligne"
    peut_generer = False

    def __init__(self, dimension: int):
        self.dimension = dimension

    def _vecteur(self, texte: str) -> np.ndarray:
        v = np.zeros(self.dimension, dtype=np.float32)
        mots = mots_cles(texte)
        # mots seuls + paires de mots voisins (un peu de contexte)
        unites = mots + [f"{a}_{b}" for a, b in zip(mots, mots[1:], strict=False)]
        for unite in unites:
            h = int(hashlib.md5(unite.encode()).hexdigest(), 16)
            v[h % self.dimension] += 1.0 if (h >> 8) % 2 else -1.0
        return _unitaire(v)

    def embed(self, textes: list[str], tache: str = "RETRIEVAL_DOCUMENT") -> list[np.ndarray]:
        return [self._vecteur(t) for t in textes]

    def generer(self, prompt, schema=None, temperature=0.0) -> str:
        raise RuntimeError("Le fournisseur hors ligne ne génère pas de texte.")


class FournisseurGemini:
    """Appelle l'API Gemini avec le SDK officiel `google-genai`."""

    nom = "gemini"
    peut_generer = True

    def __init__(self, r: Reglages):
        from google import genai  # importé ici : inutile de le charger en mode hors ligne

        if not r.gemini_api_key:
            raise ValueError("GEMINI_API_KEY manque dans les variables d'environnement.")
        self.client = genai.Client(api_key=r.gemini_api_key)
        self.r = r

    def embed(self, textes: list[str], tache: str = "RETRIEVAL_DOCUMENT") -> list[np.ndarray]:
        from google.genai import types

        vecteurs: list[np.ndarray] = []
        # L'API accepte des lots : on envoie 50 textes à la fois
        for i in range(0, len(textes), 50):
            res = self.client.models.embed_content(
                model=self.r.gemini_modele_embedding,
                contents=textes[i : i + 50],
                config=types.EmbedContentConfig(
                    output_dimensionality=self.r.dimension_embedding, task_type=tache
                ),
            )
            vecteurs += [_unitaire(np.array(e.values, dtype=np.float32)) for e in res.embeddings]
        return vecteurs

    def generer(self, prompt: str, schema=None, temperature: float = 0.0) -> str:
        from google.genai import types

        config = types.GenerateContentConfig(temperature=temperature)
        if schema is not None:  # sortie structurée : le modèle doit renvoyer ce JSON exact
            config.response_mime_type = "application/json"
            config.response_schema = schema
        rep = self.client.models.generate_content(
            model=self.r.gemini_modele, contents=prompt, config=config
        )
        return rep.text or ""


def obtenir_fournisseur(r: Reglages | None = None) -> Fournisseur:
    """Choisit le fournisseur selon la variable FOURNISSEUR."""
    r = r or reglages()
    if r.fournisseur == "gemini":
        return FournisseurGemini(r)
    return FournisseurHorsLigne(r.dimension_embedding)


def extraire_json(texte: str) -> str:
    """Enlève les ```json … ``` qu'un LLM ajoute parfois autour du JSON."""
    m = re.search(r"\{.*\}", texte, flags=re.S)
    return m.group(0) if m else texte
