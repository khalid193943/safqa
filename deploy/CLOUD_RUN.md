# Déployer Safqa sur Google Cloud (GCP)

Le plan : l'API tourne dans **Cloud Run** (un conteneur, sans serveur à gérer), la base dans
**Cloud SQL** (PostgreSQL géré, avec pgvector), les secrets dans **Secret Manager**.
L'ingestion quotidienne tourne dans un **Cloud Run Job** déclenché par **Cloud Scheduler**.

```
Internet ─▶ Cloud Run « safqa » (API + page web) ─▶ Cloud SQL (PostgreSQL + pgvector)
                       │                                   ▲
                       └──▶ API Gemini                     │
Cloud Scheduler (02:00) ─▶ Cloud Run Job « safqa-ingestion » (lit le bucket Cloud Storage)
```

> Avant tout : crée une **alerte de budget** (Facturation → Budgets et alertes).
> Les nouveaux comptes GCP ont des crédits d'essai : vérifie le montant actuel.

## 1. Préparer le projet (une seule fois)

```bash
export PROJET=mon-projet-safqa REGION=europe-west1
gcloud config set project $PROJET
gcloud services enable run.googleapis.com sqladmin.googleapis.com \
  secretmanager.googleapis.com artifactregistry.googleapis.com cloudbuild.googleapis.com \
  cloudscheduler.googleapis.com
```

## 2. La base Cloud SQL

```bash
gcloud sql instances create safqa-db --database-version=POSTGRES_16 \
  --region=$REGION --tier=db-f1-micro
gcloud sql databases create safqa --instance=safqa-db
gcloud sql users create safqa --instance=safqa-db --password="UN-MOT-DE-PASSE-SOLIDE"
```

L'extension pgvector est disponible sur Cloud SQL : Safqa lance lui-même
`CREATE EXTENSION IF NOT EXISTS vector` au démarrage.

## 3. Les secrets

```bash
# Connexion à Cloud SQL par le « socket » que Cloud Run fournit
echo -n "postgresql://safqa:UN-MOT-DE-PASSE-SOLIDE@/safqa?host=/cloudsql/$PROJET:$REGION:safqa-db" \
  | gcloud secrets create safqa-database-url --data-file=-
echo -n "TA-CLE-GEMINI" | gcloud secrets create safqa-gemini-key --data-file=-
echo -n "$(openssl rand -hex 24)" | gcloud secrets create safqa-cle-api --data-file=-
```

Donne au compte de service de Cloud Run le rôle « Accesseur de secrets »
(`roles/secretmanager.secretAccessor`) et « Client Cloud SQL » (`roles/cloudsql.client`).

## 4. Déployer l'API

```bash
gcloud run deploy safqa --source . --region $REGION \
  --add-cloudsql-instances $PROJET:$REGION:safqa-db \
  --set-secrets DATABASE_URL=safqa-database-url:latest,GEMINI_API_KEY=safqa-gemini-key:latest,CLE_API=safqa-cle-api:latest \
  --set-env-vars FOURNISSEUR=gemini \
  --memory 2Gi --cpu 2 --timeout 300 --no-allow-unauthenticated
```

`--source .` : Google construit l'image Docker à partir du `Dockerfile` et la range dans
Artifact Registry. `--no-allow-unauthenticated` : l'API n'est pas ouverte à tout le monde.
Pour une démo publique, retire cette option ; la clé `CLE_API` protège alors les routes.

## 5. L'ingestion de chaque nuit

```bash
gcloud storage buckets create gs://$PROJET-safqa-boite --location=$REGION
gcloud run jobs deploy safqa-ingestion --source . --region $REGION \
  --add-cloudsql-instances $PROJET:$REGION:safqa-db \
  --set-secrets DATABASE_URL=safqa-database-url:latest,GEMINI_API_KEY=safqa-gemini-key:latest \
  --set-env-vars FOURNISSEUR=gemini \
  --add-volume name=boite,type=cloud-storage,bucket=$PROJET-safqa-boite \
  --add-volume-mount volume=boite,mount-path=/boite \
  --command safqa --args ingerer,/boite
gcloud scheduler jobs create http safqa-nuit --location $REGION --schedule "0 2 * * *" \
  --time-zone "Africa/Casablanca" --http-method POST \
  --uri "https://run.googleapis.com/v2/projects/$PROJET/locations/$REGION/jobs/safqa-ingestion:run" \
  --oauth-service-account-email "COMPTE-DE-SERVICE@$PROJET.iam.gserviceaccount.com"
```

Tu déposes les PDF dans le bucket ; chaque nuit le job les ingère (les fichiers déjà vus
sont ignorés grâce à leur empreinte SHA-256). Avec beaucoup de sources, un orchestrateur
comme Airflow prend le relais : voir `orchestration/airflow_dag.py`.

## 6. Déployer depuis GitHub (optionnel)

Le fichier `.github/workflows/deploy.yml` déploie en un clic depuis l'onglet Actions.
À créer dans GitHub (Settings → Secrets and variables → Actions) :

| Nom | Type | Valeur |
| --- | --- | --- |
| `GCP_WORKLOAD_IDENTITY_PROVIDER` | secret | le fournisseur Workload Identity Federation |
| `GCP_SERVICE_ACCOUNT` | secret | le compte de service de déploiement |
| `GCP_REGION` | variable | `europe-west1` |
| `CLOUD_SQL_INSTANCE` | variable | `PROJET:REGION:safqa-db` |

## Données personnelles

Les dossiers d'appels d'offres sont publics. Si un client envoie ses propres documents
(offres, références), ce sont des données sensibles : choisis la région avec soin et vérifie
les règles marocaines (loi 09-08, CNDP) sur le transfert de données à l'étranger.
