-- Schéma de la base Safqa.
-- {dim} est remplacé par la dimension des embeddings (768 par défaut) au démarrage.

CREATE EXTENSION IF NOT EXISTS vector;

-- Un « dossier » = un fichier PDF d'appel d'offres (avis, règlement de consultation, CPS…)
CREATE TABLE IF NOT EXISTS dossiers (
    id           SERIAL PRIMARY KEY,
    espace_id    TEXT NOT NULL DEFAULT 'public',  -- isole les données de chaque client
    nom_fichier  TEXT NOT NULL,
    empreinte    TEXT NOT NULL,                   -- SHA-256 : le même fichier n'entre qu'une fois
    langue       TEXT,                            -- 'fr', 'ar' ou 'fr+ar'
    nb_pages     INT,
    pages_ocr    INT NOT NULL DEFAULT 0,          -- combien de pages étaient des scans
    statut       TEXT NOT NULL DEFAULT 'en_cours',-- en_cours, ok, erreur
    erreur       TEXT,
    fiche        JSONB,                           -- résultat de l'extraction (caution, date…)
    cree_le      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (espace_id, empreinte)
);

-- Un « morceau » = un bout de texte cherchable (un article, un tableau…)
CREATE TABLE IF NOT EXISTS morceaux (
    id               SERIAL PRIMARY KEY,
    dossier_id       INT NOT NULL REFERENCES dossiers(id) ON DELETE CASCADE,
    page             INT NOT NULL,
    section          TEXT,                       -- ex. « Article 5 » ou « Tableau »
    type             TEXT NOT NULL DEFAULT 'texte',
    langue           TEXT,
    texte            TEXT NOT NULL,              -- le texte tel quel (pour l'afficher)
    texte_normalise  TEXT NOT NULL,              -- le texte normalisé (pour chercher)
    embedding        vector({dim}) NOT NULL,     -- le « sens » du texte
    recherche        tsvector GENERATED ALWAYS AS (to_tsvector('simple', texte_normalise)) STORED
);

CREATE INDEX IF NOT EXISTS morceaux_embedding_idx ON morceaux USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS morceaux_recherche_idx ON morceaux USING gin (recherche);
CREATE INDEX IF NOT EXISTS morceaux_dossier_idx ON morceaux (dossier_id);

-- Journal de chaque appel à l'API (monitoring). On ne stocke PAS le texte des questions.
CREATE TABLE IF NOT EXISTS journal (
    id          BIGSERIAL PRIMARY KEY,
    route       TEXT NOT NULL,
    statut_http INT NOT NULL,
    latence_ms  INT NOT NULL,
    details     JSONB,
    cree_le     TIMESTAMPTZ NOT NULL DEFAULT now()
);
