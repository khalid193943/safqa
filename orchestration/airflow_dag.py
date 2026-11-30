"""DAG Airflow : chaque nuit, ingérer les nouveaux dossiers, puis relancer l'évaluation.

Un orchestrateur sert quand il y a plusieurs étapes et plusieurs sources : il lance les
tâches dans l'ordre, à l'heure, relance celles qui échouent et garde l'historique.

Pour un seul dossier à surveiller, Cloud Scheduler + Cloud Run Job suffit (deploy/CLOUD_RUN.md).
Ce fichier montre la version « Airflow » (Airflow 3 ; avec Airflow 2 : `airflow.decorators`).
Il n'est pas lancé par les tests : il faut un serveur Airflow (ou Cloud Composer sur GCP).
"""

import pendulum
from airflow.sdk import dag, task

BOITE = "/data/boite"  # le dossier où arrivent les nouveaux PDF


@dag(
    schedule="0 2 * * *",  # tous les jours à 2 h du matin
    start_date=pendulum.datetime(2026, 12, 1, tz="Africa/Casablanca"),
    catchup=False,
    tags=["safqa"],
)
def safqa_quotidien():
    @task(retries=2)
    def ingerer() -> dict:
        from safqa.db import connecter, creer_schema
        from safqa.fournisseurs import obtenir_fournisseur
        from safqa.ingestion.pipeline import ingerer_dossier

        with connecter() as conn:
            creer_schema(conn)
            resultats = ingerer_dossier(conn, BOITE, obtenir_fournisseur())
        bilan = {s: sum(r.statut == s for r in resultats) for s in ("ok", "deja_present", "erreur")}
        if bilan["erreur"]:
            print("Dossiers en erreur :", [r.nom_fichier for r in resultats if r.erreur])
        return bilan

    @task
    def evaluer(bilan: dict) -> None:
        if not bilan["ok"]:
            return  # rien de nouveau : inutile de réévaluer
        from safqa.db import connecter
        from safqa.evaluation import evaluer_recherche_et_reponses
        from safqa.fournisseurs import obtenir_fournisseur

        with connecter() as conn:
            groupes = evaluer_recherche_et_reponses(conn, obtenir_fournisseur())["groupes"]
        if groupes["fr"]["rappel@5"] < 0.9:
            raise ValueError(f"La recherche s'est dégradée : {groupes}")

    evaluer(ingerer())


safqa_quotidien()
