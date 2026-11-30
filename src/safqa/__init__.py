"""Safqa (صفقة) : un assistant IA pour répondre aux appels d'offres publics marocains."""

import logging

__version__ = "0.1.0"

# Logs simples sur la sortie standard : Cloud Run les envoie dans Cloud Logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
