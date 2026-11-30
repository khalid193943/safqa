"""La ligne de commande `safqa` (pratique pour tester, et pour l'orchestrateur).

safqa init                         crée les tables
safqa ingerer data/exemples        ingère tous les PDF d'un dossier (ou un seul fichier)
safqa question "Quelle caution ?"  pose une question (RAG)
safqa checklist "agence web"       lance l'agent
safqa evaluer                      lance l'évaluation complète → eval/resultats.md
safqa api                          démarre l'API sur http://localhost:8080
"""

import argparse
import json
import os
from dataclasses import asdict
from pathlib import Path

from safqa.db import connecter, creer_schema
from safqa.fournisseurs import obtenir_fournisseur


def main() -> None:
    p = argparse.ArgumentParser(prog="safqa", description="Assistant appels d'offres")
    sous = p.add_subparsers(dest="commande", required=True)
    sous.add_parser("init", help="crée les tables")
    ing = sous.add_parser("ingerer", help="ingère un PDF ou un dossier de PDF")
    ing.add_argument("chemin")
    ing.add_argument("--espace", default="public")
    q = sous.add_parser("question", help="pose une question")
    q.add_argument("texte")
    c = sous.add_parser("checklist", help="lance l'agent checklist")
    c.add_argument("profil")
    sous.add_parser("evaluer", help="évaluation complète")
    sous.add_parser("api", help="démarre l'API")
    args = p.parse_args()

    if args.commande == "api":
        import uvicorn

        uvicorn.run("safqa.api:app", host="0.0.0.0", port=int(os.getenv("PORT", "8080")))
        return

    fournisseur = obtenir_fournisseur()
    with connecter() as conn:
        creer_schema(conn)
        if args.commande == "ingerer":
            from safqa.ingestion.pipeline import ingerer_dossier, ingerer_fichier

            chemin = Path(args.chemin)
            resultats = (
                ingerer_dossier(conn, chemin, fournisseur, args.espace)
                if chemin.is_dir()
                else [ingerer_fichier(conn, chemin, fournisseur, args.espace)]
            )
            for r in resultats:
                erreur = f" {r.erreur}" if r.erreur else ""
                print(
                    f"{r.statut:13} {r.nom_fichier}  ({r.nb_morceaux} morceaux, "
                    f"{r.pages_ocr} page(s) OCR, {r.duree_s}s){erreur}"
                )
        elif args.commande == "question":
            from safqa.rag import repondre

            print(
                json.dumps(
                    asdict(repondre(conn, fournisseur, args.texte)), ensure_ascii=False, indent=2
                )
            )
        elif args.commande == "checklist":
            from safqa.agent import preparer_checklist

            print(preparer_checklist(conn, fournisseur, args.profil).checklist)
        elif args.commande == "evaluer":
            from safqa.evaluation import (
                ecrire_rapport,
                evaluer_extraction,
                evaluer_recherche_et_reponses,
            )
            from safqa.ingestion.pipeline import ingerer_dossier

            ingerer_dossier(conn, Path("data/exemples"), fournisseur)
            print(
                ecrire_rapport(
                    evaluer_extraction(fournisseur),
                    evaluer_recherche_et_reponses(conn, fournisseur),
                    fournisseur,
                )
            )


if __name__ == "__main__":
    main()
