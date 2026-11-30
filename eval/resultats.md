# Résultats de l'évaluation de Safqa

Date : 2026-11-30 09:26 · Fournisseur : `hors_ligne` · Données : 5 dossiers fictifs (`data/exemples`)

## 1. Extraction des fiches

| Méthode | Précision (tous champs) |
| --- | --- |
| regles | 97% |

| Fichier | numero_ao | date_limite | caution_provisoire_mad | estimation_mad | maitre_ouvrage | objet | pieces |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AO_01-2026_site-web_FR.pdf | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| AO_02-2026_maintenance-informatique_SCAN.pdf | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| AO_03-2026_amenagement_AR.pdf | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| AO_04-2026_fournitures-informatiques_FR-AR.pdf | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| AO_05-2026_nettoyage_AR_SCAN.pdf | ✅ | ✅ | ❌ | ✅ | ✅ | ✅ | ✅ |

(tableau ci-dessus : méthode « regles »)

## 2. Recherche et réponses

| Groupe de questions | Questions | Rappel@5 | MRR | Bonnes réponses |
| --- | --- | --- | --- | --- |
| fr | 10 | 100% | 0.725 | 60% |
| ar | 5 | 100% | 0.867 | 80% |
| fr→ar | 1 | 0% | 0.0 | 0% |
| hors_sujet | 2 | — | — | 100% |

Rappel@5 : le bon passage est dans les 5 premiers résultats. MRR : 1 si le bon passage est 1er, 0,5 s'il est 2e… Hors sujet : une bonne réponse est un refus.
