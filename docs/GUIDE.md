# Comprendre Safqa, étape par étape

Ce guide explique tout le projet avec des mots simples. Lis-le dans l'ordre, avec le code
ouvert à côté. À la fin, tu dois pouvoir expliquer chaque fichier en entretien.

---

## 1. Safqa en 30 secondes

Une entreprise veut répondre à un appel d'offres public. Le dossier fait 20 pages, parfois
scanné, parfois en arabe. Safqa :

1. **lit** le dossier (même scanné) et le range dans une base ;
2. **remplit une fiche** : numéro, date limite, caution, estimation, pièces à fournir ;
3. **répond aux questions** en citant la page (« quelle caution ? » → « 15 000 DH [1] ») ;
4. **prépare la checklist** de candidature grâce à un agent.

Deux chaînes, comme dans la formation :

```
INGESTION (une fois par dossier)                QUESTION (à chaque fois, en direct)
PDF → lire/OCR → découper → vecteurs → base      question → recherche hybride → LLM → réponse [1]
                         └→ fiche (extraction)                                   └→ vérification
```

---

## 2. Le voyage d'un PDF (ingestion)

Point de départ : `src/safqa/ingestion/pipeline.py`, fonction `ingerer_fichier()`.

| Étape | Où | Ce qui se passe | Mot-clé à savoir expliquer |
| --- | --- | --- | --- |
| 1. Empreinte | `pipeline.py` · `empreinte()` | SHA-256 du fichier. Déjà vu ? On s'arrête. | Idempotence |
| 2. Lecture | `ingestion/pdf.py` · `lire_pdf()` | Texte de chaque page avec PyMuPDF. Tableaux avec pdfplumber. | Extraction PDF |
| 3. OCR | `pdf.py` · `ocr_page()` | Page presque vide = scan → Tesseract (arabe + français), puis 2e passage dans la seule langue trouvée. | OCR |
| 4. Réparations arabes | `pdf.py` · `_lettres_reparees()` | La ligature « لا » ressort à l'envers (« إعالن ») : on la remet à l'endroit grâce à la position des lettres. | Texte RTL, ligatures |
| 5. Nettoyage | `ingestion/decoupage.py` · `nettoyer()` | Enlève les caractères invisibles, recolle les mots coupés. | Normalisation |
| 6. Découpage | `decoupage.py` · `decouper()` | 1 article = 1 morceau (« Article 4 », « المادة 4 »). Les tableaux restent à leur place. | Chunking |
| 7. En-tête de contexte | `pipeline.py` · `texte_a_indexer()` | On ajoute « nom du fichier — section » devant chaque morceau. | Contextual chunk header |
| 8. Vecteurs | `fournisseurs.py` · `embed()` | Chaque morceau devient une liste de 768 nombres. | Embeddings |
| 9. Rangement | `pipeline.py` | `INSERT` dans `morceaux` (texte + vecteur + forme de recherche). | pgvector, tsvector |
| 10. Fiche | `extraction.py` · `extraire_fiche()` | Règles regex FR/AR, + LLM s'il est là, + comparaison des deux. | Sortie structurée |

Tout est dans **une transaction** : si une étape plante, rien n'est écrit à moitié et le
dossier est marqué « erreur » avec le message.

**Essaie toi-même :**
```bash
uv run python -c "
from safqa.ingestion.pdf import lire_pdf
for p in lire_pdf('data/exemples/AO_05-2026_nettoyage_AR_SCAN.pdf'):
    print(p.numero, p.ocr); print(p.texte[:400])"
```

---

## 3. Le voyage d'une question (RAG)

Point de départ : `src/safqa/rag.py`, fonction `repondre()`.

1. **Recherche hybride** (`recherche.py` · `rechercher()`)
   - par le sens : `ORDER BY embedding <=> vecteur_question` (distance cosinus, pgvector) ;
   - par les mots : `to_tsquery('simple', 'caution | provisoire')` (plein texte PostgreSQL) ;
   - fusion **RRF** : chaque liste donne `1 / (60 + rang)`, on additionne.
   - Filtre **espace** dans le SQL : un client ne voit que les dossiers publics et les siens.
2. **Garde-fou 1** (`pertinent()`) : si aucun morceau ne partage au moins 2 mots avec la
   question (ou n'a un sens assez proche), on **refuse** sans appeler le LLM.
3. **Prompt** (`PROMPT_RAG`) : « réponds UNIQUEMENT avec les extraits, cite [n], sinon dis
   que tu ne sais pas ». Température 0.
4. **Garde-fou 3** (`verifier_citations()`) : le code vérifie que chaque [n] existe.
   Une réponse sans citation valide est remplacée par un refus.
5. **Sans LLM** : `_reponse_extractive()` renvoie les 2 lignes les plus utiles, choisies avec
   un poids par mot (un mot rare comme « caution » compte plus que « site » qui revient partout).

**Essaie toi-même :**
```bash
uv run safqa question "Quand a lieu la visite des lieux pour la maintenance ?"
uv run safqa question "Quel est le prix du ciment à Casablanca ?"   # doit refuser
```

---

## 4. L'agent (`agent.py`)

Un agent = une **boucle** : le LLM choisit un outil → **notre code** l'exécute → le résultat
retourne au LLM → il choisit la suite. Au maximum 6 tours.

- Les 3 outils : `chercher_appels_offres`, `lire_fiche`, `jours_restants`.
- Le LLM répond avec une `Decision` en JSON, validée par Pydantic.
- Sans LLM, ou si le LLM répond mal : **plan fixe** (chercher → lire les fiches → rédiger).
- Chaque étape est enregistrée dans `etapes` : on voit toujours ce que l'agent a fait.

```bash
uv run safqa checklist "agence web : création de sites et d'applications"
```

---

## 5. L'API et la page web

- `api.py` : FastAPI. Les routes sont listées en haut du fichier ; la doc automatique est sur `/docs`.
- `Depends(...)` : FastAPI fournit à chaque route une connexion du **pool** (`Conn`) et
  l'espace du client (`Espace`, en-tête `X-Espace`).
- Sécurité : si `CLE_API` est définie, l'envoi de dossiers (`POST /dossiers`) et
  `/statistiques` exigent l'en-tête `X-API-Key` ; la lecture et les questions restent ouvertes,
  pour une démo publique. `secrets.compare_digest` évite les attaques par mesure du temps de réponse.
- Fichiers : seulement des PDF (vérifie l'extension ET les premiers octets `%PDF`), 25 Mo max.
- `envoyer_dossier` est une fonction `def` (pas `async`) : FastAPI la lance dans un thread,
  donc l'OCR (lent) ne bloque pas les autres utilisateurs.
- **Monitoring** : le « middleware » `journaliser()` mesure chaque appel, écrit une ligne JSON
  dans les logs (lue par Cloud Logging) et une ligne dans la table `journal`.
  `/statistiques` en fait un petit tableau de bord : appels, latence moyenne et p95, erreurs, refus.
  On n'enregistre **jamais** le texte des questions (confidentialité).
- `static/index.html` : la page de démo, en HTML + JavaScript simple. `/#demo` lance une
  question et l'agent tout seuls.

---

## 6. La base de données (`schema.sql`)

| Table | Une ligne = | Colonnes importantes |
| --- | --- | --- |
| `dossiers` | un fichier PDF | `espace_id`, `empreinte` (unique par espace), `statut`, `fiche` (JSONB) |
| `morceaux` | un article ou un tableau | `texte`, `embedding vector(768)`, `recherche tsvector` |
| `journal` | un appel à l'API | `route`, `latence_ms`, `statut_http`, `details` |

Deux index rendent la recherche rapide : **HNSW** sur les vecteurs, **GIN** sur le plein texte.

---

## 7. Prouver que ça marche : tests et évaluation

- `tests/` : 34 tests. Unitaires (texte, découpage, RRF, citations, regex), extraction sur les
  5 PDF, intégration avec une vraie base, API complète (y compris l'isolation entre clients et
  la clé API), et le fournisseur Gemini **sans réseau** (faux client).
- `eval/` : la vérité de chaque champ et 18 questions (dont 2 hors sujet).
- `safqa evaluer` écrit `eval/resultats.md` : précision de l'extraction, rappel@5, MRR,
  bonnes réponses, par langue.
- Dans la CI, `test_evaluation_seuils_minimum` fait échouer le build si le rappel baisse.

```bash
uv run pytest -q          # tous les tests
uv run safqa evaluer      # le rapport chiffré
```

---

## 8. Docker, CI, cloud

- `Dockerfile` : Python 3.12 + Tesseract, utilisateur non-root, port lu dans `PORT` (Cloud Run).
- `docker-compose.yml` : la base pgvector + l'API, en une commande.
- `.github/workflows/ci.yml` : à chaque push, une vraie base PostgreSQL est lancée, puis
  ruff, pytest, l'évaluation et la construction de l'image Docker.
- `.github/workflows/deploy.yml` + `deploy/CLOUD_RUN.md` : déploiement sur Cloud Run,
  Cloud SQL, Secret Manager, et ingestion de nuit (Cloud Scheduler + Cloud Run Job).
- `orchestration/airflow_dag.py` : la même ingestion de nuit, version Airflow.

---

## 9. Fichier par fichier

| Fichier | Rôle en une phrase |
| --- | --- |
| `config.py` | Les réglages, lus dans les variables d'environnement. |
| `texte.py` | Normaliser (accents, arabe), langue, mots-clés, montants marocains. |
| `db.py` + `schema.sql` | Connexion PostgreSQL et création des tables. |
| `fournisseurs.py` | Gemini ou hors ligne, avec les mêmes méthodes `embed` et `generer`. |
| `ingestion/pdf.py` | Lire un PDF : texte, OCR, tableaux, réparations arabes. |
| `ingestion/decoupage.py` | Nettoyer et découper : 1 article = 1 morceau. |
| `ingestion/pipeline.py` | Enchaîner toutes les étapes dans une transaction. |
| `extraction.py` | La fiche : règles, LLM, comparaison, alertes. |
| `recherche.py` | Recherche hybride + RRF + filtre par espace. |
| `rag.py` | Répondre avec des sources, et refuser quand il faut. |
| `agent.py` | L'agent checklist : outils, boucle, plan fixe. |
| `api.py` | Les routes web, la sécurité, le monitoring. |
| `evaluation.py` | Les notes chiffrées et le rapport. |
| `cli.py` | La commande `safqa`. |
| `scripts/generer_exemples.py` | Les 5 dossiers fictifs et leur vérité. |

---

## 10. Les questions qu'on te posera sur ce projet

1. **Pourquoi pgvector et pas Pinecone ?** Une seule base pour tout, filtre client dans la
   même requête SQL, disponible sur Cloud SQL. À revoir si le volume explose (ADR-0001).
2. **Pourquoi la recherche hybride ?** Le sens trouve les reformulations, les mots trouvent
   « 03/2026 » ou « CNSS ». RRF fusionne sans réglage (ADR-0002).
3. **Comment évites-tu les hallucinations ?** Refus avant le LLM si rien de pertinent,
   prompt strict, température 0, citations vérifiées par le code.
4. **Comment gères-tu l'arabe ?** OCR arabe, réparation de la ligature « لا », normalisation
   (alifs, voyelles, ta marbuta), racinisation légère « ال ».
5. **Comment sais-tu que ça marche ?** Vérité connue sur 5 dossiers et 18 questions,
   rappel@5 et MRR par langue, seuils dans la CI. Et je connais la limite : règles mises au
   point sur ces 5 dossiers (ADR-0005).
6. **Que se passe-t-il si le LLM se trompe sur la caution ?** Les règles lisent aussi la
   caution ; si les deux ne sont pas d'accord, une alerte « à vérifier » s'affiche.
7. **Comment isoles-tu les clients ?** `espace_id` sur chaque dossier, filtre dans le SQL de
   recherche, testé par `test_api_isolation_des_espaces`.
8. **Pourquoi un agent « fait maison » ?** Une cinquantaine de lignes lisibles, fonctionne avec tous les LLM,
   garde-fous clairs (ADR-0004).
9. **Comment le déploies-tu ?** Image Docker → Cloud Run, base Cloud SQL, secrets dans Secret
   Manager, ingestion de nuit par Cloud Scheduler.
10. **Qu'améliorerais-tu ensuite ?** Annoter de vrais dossiers, ajouter un reranker, une
    file d'attente pour l'ingestion, l'appel d'outils natif pour l'agent.

---

## 11. Limites connues (à dire honnêtement)

- Les règles d'extraction ont été mises au point sur 5 dossiers fictifs : il faut les mesurer
  sur de vrais dossiers.
- Le mode hors ligne est « lexical » : une question en français ne trouve pas un texte arabe.
  Avec Gemini (embeddings multilingues), c'est possible : à mesurer avec `FOURNISSEUR=gemini`.
- Le chemin Gemini est testé avec un faux client ; le vrai appel se vérifie avec une clé.
- L'ingestion se fait pendant la requête HTTP : pour de gros volumes, il faut une file
  d'attente (Cloud Tasks, Pub/Sub).
- Les tableaux des pages scannées sont lus comme du texte simple.
