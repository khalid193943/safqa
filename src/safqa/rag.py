"""Le RAG : répondre à une question à partir des dossiers, en citant les sources.

    question → recherche hybride → 6 extraits → LLM avec consignes strictes → réponse [1][2]
                                                                     → on VÉRIFIE les citations

Trois garde-fous contre les inventions :
1. Si la recherche ne trouve rien de pertinent, on refuse AVANT d'appeler le LLM.
2. Le prompt interdit de répondre sans les extraits, et oblige à citer [n].
3. Après la réponse, le code vérifie que chaque [n] existe. Une réponse sans citation
   valide est remplacée par un refus. On ne fait pas confiance au LLM sur parole.

Sans LLM (mode hors ligne), on renvoie les phrases les plus proches de la question,
avec leurs sources : c'est un mode « extractif », honnête mais moins agréable à lire.
"""

import logging
import math
import re
from dataclasses import dataclass, field

import psycopg

from safqa.config import reglages
from safqa.fournisseurs import Fournisseur
from safqa.recherche import Resultat, rechercher
from safqa.texte import mots_cles, nb_mots_communs

log = logging.getLogger("safqa.rag")
REFUS = "Je ne trouve pas la réponse dans les dossiers disponibles."

PROMPT_RAG = """Tu aides une entreprise marocaine à répondre à des appels d'offres publics.
Réponds à la question UNIQUEMENT avec les extraits numérotés ci-dessous.

Règles :
- Après chaque information, cite l'extrait entre crochets, par exemple [1] ou [2][3].
- Si les extraits ne contiennent pas la réponse, réponds exactement : « {refus} »
- Recopie les montants, dates et numéros exactement comme dans l'extrait.
- Réponds dans la langue de la question, en 5 phrases maximum.

Extraits :
{extraits}

Question : {question}
Réponse :"""


@dataclass
class Reponse:
    reponse: str
    sources: list[dict] = field(default_factory=list)
    mode: str = "llm"  # "llm", "extractif" ou "refus"
    citations_valides: bool = True


def _source(numero: int, r: Resultat) -> dict:
    return {
        "numero": numero,
        "dossier_id": r.dossier_id,
        "fichier": r.nom_fichier,
        "page": r.page,
        "section": r.section,
        "extrait": r.texte[:400],
    }


def pertinent(resultats: list[Resultat], question: str) -> bool:
    """Garde-fou n°1 : y a-t-il au moins un extrait qui parle vraiment de la question ?"""
    if not resultats:
        return False
    nb_mots = len(mots_cles(question))
    meilleur = max(r.mots_communs for r in resultats)
    sens = max((r.similarite or 0) for r in resultats)
    # au moins 2 mots de la question en commun (1 si la question n'a qu'un mot utile)
    # OU un sens assez proche. Le seuil de similarité dépend du modèle : il se règle
    # avec l'évaluation (eval/questions.json contient des questions hors sujet exprès).
    seuil_mots = min(2, nb_mots)
    return meilleur >= seuil_mots or sens >= reglages().seuil_similarite


def verifier_citations(texte: str, nb_extraits: int) -> tuple[bool, list[int]]:
    """Garde-fou n°3 : renvoie (toutes les citations sont valides ?, numéros cités)."""
    cites = sorted({int(n) for n in re.findall(r"\[(\d+)\]", texte)})
    valides = bool(cites) and all(1 <= n <= nb_extraits for n in cites)
    return valides, cites


QUESTION_CHIFFREE = re.compile(
    r"montant|combien|date|quand|d[ée]lai|prix|caution|estimation|"
    r"كم|مبلغ|متى|اجل|أجل|كلفة|تاريخ|ضمان",
    re.IGNORECASE,
)


def _reponse_extractive(question: str, resultats: list[Resultat]) -> Reponse:
    """Sans LLM : on choisit les 2 lignes les plus utiles dans les 3 meilleurs extraits.

    Chaque mot de la question compte selon sa rareté (idée du « IDF ») : « site web »
    revient dans beaucoup de lignes du dossier, « caution » dans une seule. Le mot rare
    désigne mieux la bonne ligne. +0,5 si on attend un chiffre et que la ligne en contient.
    """
    mots = mots_cles(question)
    veut_chiffre = bool(QUESTION_CHIFFREE.search(question))
    candidates = [
        (i, x.strip(), set(mots_cles(x)))
        for i, r in enumerate(resultats[:3], start=1)
        for x in r.texte.split("\n")
        if len(x.strip()) > 15
    ]
    if not candidates:
        return Reponse(REFUS, [], "refus")

    def poids(mot: str) -> float:
        presence = sum(nb_mots_communs([mot], jetons) > 0 for _, _, jetons in candidates)
        return math.log(1 + len(candidates) / (1 + presence))

    def score(c) -> float:
        _, ligne, jetons = c
        s = sum(poids(m) for m in mots if nb_mots_communs([m], jetons))
        return s + (0.5 if veut_chiffre and re.search(r"\d", ligne) else 0)

    choisies, vues = [], set()
    for i, ligne, _ in sorted(candidates, key=score, reverse=True):
        if ligne not in vues:
            choisies.append((i, ligne))
            vues.add(ligne)
        if len(choisies) == 2:
            break
    texte = "Extraits les plus proches de votre question :\n" + "\n".join(
        f"- {ligne} [{i}]" for i, ligne in choisies
    )
    numeros = sorted({i for i, _ in choisies})
    return Reponse(texte, [_source(n, resultats[n - 1]) for n in numeros], "extractif")


def repondre(
    conn: psycopg.Connection,
    fournisseur: Fournisseur,
    question: str,
    espace: str = "public",
    dossier_id: int | None = None,
    k: int = 6,
) -> Reponse:
    resultats = rechercher(conn, fournisseur, question, espace, k, dossier_id)
    if not pertinent(resultats, question):
        return Reponse(REFUS, [], "refus")
    if not fournisseur.peut_generer:
        return _reponse_extractive(question, resultats)

    extraits = "\n\n".join(
        f"[{i}] ({r.nom_fichier}, page {r.page}, {r.section})\n{r.texte}"
        for i, r in enumerate(resultats, start=1)
    )
    try:
        texte = fournisseur.generer(
            PROMPT_RAG.format(refus=REFUS, extraits=extraits, question=question)
        ).strip()
    except Exception:  # LLM indisponible (quota, réseau…) : on répond quand même, par extraits
        log.warning("LLM indisponible, réponse par extraits", exc_info=True)
        return _reponse_extractive(question, resultats)

    if REFUS[:25] in texte:
        return Reponse(REFUS, [], "refus")
    valides, cites = verifier_citations(texte, len(resultats))
    if not valides:  # une réponse sans preuve n'est pas montrée à l'utilisateur
        return Reponse(REFUS, [], "refus", citations_valides=False)
    sources = [_source(n, resultats[n - 1]) for n in cites]
    return Reponse(texte, sources, "llm")
