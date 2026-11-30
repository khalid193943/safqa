"""Extraction : transformer un dossier de 20 pages en une fiche courte et vérifiable.

Deux méthodes, qu'on compare dans l'évaluation :

1. « regles »  : des expressions régulières (regex) écrites à la main, en français et en
   arabe. Gratuit, rapide, prévisible… mais fragile si la formulation change.
2. « llm »     : on donne le texte au LLM avec un schéma Pydantic à remplir (sortie
   structurée). Plus souple, mais il peut se tromper.

Quand le LLM est disponible, on fait les DEUX et on compare les champs chiffrés : si le
LLM et les règles ne trouvent pas la même caution, on ajoute une alerte « à vérifier ».
Chaque valeur garde sa « preuve » : la phrase du document d'où elle vient.
"""

import json
import re

from pydantic import BaseModel, Field

from safqa.fournisseurs import Fournisseur, extraire_json
from safqa.ingestion.decoupage import TITRE, nettoyer
from safqa.ingestion.pdf import Page
from safqa.texte import lire_montant, normaliser


class Preuve(BaseModel):
    champ: str
    extrait: str = Field(description="La phrase exacte du document qui justifie la valeur")
    page: int | None = None


class FicheAppelOffres(BaseModel):
    numero_ao: str | None = Field(None, description="Numéro, ex. 01/2026/AFDN")
    objet: str | None = Field(None, description="Ce qui est acheté, en une phrase")
    maitre_ouvrage: str | None = Field(None, description="L'organisme acheteur")
    date_limite: str | None = Field(
        None, description="Date et heure d'ouverture des plis, format AAAA-MM-JJTHH:MM"
    )
    caution_provisoire_mad: float | None = Field(None, description="En dirhams")
    estimation_mad: float | None = Field(None, description="Estimation du maître d'ouvrage, MAD")
    visite_des_lieux: str | None = Field(None, description="Format AAAA-MM-JJTHH:MM si prévue")
    pieces_administratives: list[str] = Field(default_factory=list)
    preuves: list[Preuve] = Field(default_factory=list)
    alertes: list[str] = Field(default_factory=list)
    methode: str = "regles"


# ---------------------------------------------------------------------------
# 1. Extraction par règles
# ---------------------------------------------------------------------------

IC = re.IGNORECASE  # majuscules = minuscules
ICS = re.IGNORECASE | re.DOTALL  # et « . » accepte aussi les retours à la ligne
NOMBRE = r"(\d[\d\s.,  ]*\d)"

REGLES_FR = {
    "numero_ao": re.compile(
        r"appel\s+d.offres\s+(?:ouvert\s+)?(?:national\s+|international\s+)?n[°o]\s*:?\s*"
        r"(\d+\s*/\s*\d{4}(?:\s*/\s*[\w.\-]+)?)",
        IC,
    ),
    "date_limite": re.compile(
        r"le\s+(\d{1,2})\s*/\s*(\d{1,2})\s*/\s*(\d{4})\s+à\s+(\d{1,2})\s*(?:h|heures?)"
        r"(?:\s*(\d{2}))?\s*,?\s*il\s+sera\s+procédé",
        IC,
    ),
    "date_limite_2": re.compile(
        r"date\s+limite[^\d]{0,60}(\d{1,2})/(\d{1,2})/(\d{4})\s*(?:à\s*)?(\d{1,2})\s*[hH:]"
        r"\s*(\d{2})?",
        IC,
    ),
    "caution_provisoire_mad": re.compile(
        rf"cautionnement\s+provisoire\s+est\s+fix[ée]+\s+à\s*:?\s*{NOMBRE}\s*"
        r"(?:dh|dhs|dirhams?|mad)\b",
        ICS,
    ),
    "estimation_mad": re.compile(
        rf"estimation\s+des\s+co[uû]ts.{{0,140}}?fix[ée]+\s+à\s*(?:la\s+somme\s+de\s*)?:?\s*"
        rf"{NOMBRE}\s*(?:dh|dhs|dirhams?|mad)\b",
        ICS,
    ),
    "maitre_ouvrage": re.compile(
        r"ma[iî]tre\s+d.ouvrage\s+est\s+(?!fix)(?:l[ae]\s+|l.|le\s+)?(.+?)(?:\s*\(|,|\.|\n)", IC
    ),
    "maitre_ouvrage_2": re.compile(
        r"dans\s+les\s+bureaux\s+d[eu]\s+(?:la\s+|l.|le\s+)?(.+?)(?:,|\s+sis|\s+à\s+l.ouv)", ICS
    ),
    # L'objet peut être coupé par une ligne vide (fréquent après OCR) : on s'arrête au point
    "objet": re.compile(r"(?:offres?\s+des\s+prix\s+)?pour\s*:\s*(.{3,300}?)(?:\.\s|\.$)", ICS),
    "visite_des_lieux": re.compile(
        r"visite\s+des\s+lieux\s+est\s+prévue\s+le\s+(\d{1,2})/(\d{1,2})/(\d{4})\s+à\s+"
        r"(\d{1,2})\s*(?:h|heures?)(?:\s*(\d{2}))?",
        IC,
    ),
}

# En arabe on accepte les confusions fréquentes de l'OCR : ض/ص, د/ذ, ؤ/و
REGLES_AR = {
    "numero_ao": re.compile(r"رقم\s*:?\s*(\d+\s*/\s*\d{4}(?:\s*/\s*[\w؀-ۿ.]+)?)"),
    "date_limite": re.compile(
        r"يوم\s*(\d{1,2})\s*/\s*(\d{1,2})\s*/\s*(\d{4})[^\d\n]{0,60}?(\d{1,2}):(\d{2})"
    ),
    "caution_provisoire_mad": re.compile(
        rf"الم[ؤو]قت[^\d\n]{{0,30}}{NOMBRE.replace(r'\s', ' ')}[^\d\n]{{0,8}}[دذ]رهم"
    ),
    "estimation_mad": re.compile(
        rf"تقدير[^\d\n]{{0,80}}{NOMBRE.replace(r'\s', ' ')}[^\d\n]{{0,8}}[دذ]رهم"
    ),
    "maitre_ouvrage": re.compile(r"صاحب\s+المشروع\s+هو\s+(.+?)(?:،|\.|\n)"),
    "objet": re.compile(r"من\s*أجل\s*:?\s*(.+?)(?:\.|\n\n|$)", re.DOTALL),
    "visite_des_lieux": re.compile(
        r"زيارة[^\n]{0,30}يوم\s*(\d{1,2})/(\d{1,2})/(\d{4})[^\d\n]{0,40}?(\d{1,2}):(\d{2})"
    ),
}

ENTETE_PIECES = re.compile(
    r"pi[eè]ces\s+justificatives|dossier\s+administratif|الوثائق\s+المثبتة", IC
)
FIN_PIECES = re.compile(r"dossier\s+technique", IC)
# Puces et bruits d'OCR en début/fin de ligne : « • », « - », « + », « _ », « ٠ », « j »…
PUCE = re.compile(r"^[\s•\-–*·“\"«٠°_+]+|[\s;.:,+]+$|\s+[a-zA-Z]$")


def _date_iso(g: tuple) -> str:
    jour, mois, annee, heure = int(g[0]), int(g[1]), int(g[2]), int(g[3])
    minutes = int(g[4]) if len(g) > 4 and g[4] else 0
    return f"{annee:04d}-{mois:02d}-{jour:02d}T{heure:02d}:{minutes:02d}"


def _phrase(texte: str, m: re.Match) -> str:
    """La phrase autour de la correspondance, pour la garder comme preuve."""
    debut = max(texte.rfind("\n", 0, m.start()), 0)
    fin = texte.find("\n", m.end())
    return re.sub(r"\s+", " ", texte[debut : fin if fin > 0 else None]).strip()[:300]


def _pieces(texte: str) -> list[str]:
    """Liste des pièces : les lignes qui suivent « Pièces justificatives » jusqu'à l'article
    suivant (ou « Dossier technique »)."""
    lignes = texte.split("\n")
    for i, ligne in enumerate(lignes):
        if ENTETE_PIECES.search(ligne):
            pieces = []
            for suite in lignes[i + 1 :]:
                if TITRE.match(suite) or FIN_PIECES.search(suite):
                    break
                propre = PUCE.sub("", suite).strip()
                if len(propre) > 8 and not ENTETE_PIECES.search(propre):
                    pieces.append(propre)
            if pieces:
                return pieces
    return []


def extraire_par_regles(pages: list[Page]) -> FicheAppelOffres:
    fiche = FicheAppelOffres(methode="regles")
    textes = [(p.numero, nettoyer(p.texte)) for p in pages]

    def chercher(champ: str, regex: re.Pattern, verifier=None) -> None:
        if getattr(fiche, champ.removesuffix("_2")) not in (None, []):
            return  # déjà trouvé par une règle précédente
        for numero, texte in textes:
            for m in regex.finditer(texte):
                if verifier and not verifier(texte, m):
                    continue
                cle = champ.removesuffix("_2")
                if cle in ("date_limite", "visite_des_lieux"):
                    valeur = _date_iso(m.groups())
                elif cle.endswith("_mad"):
                    valeur = lire_montant(m.group(1))
                else:
                    valeur = re.sub(r"\s+", " ", m.group(1)).strip(" :.)(")
                if valeur in (None, ""):
                    continue
                setattr(fiche, cle, valeur)
                fiche.preuves.append(Preuve(champ=cle, extrait=_phrase(texte, m), page=numero))
                return

    def ouverture_des_plis(texte: str, m: re.Match) -> bool:
        # En arabe, la bonne date est celle suivie de « فتح الأظرفة » (ouverture des plis)
        return "اظرف" in normaliser(texte[m.end() : m.end() + 250])

    for champ, regex in REGLES_FR.items():
        chercher(champ, regex)
    for champ, regex in REGLES_AR.items():
        chercher(champ, regex, ouverture_des_plis if champ == "date_limite" else None)

    if not fiche.maitre_ouvrage and textes:
        # Dernier recours : l'organisme est souvent écrit juste sous « ROYAUME DU MAROC »
        lignes = [x.strip() for x in textes[0][1].split("\n") if x.strip()]
        for i, ligne in enumerate(lignes[:-1]):
            if re.search(r"royaume\s+du\s+maroc|المملكة\s+المغربية", ligne, IC):
                fiche.maitre_ouvrage = lignes[i + 1].strip("()")
                fiche.preuves.append(
                    Preuve(champ="maitre_ouvrage", extrait=lignes[i + 1], page=textes[0][0])
                )
                break

    for champ in ("caution_provisoire_mad", "estimation_mad"):
        valeur = getattr(fiche, champ)
        if valeur is not None and round(valeur) != valeur:
            # Une caution « 12 000,08 DH » est presque toujours une erreur d'OCR
            montant = f"{valeur:,.2f}".replace(",", " ").replace(".", ",")  # 12 000,08
            fiche.alertes.append(
                f"{LIBELLES[champ]} lue : {montant} DH. Centimes inhabituels, erreur "
                "d'OCR possible : à vérifier dans le document."
            )

    for numero, texte in textes:
        pieces = _pieces(texte)
        if pieces:
            fiche.pieces_administratives = pieces
            fiche.preuves.append(
                Preuve(
                    champ="pieces_administratives", extrait=" ; ".join(pieces)[:300], page=numero
                )
            )
            break
    return fiche


# ---------------------------------------------------------------------------
# 2. Extraction par LLM (sortie structurée)
# ---------------------------------------------------------------------------

PROMPT_EXTRACTION = """Tu lis un dossier d'appel d'offres public marocain (français et/ou arabe).
Remplis la fiche demandée avec les informations du document UNIQUEMENT.
Règles :
- Si une information n'est pas dans le document, mets null (ou une liste vide). N'invente rien.
- date_limite = date et heure de la séance d'ouverture des plis, au format AAAA-MM-JJTHH:MM.
- Les montants sont en dirhams, en nombre (ex. 24000.0 pour « 24 000,00 DH »).
- pieces_administratives : la liste des pièces du dossier administratif, une par ligne.
- Pour chaque champ rempli, ajoute une preuve : le champ, la phrase exacte du document, la page.
- Recopie les textes dans la langue du document.

Document (les pages sont séparées par « === Page N === ») :
{document}
"""

CHAMPS_CHIFFRES = ["date_limite", "caution_provisoire_mad", "estimation_mad"]
LIBELLES = {
    "date_limite": "Date limite",
    "caution_provisoire_mad": "Caution provisoire",
    "estimation_mad": "Estimation",
}


def extraire_par_llm(pages: list[Page], fournisseur: Fournisseur) -> FicheAppelOffres:
    document = "\n".join(f"=== Page {p.numero} ===\n{nettoyer(p.texte)}" for p in pages)
    brut = fournisseur.generer(
        PROMPT_EXTRACTION.format(document=document[:60000]), schema=FicheAppelOffres
    )
    fiche = FicheAppelOffres.model_validate(json.loads(extraire_json(brut)))
    fiche.methode = "llm"
    fiche.alertes = []
    return fiche


def comparer(llm: FicheAppelOffres, regles: FicheAppelOffres) -> list[str]:
    """Contrôle croisé : signale les champs chiffrés où les deux méthodes ne sont pas d'accord."""
    alertes = []
    for champ in CHAMPS_CHIFFRES:
        a, b = getattr(llm, champ), getattr(regles, champ)
        if a is not None and b is not None and a != b:
            alertes.append(
                f"{LIBELLES[champ]} : le LLM lit « {a} », les règles lisent « {b} ». À vérifier."
            )
    return alertes


def extraire_fiche(pages: list[Page], fournisseur: Fournisseur) -> FicheAppelOffres:
    """Point d'entrée : utilise le LLM s'il est disponible, sinon les règles."""
    regles = extraire_par_regles(pages)
    if not fournisseur.peut_generer:
        return regles
    try:
        llm = extraire_par_llm(pages, fournisseur)
    except Exception as e:  # LLM indisponible ou réponse invalide : on garde les règles
        regles.alertes.append(f"Extraction LLM impossible ({type(e).__name__}), règles utilisées.")
        return regles
    llm.alertes = comparer(llm, regles)
    return llm
