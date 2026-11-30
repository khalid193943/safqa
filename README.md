# Safqa · صفقة

[![CI](https://github.com/khalid193943/safqa/actions/workflows/ci.yml/badge.svg)](https://github.com/khalid193943/safqa/actions/workflows/ci.yml)

**Un assistant IA qui aide les entreprises marocaines à répondre aux appels d'offres publics.**
Il lit les dossiers (PDF français ou arabes, même scannés), en extrait une fiche vérifiable,
répond aux questions en citant la page, et prépare la checklist de candidature.

*An AI assistant for Moroccan public tenders: document pipeline with Arabic OCR, hybrid
search (pgvector + full-text), RAG with verified citations, structured extraction, a small
agent, evaluation, FastAPI, Docker, CI and Cloud Run deployment.*

![Interface de Safqa](docs/images/interface.png)

> Les 5 dossiers du dépôt sont **fictifs** (organismes inventés, mention « DOCUMENT FICTIF »
> sur chaque page). Ils servent à tester et à noter le système.

---

## Ce que fait Safqa

| Fonction | Exemple | Où dans le code |
| --- | --- | --- |
| Lire un dossier | PDF natif, scan (OCR arabe + français), tableaux, ligature « لا » réparée | `ingestion/pdf.py` |
| Remplir une fiche | numéro, date limite, caution, estimation, acheteur, pièces, avec preuves | `extraction.py` |
| Chercher | par le sens (pgvector) + par les mots (plein texte), fusion RRF | `recherche.py` |
| Répondre | « Quelle caution ? » → « 15 000,00 DH [1] », ou refus si rien de fiable | `rag.py` |
| Préparer la candidature | agent : trouve les appels d'offres, compte les jours, liste les pièces | `agent.py` |
| Surveiller | latence, erreurs, refus, par route (`/statistiques`) | `api.py` |

## Architecture

```mermaid
flowchart LR
  subgraph Ingestion["Ingestion (une fois par dossier)"]
    A[PDF / scan] --> B[Lecture + OCR<br/>PyMuPDF, Tesseract]
    B --> C[Découpage<br/>1 article = 1 morceau]
    C --> D[Embeddings]
    B --> X[Fiche<br/>règles + LLM]
  end
  D --> DB[(PostgreSQL<br/>+ pgvector)]
  X --> DB
  subgraph Question["Question (en direct)"]
    Q[Question] --> API[API FastAPI]
    API --> R[Recherche hybride<br/>sens + mots, RRF]
    R --> L[LLM<br/>Gemini]
    L --> V[Vérification<br/>des citations]
  end
  DB --> R
  API --> AG[Agent checklist]
  AG --> DB
```

## Démarrer

**Avec Docker (le plus simple)**

```bash
git clone https://github.com/khalid193943/safqa && cd safqa
docker compose up --build -d
docker compose exec api safqa ingerer data/exemples
# ouvrir http://localhost:8080  (ou http://localhost:8080/#demo)
```

**Sans Docker** (il faut PostgreSQL 16 + pgvector, et Tesseract avec `ara` et `fra`)

```bash
uv sync
cp .env.example .env          # puis remplir DATABASE_URL
uv run safqa ingerer data/exemples
uv run safqa question "Quand a lieu la visite des lieux pour la maintenance ?"
uv run safqa checklist "agence web : création de sites et d'applications"
uv run safqa api              # http://localhost:8080, documentation sur /docs
```

**Avec le vrai LLM** : `FOURNISSEUR=gemini` et `GEMINI_API_KEY=...` dans `.env`.
Sans clé, Safqa tourne en mode **hors ligne** : extraction par règles, réponses par extraits,
agent en plan fixe. C'est ce mode que la CI utilise (gratuit et reproductible).

## Évaluation

`uv run safqa evaluer` écrit [eval/resultats.md](eval/resultats.md). Résultats actuels en mode
hors ligne :

| Mesure | Résultat |
| --- | --- |
| Extraction par règles (7 champs × 5 dossiers) | 97 % (34/35) |
| Recherche, questions en français : rappel@5 / MRR | 100 % / 0,73 |
| Recherche, questions en arabe : rappel@5 / MRR | 100 % / 0,87 |
| Refus des questions hors sujet | 100 % (2/2) |
| Question française sur un dossier arabe | 0 % en hors ligne (embeddings lexicaux) |

Le seul champ raté est volontairement visible : l'OCR lit « 12.000,08 » au lieu de
« 12.000,00 » dans le scan arabe. Safqa affiche alors une alerte « centimes inhabituels,
à vérifier ». Avec Gemini, l'extraction LLM est comparée aux règles et la recherche
multilingue doit traiter le cas français → arabe : `FOURNISSEUR=gemini uv run safqa evaluer`.

## Tests et CI

34 tests (`uv run pytest -q`) : unitaires, extraction sur les 5 PDF, intégration avec une
vraie base, API complète (isolation des clients, clé API, fichiers refusés), fournisseur
Gemini sans réseau. À chaque push, GitHub Actions lance une base PostgreSQL + pgvector,
ruff, les tests, l'évaluation, puis construit l'image Docker.

## Déploiement

Démo à petit prix : Cloud Run + base Neon gratuite, en une dizaine de commandes dans
Cloud Shell. Production : Cloud Run + Cloud SQL + Secret Manager, ingestion de nuit par
Cloud Scheduler. Tout est dans [deploy/CLOUD_RUN.md](deploy/CLOUD_RUN.md). Version Airflow de l'ingestion :
[orchestration/airflow_dag.py](orchestration/airflow_dag.py).

## Structure

```
src/safqa/
  config.py            réglages (variables d'environnement)
  texte.py             normalisation FR/AR, mots-clés, montants
  db.py, schema.sql    PostgreSQL + pgvector
  fournisseurs.py      Gemini ou hors ligne (même interface)
  ingestion/           pdf.py · decoupage.py · pipeline.py
  extraction.py        fiche : règles + LLM + contrôle croisé
  recherche.py         hybride + RRF + isolation par espace
  rag.py               réponses avec citations vérifiées
  agent.py             agent checklist (boucle + garde-fous)
  api.py               FastAPI + monitoring
  evaluation.py, cli.py
  static/index.html    page de démo
scripts/generer_exemples.py   les 5 dossiers fictifs et leur vérité
eval/                  vérité, questions, résultats
tests/                 34 tests
docs/GUIDE.md          le projet expliqué étape par étape
docs/adr/              les décisions techniques
```

## Décisions techniques

- [ADR-0001 · PostgreSQL + pgvector](docs/adr/0001-postgresql-pgvector.md)
- [ADR-0002 · Recherche hybride + RRF](docs/adr/0002-recherche-hybride-rrf.md)
- [ADR-0003 · Fournisseur interchangeable et mode sans LLM](docs/adr/0003-deux-modes-llm-et-regles.md)
- [ADR-0004 · Agent en boucle avec décisions JSON](docs/adr/0004-agent-boucle-json.md)
- [ADR-0005 · Évaluer sur des dossiers fictifs](docs/adr/0005-donnees-fictives-pour-evaluer.md)

## Limites connues

- Les règles d'extraction ont été mises au point sur les 5 dossiers fictifs : les scores
  sur de vrais dossiers seront plus bas. Prochaine étape : annoter 30 vrais dossiers.
- Le mode hors ligne ne relie pas une question française à un texte arabe.
- Le chemin Gemini est testé avec un faux client ; le vrai appel se vérifie avec une clé.
- L'ingestion se fait pendant la requête HTTP ; pour de gros volumes, il faut une file d'attente.

## Données réelles

Les vrais dossiers se téléchargent gratuitement sur le portail marocain des marchés publics
(marchespublics.gov.ma), en respectant ses conditions d'utilisation. Safqa ne télécharge rien
automatiquement : on dépose les PDF dans un dossier ou via l'API.

## Auteur

Khalid Lagouiti — ingénieur IA & backend · [LinkedIn](https://linkedin.com/in/khalid-lagouiti)

Code publié pour démonstration, tous droits réservés (voir [LICENSE](LICENSE)).
