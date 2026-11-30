"""L'évaluation : prouver avec des chiffres que Safqa marche (et voir où il se trompe).

Trois examens, sur des données dont on connaît la bonne réponse :

1. Extraction  : pour chaque dossier fictif, les champs trouvés = la vérité ?
                 (eval/verite_extraction.json)
2. Recherche   : pour chaque question, le bon passage est-il dans les 5 premiers résultats ?
                 → rappel@5 et MRR (eval/questions.json)
3. Réponses    : la réponse contient-elle la bonne valeur ? Refuse-t-elle les questions
                 hors sujet ? Les citations sont-elles valides ?

Le rapport est écrit dans eval/resultats.md. On relance l'évaluation après CHAQUE changement
(découpage, prompt, modèle…) : si un score baisse, on ne livre pas.
"""

import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import psycopg

from safqa.extraction import extraire_par_llm, extraire_par_regles
from safqa.fournisseurs import Fournisseur
from safqa.ingestion.pdf import lire_pdf
from safqa.rag import repondre
from safqa.recherche import rechercher
from safqa.texte import normaliser

RACINE = Path.cwd()  # on lance l'évaluation depuis la racine du projet
EVAL = RACINE / "eval"
EXEMPLES = RACINE / "data" / "exemples"
CHAMPS_EXACTS = ["numero_ao", "date_limite", "caution_provisoire_mad", "estimation_mad"]


def _compact(texte: str) -> str:
    """Forme normalisée et sans espaces : « 15 000,00 » et « 15000,00 » deviennent égaux."""
    return re.sub(r"\s+", "", normaliser(texte or ""))


def _contient(meule: str, aiguille: str) -> bool:
    return _compact(aiguille) in _compact(meule)


# --------------------------- 1. extraction ------------------------------------


def noter_fiche(fiche, verite: dict) -> dict[str, bool]:
    notes = {c: getattr(fiche, c) == verite[c] for c in CHAMPS_EXACTS}
    mo = fiche.maitre_ouvrage or ""
    notes["maitre_ouvrage"] = _contient(mo, verite["maitre_ouvrage_contient"])
    notes["objet"] = _contient(fiche.objet or "", verite["objet_contient"])
    pieces = " | ".join(fiche.pieces_administratives)
    notes["pieces"] = all(_contient(pieces, p) for p in verite["pieces_contiennent"])
    return notes


def evaluer_extraction(fournisseur: Fournisseur) -> dict:
    verites = json.loads((EVAL / "verite_extraction.json").read_text(encoding="utf-8"))
    methodes = ["regles"] + (["llm"] if fournisseur.peut_generer else [])
    resultats: dict = {m: {} for m in methodes}
    for fichier, verite in verites.items():
        pages = lire_pdf(EXEMPLES / fichier)
        resultats["regles"][fichier] = noter_fiche(extraire_par_regles(pages), verite)
        if "llm" in methodes:
            resultats["llm"][fichier] = noter_fiche(extraire_par_llm(pages, fournisseur), verite)
    resume = {}
    for m in methodes:
        notes = [ok for fiche in resultats[m].values() for ok in fiche.values()]
        resume[m] = round(sum(notes) / len(notes), 3)
    return {"par_fichier": resultats, "precision": resume}


# --------------------------- 2. et 3. recherche + réponses --------------------


def _rang_du_bon_passage(resultats, cas) -> int | None:
    for rang, r in enumerate(resultats, start=1):
        if r.nom_fichier == cas["fichier"] and _contient(r.texte, cas["passage"]):
            return rang
    return None


def evaluer_recherche_et_reponses(
    conn: psycopg.Connection, fournisseur: Fournisseur, k: int = 5
) -> dict:
    questions = json.loads((EVAL / "questions.json").read_text(encoding="utf-8"))
    par_groupe: dict = defaultdict(lambda: {"n": 0, "trouves": 0, "rr": 0.0, "bonnes": 0})
    details = []
    for cas in questions:
        g = par_groupe[cas["groupe"]]
        g["n"] += 1
        reponse = repondre(conn, fournisseur, cas["question"])
        if cas["fichier"] is None:  # hors sujet : la bonne réponse est un refus
            bonne = reponse.mode == "refus"
            rang = None
        else:
            rang = _rang_du_bon_passage(rechercher(conn, fournisseur, cas["question"], k=k), cas)
            if rang:
                g["trouves"] += 1
                g["rr"] += 1 / rang
            bonne = reponse.mode != "refus" and all(
                _contient(reponse.reponse, v) for v in cas["reponse_contient"]
            )
        g["bonnes"] += bonne
        details.append(
            {
                "question": cas["question"],
                "groupe": cas["groupe"],
                "rang": rang,
                "mode": reponse.mode,
                "bonne_reponse": bonne,
            }
        )

    groupes = {}
    for nom, g in par_groupe.items():
        avec_passage = nom != "hors_sujet"
        groupes[nom] = {
            "questions": g["n"],
            f"rappel@{k}": round(g["trouves"] / g["n"], 3) if avec_passage else None,
            "mrr": round(g["rr"] / g["n"], 3) if avec_passage else None,
            "bonnes_reponses": round(g["bonnes"] / g["n"], 3),
        }
    return {"groupes": groupes, "details": details}


# --------------------------- rapport ------------------------------------------


def ecrire_rapport(extraction: dict, recherche: dict, fournisseur: Fournisseur) -> str:
    champs = list(next(iter(extraction["par_fichier"]["regles"].values())))
    lignes = [
        "# Résultats de l'évaluation de Safqa",
        "",
        f"Date : {datetime.now():%Y-%m-%d %H:%M} · Fournisseur : `{fournisseur.nom}` · "
        "Données : 5 dossiers fictifs (`data/exemples`)",
        "",
        "## 1. Extraction des fiches",
        "",
        "| Méthode | Précision (tous champs) |",
        "| --- | --- |",
        *[f"| {m} | {p:.0%} |" for m, p in extraction["precision"].items()],
        "",
        "| Fichier | " + " | ".join(champs) + " |",
        "| --- |" + " --- |" * len(champs),
    ]
    for fichier, notes in extraction["par_fichier"]["regles"].items():
        lignes.append(
            f"| {fichier} | " + " | ".join("✅" if v else "❌" for v in notes.values()) + " |"
        )
    lignes += [
        "",
        "(tableau ci-dessus : méthode « regles »)",
        "",
        "## 2. Recherche et réponses",
        "",
        "| Groupe de questions | Questions | Rappel@5 | MRR | Bonnes réponses |",
        "| --- | --- | --- | --- | --- |",
    ]
    for nom, g in recherche["groupes"].items():
        r, m = g["rappel@5"], g["mrr"]
        lignes.append(
            f"| {nom} | {g['questions']} | {'—' if r is None else f'{r:.0%}'} | "
            f"{'—' if m is None else m} | {g['bonnes_reponses']:.0%} |"
        )
    lignes += [
        "",
        "Rappel@5 : le bon passage est dans les 5 premiers résultats. "
        "MRR : 1 si le bon passage est 1er, 0,5 s'il est 2e… "
        "Hors sujet : une bonne réponse est un refus.",
        "",
    ]
    rapport = "\n".join(lignes)
    (EVAL / "resultats.md").write_text(rapport, encoding="utf-8")
    (EVAL / "resultats.json").write_text(
        json.dumps(
            {"extraction": extraction, "recherche": recherche},
            ensure_ascii=False,
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )
    return rapport
