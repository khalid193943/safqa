# Image Docker de Safqa : Python 3.12 + Tesseract (OCR arabe et français).
# La même image tourne sur ton PC (docker compose) et sur Google Cloud Run.

FROM python:3.12-slim

# 1. Tesseract pour lire les PDF scannés (arabe + français)
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-ara tesseract-ocr-fra \
    && rm -rf /var/lib/apt/lists/*

# 2. uv pour installer les dépendances exactement comme dans uv.lock
RUN pip install --no-cache-dir uv

WORKDIR /app
# On copie d'abord la liste des dépendances : si le code change mais pas les dépendances,
# Docker réutilise cette étape (le build va beaucoup plus vite).
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

# 3. Le code, puis les exemples et les données d'évaluation
COPY src ./src
RUN uv sync --frozen --no-dev
COPY data ./data
COPY eval ./eval

# 4. Sécurité : l'application ne tourne pas en « root »
RUN useradd --create-home safqa && chown -R safqa /app
USER safqa

ENV PATH="/app/.venv/bin:$PATH" PORT=8080 PYTHONUNBUFFERED=1
EXPOSE 8080
# Cloud Run donne le port dans la variable PORT
CMD ["sh", "-c", "uvicorn safqa.api:app --host 0.0.0.0 --port ${PORT}"]
