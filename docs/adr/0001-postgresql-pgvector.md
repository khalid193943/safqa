# ADR-0001 : PostgreSQL + pgvector plutôt qu'une base vectorielle dédiée

- Date : 2026-11-30
- Statut : accepté

## Contexte
Safqa doit ranger des dossiers, leurs fiches, des morceaux de texte et leurs vecteurs.
Le volume visé au départ : quelques milliers de dossiers, donc moins d'un million de morceaux.

## Décision
Tout ranger dans PostgreSQL : les vecteurs avec l'extension **pgvector** (index HNSW),
la recherche par mots avec le **plein texte** de PostgreSQL (`tsvector`).

## Alternatives étudiées
Qdrant, Pinecone, Weaviate : très bons pour des centaines de millions de vecteurs.

## Conséquences
- Une seule base à installer, sauvegarder et sécuriser. Une seule requête SQL peut filtrer
  par client (`espace_id`), par dossier, et trier par similarité.
- Cloud SQL (GCP) propose pgvector : rien de spécial à déployer.
- À réévaluer si le volume ou la latence de recherche deviennent un problème (mesuré par
  `/statistiques` et l'évaluation).
