"""Le fournisseur Gemini est testé SANS réseau : on remplace le client Google par un faux.

On vérifie que notre code appelle le SDK avec les bons paramètres (modèle, dimension,
sortie structurée), et qu'il sait lire les réponses. Le vrai appel se teste à la main
avec une clé : FOURNISSEUR=gemini safqa evaluer
"""

import json
from types import SimpleNamespace

import numpy as np

from safqa.agent import Decision
from safqa.config import Reglages
from safqa.extraction import FicheAppelOffres
from safqa.fournisseurs import FournisseurGemini


class FauxModeles:
    def __init__(self):
        self.appels = []

    def embed_content(self, model, contents, config):
        self.appels.append(("embed", model, len(contents), config))
        return SimpleNamespace(
            embeddings=[SimpleNamespace(values=[3.0, 4.0] + [0.0] * 766) for _ in contents]
        )

    def generate_content(self, model, contents, config):
        self.appels.append(("generate", model, config))
        return SimpleNamespace(text=json.dumps({"action": "fin", "reponse_finale": "ok"}))


def fournisseur_avec_faux_client(monkeypatch):
    import google.genai

    faux = SimpleNamespace(models=FauxModeles())
    monkeypatch.setattr(google.genai, "Client", lambda api_key: faux)
    r = Reglages(fournisseur="gemini", gemini_api_key="cle-de-test")
    return FournisseurGemini(r), faux.models


def test_embed_par_lots_et_normalise(monkeypatch):
    f, modeles = fournisseur_avec_faux_client(monkeypatch)
    vecteurs = f.embed([f"texte {i}" for i in range(120)], tache="RETRIEVAL_DOCUMENT")
    assert len(vecteurs) == 120
    assert [a[2] for a in modeles.appels] == [50, 50, 20]  # 3 lots
    _, modele, _, config = modeles.appels[0]
    assert modele == "gemini-embedding-2"
    assert config.output_dimensionality == 768 and config.task_type == "RETRIEVAL_DOCUMENT"
    assert np.isclose(np.linalg.norm(vecteurs[0]), 1.0)


def test_generer_sortie_structuree(monkeypatch):
    f, modeles = fournisseur_avec_faux_client(monkeypatch)
    texte = f.generer("prompt", schema=Decision)
    assert Decision.model_validate_json(texte).action == "fin"
    _, _, config = modeles.appels[-1]
    assert config.response_mime_type == "application/json" and config.temperature == 0.0


def test_schema_fiche_accepte_par_le_sdk():
    """Le SDK doit accepter notre schéma Pydantic comme « response_schema »."""
    from google.genai import types

    config = types.GenerateContentConfig(
        response_mime_type="application/json", response_schema=FicheAppelOffres
    )
    assert config.response_schema is FicheAppelOffres
