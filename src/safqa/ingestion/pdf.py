"""Étape 1 du pipeline : lire un PDF page par page.

Pour chaque page on obtient :
- le texte (directement si le PDF contient du texte, par OCR si c'est un scan),
- les tableaux (avec pdfplumber) ; dans le texte, un repère [[TABLEAU n]] marque leur place,
- un indicateur « ocr » pour savoir d'où vient le texte.

Trois pièges réels sont gérés ici :
1. Les PDF scannés n'ont pas de texte : on fait de l'OCR avec Tesseract (arabe + français).
2. Dans beaucoup de PDF arabes (exportés depuis Word ou LibreOffice), la ligature « لا »
   ressort à l'envers : « إعلان » devient « إعالن ». On la répare grâce à la position des
   lettres : dans ce cas, l'alif a une largeur nulle.
3. Certaines polices ajoutent des lettres arabes « fantômes » de largeur nulle (« زييارة »)
   ou un faux espace au milieu d'un mot (« التنف يذ »). On les enlève.
"""

from dataclasses import dataclass, field
from pathlib import Path

import pdfplumber
import pymupdf
import pytesseract
from PIL import Image

from safqa.config import reglages
from safqa.texte import detecter_langue

SEUIL_SCAN = 40  # moins de 40 caractères de texte sur une page = sans doute un scan
ALIFS = "اأإآ"


@dataclass
class Page:
    numero: int  # numéro de page, à partir de 1
    texte: str
    ocr: bool = False
    tableaux: list[list[list[str]]] = field(default_factory=list)


def _est_arabe(texte: str) -> bool:
    arabes = sum("؀" <= c <= "ۿ" for c in texte)
    return arabes > len(texte.strip()) * 0.3


def _largeur(c: dict) -> float:
    return c["bbox"][2] - c["bbox"][0]


def _lettres_reparees(lettres: list[dict]) -> str:
    """Applique les réparations 2 et 3 décrites en haut du fichier."""
    sortie: list[str] = []
    i = 0
    while i < len(lettres):
        c = lettres[i]
        suivant = lettres[i + 1] if i + 1 < len(lettres) else None
        if c["c"] in ALIFS and suivant and suivant["c"] == "ل" and _largeur(c) < 0.5:
            sortie += ["ل", c["c"]]  # ligature inversée → on remet « لا »
            i += 2
            continue
        if _largeur(c) < 0.5 and "\u0600" <= c["c"] <= "\u06ff":
            if sortie and sortie[-1] == c["c"]:
                i += 1  # lettre arabe fantôme en double : on l'ignore
                continue
            if sortie and sortie[-1] == " ":
                sortie.pop()  # faux espace placé avant une lettre arabe collée
        sortie.append(c["c"])
        i += 1
    return "".join(sortie)


def _dans_zone(bbox, zones) -> bool:
    """Vrai si le centre de bbox tombe dans une des zones (ex. un tableau)."""
    cx, cy = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
    return any(z[0] <= cx <= z[2] and z[1] <= cy <= z[3] for z in zones)


def _texte_page(page: pymupdf.Page, zones_tableaux=()) -> str:
    """Reconstruit le texte d'une page, ligne par ligne, dans l'ordre de lecture.

    Le texte qui se trouve dans un tableau n'est pas lu ici : à la place, on écrit un
    repère « [[TABLEAU 0]] » à l'endroit du tableau (le découpage le remplacera).
    """
    rangees: dict[int, list[tuple[float, float, str]]] = {}
    for bloc in page.get_text("rawdict")["blocks"]:
        if bloc.get("type") != 0:  # 0 = bloc de texte (1 = image)
            continue
        for ligne in bloc["lines"]:
            if _dans_zone(ligne["bbox"], zones_tableaux):
                continue  # ce texte appartient à un tableau, traité à part
            texte = _lettres_reparees([c for s in ligne["spans"] for c in s["chars"]])
            if texte.strip():
                x0, _, x1, y1 = ligne["bbox"]
                # On regroupe les « lignes » PyMuPDF qui sont à la même hauteur sur la page
                rangees.setdefault(round(y1), []).append((x0, x1, texte))

    lignes: list[tuple[float, str]] = []
    for y, elements in rangees.items():
        arabe = _est_arabe("".join(t for _, _, t in elements))
        # Arabe : on lit de droite à gauche ; sinon de gauche à droite
        elements.sort(key=lambda e: e[0], reverse=arabe)
        ligne_txt = ""
        for j, (x0, x1, t) in enumerate(elements):
            if j:
                precedent = elements[j - 1]
                ecart = (precedent[0] - x1) if arabe else (x0 - precedent[1])
                ligne_txt += "" if ecart < 1.0 else " "  # morceaux collés = même mot
            ligne_txt += t if not j else t.strip()
        lignes.append((y, ligne_txt.strip()))
    for k, zone in enumerate(zones_tableaux):
        lignes.append((zone[1], f"[[TABLEAU {k}]]"))  # zone[1] = haut du tableau
    lignes.sort(key=lambda e: e[0])  # de haut en bas
    return "\n".join(t for _, t in lignes)


def ocr_page(page: pymupdf.Page, langues: str) -> str:
    """Photographie la page en 300 dpi et lit le texte avec Tesseract.

    1er passage avec toutes les langues (« ara+fra »). Si la page est presque toute dans
    une seule langue, on refait un passage avec cette langue seule : sinon Tesseract
    « voit » parfois de l'arabe dans une puce française (« ٠ » au lieu de « • »).
    """
    pix = page.get_pixmap(dpi=300, colorspace=pymupdf.csGRAY)
    image = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    # --psm 4 : « une colonne de texte de tailles variables », adapté aux avis d'appel d'offres
    texte = pytesseract.image_to_string(image, lang=langues, config="--psm 4")
    langue = detecter_langue(texte)
    seule = {"fr": "fra", "ar": "ara"}.get(langue)
    if seule and seule in langues and seule != langues:
        texte = pytesseract.image_to_string(image, lang=seule, config="--psm 4")
    return texte


def _tableaux(page_plumber) -> tuple[list[list[list[str]]], list[tuple]]:
    """Renvoie les tableaux de la page et leurs zones (pour ne pas lire leur texte deux fois)."""
    tableaux, zones = [], []
    for t in page_plumber.find_tables():
        lignes = [
            [(cellule or "").replace("\n", " ").strip() for cellule in ligne]
            for ligne in t.extract()
        ]
        if len(lignes) >= 2:  # un vrai tableau a au moins un en-tête et une ligne
            tableaux.append(lignes)
            zones.append(t.bbox)
    return tableaux, zones


def lire_pdf(chemin: str | Path, langues_ocr: str | None = None) -> list[Page]:
    """Lit tout le PDF et renvoie la liste des pages."""
    langues_ocr = langues_ocr or reglages().langues_ocr
    pages: list[Page] = []
    with pymupdf.open(chemin) as doc, pdfplumber.open(chemin) as plumb:
        for i, page in enumerate(doc):
            tableaux, zones = _tableaux(plumb.pages[i])
            texte = _texte_page(page, zones)
            ocr = False
            if len(texte.strip()) < SEUIL_SCAN and not tableaux:  # page sans texte : un scan
                # (dans un scan, les tableaux sont lus par l'OCR comme du texte simple)
                texte = ocr_page(page, langues_ocr)
                ocr = True
            pages.append(Page(numero=i + 1, texte=texte, ocr=ocr, tableaux=tableaux))
    return pages
