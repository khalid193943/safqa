# ADR-0004 : un agent simple, en boucle, avec des décisions JSON validées

- Date : 2026-11-30
- Statut : accepté

## Contexte
L'agent « checklist » doit enchaîner : chercher les appels d'offres, lire leurs fiches,
compter les jours restants, puis rédiger. Il faut pouvoir l'expliquer, le tester et le limiter.

## Décision
- Pas de framework d'agents : une boucle d'une cinquantaine de lignes dans `agent.py`.
- À chaque tour, le LLM renvoie une `Decision` (Pydantic) : `outil` + `arguments_json`,
  ou `fin` + `reponse_finale`. **Notre code** exécute l'outil, jamais le LLM.
- Garde-fous : 6 tours maximum, outils en lecture seule, chaque étape enregistrée et
  renvoyée à l'utilisateur, plan fixe en secours si le LLM répond mal.

## Alternatives étudiées
L'appel d'outils natif des API (« function calling ») et des frameworks (LangGraph,
Pydantic AI, Google ADK). Plus puissants, mais plus difficiles à suivre pour un premier agent.

## Conséquences
- Fonctionne avec n'importe quel LLM capable de produire du JSON.
- Passer à l'appel d'outils natif plus tard ne change que `preparer_checklist()`.
