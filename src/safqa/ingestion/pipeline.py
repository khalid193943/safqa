"""Le pipeline complet d'ingestion : du fichier PDF jusqu'à la base de données.

    fichier PDF
      → empreinte SHA-256 (déjà vu ? on s'arrête : c'est l'idempotence)
      → lire_pdf()        texte + OCR + tableaux          (pdf.py)
      → decouper()        1 article = 1 morceau          (decoupage.py)
      → embed()           texte → vecteur                (fournisseurs.py)
      → INSERT            morceaux + vecteurs dans PostgreSQL
      → extraire_fiche()  caution, date limite, pièces…  (extraction.py)

Tout se passe dans une transaction : si une étape plante, rien n'est écrit à moitié,
et le dossier est marqué « erreur » avec le message, pour pouvoir le relancer.
"""

import hashlib
import logging
import time
from dataclasses import dataclass
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from safqa.config import reglages
from safqa.extraction import extraire_fiche
from safqa.fournisseurs import Fournisseur
from safqa.ingestion.decoupage import decouper
from safqa.ingestion.pdf import lire_pdf
from safqa.texte import detecter_langue, forme_recherche

log = logging.getLogger("safqa.ingestion")


@dataclass
class ResultatIngestion:
    dossier_id: int | None
    nom_fichier: str
    statut: str  # "ok", "deja_present" ou "erreur"
    nb_morceaux: int = 0
    pages_ocr: int = 0
    duree_s: float = 0.0
    erreur: str | None = None


def empreinte(chemin: Path) -> str:
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def texte_a_indexer(nom_fichier: str, section: str, texte: str) -> str:
    """On ajoute le nom du fichier et la section devant le texte : un morceau « Article 4 »
    seul ne dit pas de quel appel d'offres il parle. C'est un « en-tête de contexte »."""
    return f"{nom_fichier} — {section}\n{texte}"


def ingerer_fichier(
    conn: psycopg.Connection,
    chemin: str | Path,
    fournisseur: Fournisseur,
    espace: str = "public",
    nom_fichier: str | None = None,
) -> ResultatIngestion:
    chemin = Path(chemin)
    nom = nom_fichier or chemin.name
    debut = time.perf_counter()
    emp = empreinte(chemin)

    existant = conn.execute(
        "SELECT id, statut FROM dossiers WHERE espace_id = %s AND empreinte = %s", (espace, emp)
    ).fetchone()
    if existant and existant["statut"] == "ok":
        conn.commit()
        return ResultatIngestion(existant["id"], nom, "deja_present")
    if existant:  # une tentative précédente a échoué : on recommence proprement
        conn.execute("DELETE FROM dossiers WHERE id = %s", (existant["id"],))
    # On termine la petite transaction de lecture : le bloc suivant est alors une VRAIE
    # transaction, validée (COMMIT) à la fin, ou annulée en entier en cas d'erreur.
    conn.commit()

    try:
        with conn.transaction():
            dossier_id = conn.execute(
                "INSERT INTO dossiers (espace_id, nom_fichier, empreinte) VALUES (%s, %s, %s) "
                "RETURNING id",
                (espace, nom, emp),
            ).fetchone()["id"]

            pages = lire_pdf(chemin)
            morceaux = decouper(pages, reglages().taille_max_morceau)
            if not morceaux:
                raise ValueError("Aucun texte lisible dans ce fichier.")
            a_indexer = [texte_a_indexer(nom, m.section, m.texte) for m in morceaux]
            vecteurs = fournisseur.embed(a_indexer, tache="RETRIEVAL_DOCUMENT")

            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO morceaux (dossier_id, page, section, type, langue, texte, "
                    "texte_normalise, embedding) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                    [
                        (
                            dossier_id,
                            m.page,
                            m.section,
                            m.type,
                            m.langue,
                            m.texte,
                            forme_recherche(t),
                            v,
                        )
                        for m, t, v in zip(morceaux, a_indexer, vecteurs, strict=True)
                    ],
                )

            fiche = extraire_fiche(pages, fournisseur)
            pages_ocr = sum(p.ocr for p in pages)
            conn.execute(
                "UPDATE dossiers SET statut = 'ok', langue = %s, nb_pages = %s, pages_ocr = %s, "
                "fiche = %s WHERE id = %s",
                (
                    detecter_langue(" ".join(p.texte for p in pages)),
                    len(pages),
                    pages_ocr,
                    Jsonb(fiche.model_dump()),
                    dossier_id,
                ),
            )
    except Exception as e:
        log.exception("Échec de l'ingestion de %s", nom)
        ligne = conn.execute(
            "INSERT INTO dossiers (espace_id, nom_fichier, empreinte, statut, erreur) "
            "VALUES (%s, %s, %s, 'erreur', %s) RETURNING id",
            (espace, nom, emp, str(e)[:500]),
        ).fetchone()
        conn.commit()
        return ResultatIngestion(
            ligne["id"], nom, "erreur", erreur=str(e), duree_s=round(time.perf_counter() - debut, 2)
        )

    duree = round(time.perf_counter() - debut, 2)
    log.info("Ingéré %s : %d morceaux, %d page(s) OCR, %.1fs", nom, len(morceaux), pages_ocr, duree)
    return ResultatIngestion(dossier_id, nom, "ok", len(morceaux), pages_ocr, duree)


def ingerer_dossier(
    conn: psycopg.Connection, dossier: str | Path, fournisseur: Fournisseur, espace: str = "public"
) -> list[ResultatIngestion]:
    """Ingère tous les PDF d'un dossier (c'est ce que lance l'orchestrateur chaque jour)."""
    return [
        ingerer_fichier(conn, f, fournisseur, espace) for f in sorted(Path(dossier).glob("*.pdf"))
    ]
