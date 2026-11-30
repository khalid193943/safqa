"""La recherche hybride : par le sens ET par les mots, puis on fusionne.

- Par le sens (vecteurs, pgvector) : trouve « caution » quand on demande « garantie ».
- Par les mots (plein texte PostgreSQL) : trouve exactement « 03/2026 » ou « CNSS ».
- Fusion RRF (Reciprocal Rank Fusion) : un morceau bien classé dans les deux listes gagne.

Chaque requête est filtrée par espace : un client ne voit que les dossiers publics et
les siens. Ce filtre est dans le SQL, donc impossible à oublier côté API.
"""

from dataclasses import asdict, dataclass

import psycopg

from safqa.fournisseurs import Fournisseur
from safqa.texte import mots_cles, nb_mots_communs

COLONNES = """m.id, m.dossier_id, d.nom_fichier, m.page, m.section, m.type, m.texte"""


@dataclass
class Resultat:
    morceau_id: int
    dossier_id: int
    nom_fichier: str
    page: int
    section: str | None
    type: str
    texte: str
    score: float = 0.0  # score RRF final
    similarite: float | None = None  # similarité cosinus (0 à 1), si trouvé par le sens
    mots_communs: int = 0  # nombre de mots de la question présents dans le morceau

    def en_dict(self) -> dict:
        return asdict(self)


def _filtre(espace: str, dossier_id: int | None) -> tuple[str, list]:
    sql = "d.statut = 'ok' AND d.espace_id = ANY(%s)"
    params: list = [["public", espace]]
    if dossier_id is not None:
        sql += " AND d.id = %s"
        params.append(dossier_id)
    return sql, params


def par_le_sens(conn, vecteur, espace: str, k: int, dossier_id: int | None = None):
    filtre, params = _filtre(espace, dossier_id)
    return conn.execute(
        f"""SELECT {COLONNES}, 1 - (m.embedding <=> %s) AS similarite
            FROM morceaux m JOIN dossiers d ON d.id = m.dossier_id
            WHERE {filtre}
            ORDER BY m.embedding <=> %s LIMIT %s""",
        [vecteur, *params, vecteur, k],
    ).fetchall()


def par_les_mots(conn, question: str, espace: str, k: int, dossier_id: int | None = None):
    mots = mots_cles(question)
    if not mots:
        return []
    # « caution | provisoire | montant » : un morceau qui contient au moins un mot
    requete = " | ".join(mots)
    filtre, params = _filtre(espace, dossier_id)
    return conn.execute(
        f"""SELECT {COLONNES}, ts_rank_cd(m.recherche, q) AS rang
            FROM morceaux m JOIN dossiers d ON d.id = m.dossier_id,
                 to_tsquery('simple', %s) q
            WHERE m.recherche @@ q AND {filtre}
            ORDER BY rang DESC LIMIT %s""",
        [requete, *params, k],
    ).fetchall()


def fusion_rrf(classements: list[list[int]], k: int = 60) -> dict[int, float]:
    """Chaque liste donne 1 / (k + rang) à chaque élément. On additionne.

    k = 60 est la valeur classique : elle évite qu'un seul 1er rang écrase tout.
    """
    scores: dict[int, float] = {}
    for classement in classements:
        for rang, identifiant in enumerate(classement, start=1):
            scores[identifiant] = scores.get(identifiant, 0.0) + 1.0 / (k + rang)
    return scores


def rechercher(
    conn: psycopg.Connection,
    fournisseur: Fournisseur,
    question: str,
    espace: str = "public",
    k: int = 6,
    dossier_id: int | None = None,
) -> list[Resultat]:
    vecteur = fournisseur.embed([question], tache="RETRIEVAL_QUERY")[0]
    sens = par_le_sens(conn, vecteur, espace, k * 3, dossier_id)
    mots = par_les_mots(conn, question, espace, k * 3, dossier_id)
    mots_question = mots_cles(question)

    def communs(ligne) -> int:
        """Combien de mots de la question se trouvent dans le morceau (et son contexte)."""
        texte = set(mots_cles(f"{ligne['nom_fichier']} {ligne['section']} {ligne['texte']}"))
        return nb_mots_communs(mots_question, texte)

    # Dans la liste « par les mots », un morceau qui contient PLUS de mots différents de la
    # question passe devant (le rang de PostgreSQL départage les égalités).
    mots = sorted(mots, key=communs, reverse=True)

    lignes = {ligne["id"]: ligne for ligne in [*sens, *mots]}
    scores = fusion_rrf([[ligne["id"] for ligne in sens], [ligne["id"] for ligne in mots]])
    similarites = {ligne["id"]: float(ligne["similarite"]) for ligne in sens}

    resultats = []
    for identifiant in sorted(scores, key=scores.get, reverse=True)[:k]:
        ligne = lignes[identifiant]
        resultats.append(
            Resultat(
                morceau_id=ligne["id"],
                dossier_id=ligne["dossier_id"],
                nom_fichier=ligne["nom_fichier"],
                page=ligne["page"],
                section=ligne["section"],
                type=ligne["type"],
                texte=ligne["texte"],
                score=round(scores[identifiant], 5),
                similarite=similarites.get(identifiant),
                mots_communs=communs(ligne),
            )
        )
    return resultats
