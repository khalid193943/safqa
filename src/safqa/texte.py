"""Petits outils sur le texte, utilisés partout dans le projet.

- normaliser()      : met le texte sous une forme stable pour chercher (accents, arabe…)
- detecter_langue() : 'fr', 'ar' ou 'fr+ar'
- forme_recherche() : le texte rangé pour la recherche par mots (arabe sans « ال »…)
- mots_cles()       : les mots importants d'une question (sans « le », « de », « في »…)
- lire_montant()    : transforme « 1 200 000,00 » ou « 24.000,00 » en nombre
"""

import re
import unicodedata

# Voyelles courtes arabes (tashkeel) et tatweel « ـ » : on les enlève pour comparer
_TASHKEEL = re.compile(r"[ً-ْٰ]")
_TATWEEL = "ـ"
_CHIFFRES_ARABES = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

MOTS_VIDES = {
    # français
    "le",
    "la",
    "les",
    "un",
    "une",
    "des",
    "de",
    "du",
    "d",
    "l",
    "et",
    "ou",
    "en",
    "au",
    "aux",
    "a",
    "pour",
    "par",
    "sur",
    "dans",
    "avec",
    "est",
    "sont",
    "quel",
    "quelle",
    "quels",
    "quelles",
    "que",
    "qui",
    "quoi",
    "ce",
    "cette",
    "ces",
    "il",
    "elle",
    "on",
    "faut",
    "fait",
    "y",
    "se",
    "sa",
    "son",
    "ses",
    "leur",
    "leurs",
    "comment",
    "combien",
    "dont",
    "ne",
    "pas",
    "plus",
    "moins",
    "tout",
    "tous",
    "doit",
    "peut",
    "lors",
    # arabe (après normalisation)
    "في",
    "من",
    "الى",
    "على",
    "عن",
    "ما",
    "هو",
    "هي",
    "هل",
    "التي",
    "الذي",
    "ان",
    "او",
    "مع",
    "هذا",
    "هذه",
    "ذلك",
    "كم",
    "كيف",
    "متى",
    "اين",
}


def enlever_accents_latins(texte: str) -> str:
    """« résiliation » → « resiliation ». Ne touche pas aux lettres arabes."""
    decompose = unicodedata.normalize("NFKD", texte)
    sans = "".join(c for c in decompose if not (unicodedata.combining(c) and ord(c) < 0x0600))
    return unicodedata.normalize("NFC", sans)


def normaliser_arabe(texte: str) -> str:
    """Rend l'arabe plus facile à comparer (à appliquer aux documents ET aux questions)."""
    texte = unicodedata.normalize("NFKC", texte)  # formes de présentation → lettres de base
    texte = _TASHKEEL.sub("", texte)
    texte = texte.replace(_TATWEEL, "")
    texte = re.sub("[إأآٱ]", "ا", texte)  # toutes les formes d'alif → ا
    texte = texte.replace("ؤ", "و").replace("ئ", "ي")  # hamza sur waw / ya
    texte = texte.replace("ى", "ي")  # alif maqsura → ya
    texte = texte.replace("ة", "ه")  # ta marbuta → ha
    return texte


def normaliser(texte: str) -> str:
    """Forme « de recherche » : minuscules, sans accents, arabe normalisé, chiffres latins."""
    texte = texte.translate(_CHIFFRES_ARABES)
    texte = normaliser_arabe(texte)
    texte = enlever_accents_latins(texte).lower()
    texte = texte.replace("’", "'")
    return re.sub(r"\s+", " ", texte).strip()


def detecter_langue(texte: str) -> str:
    """Compte les lettres arabes et latines pour deviner la langue."""
    arabes = len(re.findall(r"[؀-ۿ]", texte))
    latines = len(re.findall(r"[A-Za-zÀ-ÿ]", texte))
    total = arabes + latines
    if total == 0:
        return "inconnue"
    part_arabe = arabes / total
    if part_arabe > 0.8:
        return "ar"
    if part_arabe < 0.2:
        return "fr"
    return "fr+ar"


PREFIXES_AR = ("وال", "بال", "كال", "فال", "لل", "ال")


def racine_legere(mot: str) -> str:
    """« Racinisation légère » de l'arabe : on enlève l'article et ses préfixes collés.

    « الضمان », « للضمان », « بالضمان » → « ضمان ». Sans ça, la recherche par mots
    ne ferait pas le lien entre ces formes.
    """
    if "\u0600" <= mot[:1] <= "\u06ff":
        for prefixe in PREFIXES_AR:
            if mot.startswith(prefixe) and len(mot) - len(prefixe) >= 3:
                return mot[len(prefixe) :]
    return mot


def jetons(texte: str) -> list[str]:
    """Découpe en mots normalisés (c'est l'unité de la recherche par mots)."""
    return [racine_legere(m) for m in re.findall(r"\w+", normaliser(texte))]


def forme_recherche(texte: str) -> str:
    """Le texte tel qu'on le range pour la recherche plein texte."""
    return " ".join(jetons(texte))


def mots_cles(texte: str) -> list[str]:
    """Les mots utiles d'un texte, sans les mots vides ni les doublons."""
    vus: list[str] = []
    for mot in jetons(texte):
        if len(mot) > 1 and mot not in MOTS_VIDES and mot not in vus:
            vus.append(mot)
    return vus


def proches(a: str, b: str) -> bool:
    """Deux mots « proches » : identiques, ou même début de 5 lettres ou plus.

    « caution » ≈ « cautionnement », « pièce » ≈ « pièces ». C'est une racinisation très
    simple, suffisante pour compter les mots communs entre une question et un texte.
    """
    if a == b:
        return True
    n = min(len(a), len(b))
    return n >= 5 and a[:5] == b[:5] and (a.startswith(b) or b.startswith(a) or n >= 7)


def nb_mots_communs(question: list[str], texte: set[str]) -> int:
    """Combien de mots de la question ont un mot proche dans le texte."""
    return sum(any(proches(m, t) for t in texte) for m in question)


def lire_montant(brut: str) -> float | None:
    """Transforme un montant écrit à la marocaine en nombre.

    « 24 000,00 » → 24000.0 ; « 24.000,00 » → 24000.0 ; « 1 200 000 » → 1200000.0
    """
    s = brut.translate(_CHIFFRES_ARABES)
    s = re.sub(r"[\s  ]", "", s).strip(".,")
    if not s or not re.fullmatch(r"[\d.,]+", s):
        return None
    if "," in s and "." in s:  # « 24.000,00 » : le point sépare les milliers
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:  # « 24000,00 » ou « 24,000 »
        entier, _, dec = s.rpartition(",")
        s = f"{entier.replace(',', '')}.{dec}" if len(dec) <= 2 else s.replace(",", "")
    elif s.count(".") > 1 or re.fullmatch(r"\d{1,3}\.\d{3}", s):  # « 1.200.000 » ou « 24.000 »
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return None
