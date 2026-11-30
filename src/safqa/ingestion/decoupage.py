"""Étape 2 du pipeline : nettoyer le texte et le découper en morceaux.

Règle principale : 1 article = 1 morceau. Un article de règlement de consultation parle
d'un seul sujet (les pièces à fournir, le délai…), donc c'est la bonne unité à chercher.

- Les titres reconnus : « Article 4 », « Art. 4 », « المادة 4 », « الفصل 4 », « البند 4 ».
- Le texte avant le premier article (l'avis d'appel d'offres) forme sa propre section.
  Un nouvel avis (ex. la version arabe d'un dossier bilingue) ouvre aussi une section.
- Un article trop long est coupé en plusieurs morceaux, avec 1 ligne de chevauchement.
- Un tableau reste dans la section où il se trouve, au format « | a | b | c | » ;
  le morceau est alors marqué type="tableau".
"""

import re
from dataclasses import dataclass

from safqa.ingestion.pdf import Page
from safqa.texte import detecter_langue

TITRE = re.compile(
    r"^\s*(?:(?:article|art\.)\s*\d+|(?:المادة|الفصل|البند)\s*\d+)", flags=re.IGNORECASE
)
# Début d'un nouvel avis (ex. la version arabe d'un dossier bilingue)
REPERE_TABLEAU = re.compile(r"^\[\[TABLEAU (\d+)\]\]$")
AVIS = re.compile(r"^\s*(?:avis d.appel d.offres|إعلان عن طلب عروض)", flags=re.IGNORECASE)
# Caractères invisibles de direction (souvent ajoutés par l'OCR ou Word)
_BIDI = re.compile(r"[‎‏‪-‮⁦-⁩﻿]")


@dataclass
class Morceau:
    page: int
    section: str
    type: str  # "texte" ou "tableau"
    texte: str
    langue: str


def nettoyer(texte: str) -> str:
    """Enlève les caractères invisibles, recolle les mots coupés en fin de ligne."""
    texte = _BIDI.sub("", texte)
    texte = re.sub(r"(\w)-\n(\w)", r"\1\2", texte)  # « conces-\nsion » → « concession »
    texte = re.sub(r"[ \t]+", " ", texte)
    texte = re.sub(r"\n{3,}", "\n\n", texte)
    return texte.strip()


def _titre_court(ligne: str) -> str:
    return ligne.strip()[:80]


def _couper(lignes: list[str], taille_max: int) -> list[str]:
    """Regroupe les lignes en paquets de taille_max caractères (1 ligne de chevauchement)."""
    paquets, courant = [], []
    for ligne in lignes:
        if courant and sum(len(x) for x in courant) + len(ligne) > taille_max:
            paquets.append("\n".join(courant))
            courant = courant[-1:]  # chevauchement : on répète la dernière ligne
        courant.append(ligne)
    if courant:
        paquets.append("\n".join(courant))
    return paquets


def tableau_en_texte(tableau: list[list[str]]) -> str:
    """[["Lot", "Quantité"], ["1", "80"]] → « | Lot | Quantité | » puis « | 1 | 80 | »."""
    return "\n".join("| " + " | ".join(ligne) + " |" for ligne in tableau)


def decouper(pages: list[Page], taille_max: int = 1200) -> list[Morceau]:
    """Transforme les pages d'un dossier en morceaux prêts à être indexés."""
    morceaux: list[Morceau] = []
    etat = {"section": "Avis d'appel d'offres", "page": 1, "tableau": False}
    tampon: list[str] = []

    def vider() -> None:
        texte = "\n".join(tampon).strip()
        if len(texte) < 20:  # trop court pour être utile
            return
        type_ = "tableau" if etat["tableau"] else "texte"
        for bout in _couper(texte.split("\n"), taille_max):
            morceaux.append(
                Morceau(etat["page"], etat["section"], type_, bout, detecter_langue(bout))
            )

    for page in pages:
        if not tampon:
            etat["page"] = page.numero
        for ligne in nettoyer(page.texte).split("\n"):
            repere = REPERE_TABLEAU.match(ligne.strip())
            if repere:  # on remet le tableau à sa place, ligne par ligne
                tableau = page.tableaux[int(repere.group(1))]
                tampon.extend(tableau_en_texte(tableau).split("\n"))
                etat["tableau"] = True
                continue
            if TITRE.match(ligne) or (AVIS.match(ligne) and len(tampon) > 3):
                vider()  # un nouvel article (ou un nouvel avis) commence
                titre = _titre_court(ligne) if TITRE.match(ligne) else "Avis d'appel d'offres"
                tampon = []
                etat.update(section=titre, page=page.numero, tableau=False)
            tampon.append(ligne)
    vider()
    return morceaux
