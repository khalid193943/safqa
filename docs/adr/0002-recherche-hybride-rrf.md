# ADR-0002 : recherche hybride (sens + mots) fusionnée par RRF

- Date : 2026-11-30
- Statut : accepté

## Contexte
Les questions mélangent deux besoins :
- du **sens** : « quelle garantie dois-je déposer ? » doit trouver « cautionnement provisoire » ;
- des **références exactes** : « 03/2026 », « CNSS », « article 4 ».

La recherche vectorielle seule rate souvent les références exactes ; la recherche par mots
seule rate les reformulations.

## Décision
Lancer les deux recherches, puis fusionner les classements avec **RRF** (Reciprocal Rank
Fusion) : `score = somme de 1 / (60 + rang)` sur les deux listes.

## Pourquoi RRF
Les deux scores ne sont pas comparables (une similarité cosinus et un rang de pertinence
PostgreSQL). RRF n'utilise que les **rangs** : pas de réglage, pas de normalisation.

## Conséquences
- Pour l'arabe, la recherche par mots enlève l'article « ال » et ses préfixes (« لل », « بال »…)
  des deux côtés (documents et questions) : c'est une racinisation légère.
- Évaluation : rappel@5 et MRR par langue dans `eval/resultats.md`.
- Piste suivante : un « reranker » (modèle qui note chaque paire question-morceau).
