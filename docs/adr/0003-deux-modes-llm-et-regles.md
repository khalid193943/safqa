# ADR-0003 : un fournisseur d'IA interchangeable, et un mode sans LLM

- Date : 2026-11-30
- Statut : accepté

## Contexte
- Les tests et la CI doivent tourner gratuitement, sans clé et sans réseau.
- Un LLM peut se tromper, être lent ou indisponible.
- Le fournisseur (Gemini aujourd'hui) peut changer demain.

## Décision
1. Une interface `Fournisseur` avec deux méthodes : `embed()` et `generer()`.
   Deux implémentations : `FournisseurGemini` et `FournisseurHorsLigne`.
2. Chaque fonction a un **chemin sans LLM** :
   - extraction par **règles** (regex FR/AR) ;
   - réponse **extractive** (les phrases les plus proches, avec leurs sources) ;
   - agent en **plan fixe**.
3. Quand le LLM est là, l'extraction fait **les deux** et compare les champs chiffrés
   (date limite, caution, estimation) : un désaccord crée une alerte « à vérifier ».

## Conséquences
- 33 tests tournent en quelques secondes, sans clé.
- Ajouter OpenAI ou Mistral = écrire une classe de plus.
- Le mode hors ligne est moins agréable à lire : il sert de secours, pas de produit final.
