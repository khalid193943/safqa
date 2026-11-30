# Raccourcis. Exemple : « make test »
.PHONY: installer base exemples ingerer test evaluer api style

installer:   ## installe les dépendances
	uv sync

base:        ## démarre PostgreSQL + pgvector dans Docker
	docker compose up -d db

exemples:    ## recrée les 5 dossiers fictifs (il faut LibreOffice)
	uv run python scripts/generer_exemples.py

ingerer:     ## ingère les dossiers d'exemple
	uv run safqa ingerer data/exemples

test:        ## lance tous les tests
	uv run pytest -q

evaluer:     ## évaluation complète → eval/resultats.md
	uv run safqa evaluer

api:         ## démarre l'API sur http://localhost:8080
	uv run safqa api

style:       ## vérifie et corrige le style du code
	uv run ruff check --fix src tests scripts && uv run ruff format src tests scripts
