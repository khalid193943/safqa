"""L'agent « checklist » : préparer la liste de ce qu'il faut faire pour candidater.

Exemple de demande : « agence web à Casablanca, sites et applications ».
L'agent doit : trouver les appels d'offres qui correspondent, lire leur fiche, calculer
les jours restants, puis rendre une checklist (dates, caution, pièces à préparer).

Un agent = une boucle :
    1. le LLM choisit un outil et ses arguments (ou décide qu'il a fini)
    2. NOTRE code exécute l'outil (le LLM n'exécute jamais rien lui-même)
    3. le résultat est ajouté à l'historique, et on recommence (6 tours maximum)

Le LLM répond avec un petit JSON validé par Pydantic (classe Decision). C'est plus simple
à comprendre et à tester que l'appel d'outils natif des API, et ça marche avec tous les LLM.

Sans LLM, l'agent suit un plan fixe (chercher → lire les fiches → compter les jours).
Chaque étape est enregistrée dans « etapes » : on peut toujours voir ce que l'agent a fait.
"""

import json
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal

import psycopg
from pydantic import BaseModel

from safqa.fournisseurs import Fournisseur, extraire_json
from safqa.recherche import rechercher

MAX_TOURS = 6


# --------------------------- les outils ---------------------------------------


def outil_chercher_appels_offres(conn, fournisseur, espace, besoin: str, nb: int = 3) -> list:
    """Les appels d'offres (dossiers) les plus proches d'un besoin, sans doublon."""
    vus, dossiers = set(), []
    for r in rechercher(conn, fournisseur, besoin, espace, k=12):
        if r.dossier_id in vus:
            continue
        vus.add(r.dossier_id)
        fiche = outil_lire_fiche(conn, espace, r.dossier_id)
        dossiers.append(
            {
                "dossier_id": r.dossier_id,
                "fichier": r.nom_fichier,
                "objet": fiche.get("objet"),
                "date_limite": fiche.get("date_limite"),
            }
        )
        if len(dossiers) == nb:
            break
    return dossiers


def outil_lire_fiche(conn, espace, dossier_id: int) -> dict:
    """La fiche extraite d'un dossier (caution, date limite, pièces…)."""
    ligne = conn.execute(
        "SELECT nom_fichier, fiche FROM dossiers WHERE id = %s AND statut = 'ok' "
        "AND espace_id = ANY(%s)",
        (dossier_id, ["public", espace]),
    ).fetchone()
    if not ligne:
        return {"erreur": f"Dossier {dossier_id} introuvable."}
    fiche = dict(ligne["fiche"] or {})
    fiche.pop("preuves", None)  # inutile pour l'agent, et ça allonge le prompt
    return {"fichier": ligne["nom_fichier"], **fiche}


def outil_jours_restants(date_iso: str, aujourd_hui: date | None = None) -> int | None:
    """Nombre de jours entre aujourd'hui et une date AAAA-MM-JJ…"""
    try:
        cible = datetime.fromisoformat(date_iso).date()
    except (TypeError, ValueError):
        return None
    return (cible - (aujourd_hui or date.today())).days


DESCRIPTION_OUTILS = """
- chercher_appels_offres(besoin: str) : trouve les 3 appels d'offres les plus proches du besoin.
- lire_fiche(dossier_id: int) : la fiche d'un appel d'offres (date limite, caution, pièces…).
- jours_restants(date_iso: str) : nombre de jours avant une date AAAA-MM-JJTHH:MM.
"""


# --------------------------- la boucle ----------------------------------------


class Decision(BaseModel):
    action: Literal["outil", "fin"]
    outil: str | None = None
    arguments_json: str | None = None  # ex. '{"dossier_id": 3}'
    reponse_finale: str | None = None


PROMPT_AGENT = """Tu es un assistant qui prépare les candidatures d'une entreprise marocaine
aux appels d'offres publics.

Profil et besoin de l'entreprise : {profil}
Date du jour : {aujourd_hui}

Outils disponibles :{outils}
Historique des étapes déjà faites (JSON) :
{historique}

Décide de la prochaine action :
- action "outil" : donne "outil" et "arguments_json".
- action "fin" : donne "reponse_finale", une checklist en Markdown, en français : pour chaque
  appel d'offres retenu, l'objet, la date limite et les jours restants, la caution, la visite
  des lieux s'il y en a une, et les pièces à préparer sous forme de cases « - [ ] ».
  N'utilise QUE les informations de l'historique.
"""


@dataclass
class ResultatAgent:
    checklist: str
    etapes: list[dict] = field(default_factory=list)
    mode: str = "llm"


def _montant(v) -> str:
    return f"{v:,.0f} DH".replace(",", " ") if isinstance(v, int | float) else "non trouvée"


def _date_lisible(iso: str | None) -> str:
    if not iso:
        return "non trouvée"
    d = datetime.fromisoformat(iso)
    return d.strftime("%d/%m/%Y à %H:%M")


def rediger_checklist(profil: str, fiches: list[dict], aujourd_hui: date) -> str:
    """Met en forme la checklist (utilisé sans LLM, et en secours si le LLM échoue)."""
    if not fiches:
        return f"Aucun appel d'offres ne correspond à « {profil} » dans les dossiers disponibles."
    blocs = [f"## Appels d'offres pour : « {profil} »"]
    for i, f in enumerate(fiches, start=1):
        jours = outil_jours_restants(f.get("date_limite"), aujourd_hui)
        delai = (
            ""
            if jours is None
            else (f" → **dans {jours} jours**" if jours >= 0 else " → **délai dépassé**")
        )
        lignes = [
            f"### {i}. {f.get('objet') or f['fichier']}",
            f"- Acheteur : {f.get('maitre_ouvrage') or 'non trouvé'}",
            f"- Numéro : {f.get('numero_ao') or '—'} · Fichier : {f['fichier']}",
            f"- Date limite (ouverture des plis) : {_date_lisible(f.get('date_limite'))}{delai}",
            f"- Caution provisoire : {_montant(f.get('caution_provisoire_mad'))}"
            f" · Estimation : {_montant(f.get('estimation_mad'))}",
        ]
        if f.get("visite_des_lieux"):
            lignes.append(f"- Visite des lieux : {_date_lisible(f['visite_des_lieux'])}")
        lignes.append("\nPièces à préparer :")
        lignes += [f"- [ ] {p}" for p in f.get("pieces_administratives") or []] or [
            "- [ ] (liste non trouvée : lire le règlement de consultation)"
        ]
        lignes += [f"\n> À vérifier : {a}" for a in f.get("alertes") or []]
        blocs.append("\n".join(lignes))
    blocs.append("_Vérifiez toujours les dates et montants dans le dossier officiel._")
    return "\n\n".join(blocs)


def _plan_fixe(conn, fournisseur, espace, profil, aujourd_hui) -> ResultatAgent:
    etapes = []
    trouves = outil_chercher_appels_offres(conn, fournisseur, espace, profil)
    etapes.append(
        {"outil": "chercher_appels_offres", "arguments": {"besoin": profil}, "resultat": trouves}
    )
    fiches = []
    for t in trouves:
        fiche = outil_lire_fiche(conn, espace, t["dossier_id"])
        etapes.append(
            {
                "outil": "lire_fiche",
                "arguments": {"dossier_id": t["dossier_id"]},
                "resultat": {k: fiche.get(k) for k in ("objet", "date_limite")},
            }
        )
        fiches.append(fiche)
    return ResultatAgent(rediger_checklist(profil, fiches, aujourd_hui), etapes, "plan_fixe")


def preparer_checklist(
    conn: psycopg.Connection,
    fournisseur: Fournisseur,
    profil: str,
    espace: str = "public",
    aujourd_hui: date | None = None,
) -> ResultatAgent:
    aujourd_hui = aujourd_hui or date.today()
    if not fournisseur.peut_generer:
        return _plan_fixe(conn, fournisseur, espace, profil, aujourd_hui)

    outils = {
        "chercher_appels_offres": lambda besoin: outil_chercher_appels_offres(
            conn, fournisseur, espace, besoin
        ),
        "lire_fiche": lambda dossier_id: outil_lire_fiche(conn, espace, int(dossier_id)),
        "jours_restants": lambda date_iso: outil_jours_restants(date_iso, aujourd_hui),
    }
    etapes: list[dict] = []
    for _ in range(MAX_TOURS):
        prompt = PROMPT_AGENT.format(
            profil=profil,
            aujourd_hui=aujourd_hui.isoformat(),
            outils=DESCRIPTION_OUTILS,
            historique=json.dumps(etapes, ensure_ascii=False, default=str)[:20000],
        )
        try:
            decision = Decision.model_validate_json(
                extraire_json(fournisseur.generer(prompt, schema=Decision))
            )
        except Exception as e:  # réponse illisible : on passe au plan fixe
            etapes.append({"erreur": f"Décision illisible ({type(e).__name__})"})
            break
        if decision.action == "fin" and decision.reponse_finale:
            return ResultatAgent(decision.reponse_finale, etapes, "llm")
        if decision.outil not in outils:
            etapes.append({"erreur": f"Outil inconnu : {decision.outil}"})
            continue
        arguments: dict = {}
        try:
            arguments = json.loads(decision.arguments_json or "{}")
            resultat = outils[decision.outil](**arguments)
        except Exception as e:  # mauvais arguments : on le dit au LLM au tour suivant
            resultat = {"erreur": f"{type(e).__name__}: {e}"}
        etapes.append({"outil": decision.outil, "arguments": arguments, "resultat": resultat})

    # 6 tours sans conclusion, ou réponse illisible : on termine avec le plan fixe
    secours = _plan_fixe(conn, fournisseur, espace, profil, aujourd_hui)
    secours.etapes = etapes + secours.etapes
    secours.mode = "plan_fixe_secours"
    return secours
