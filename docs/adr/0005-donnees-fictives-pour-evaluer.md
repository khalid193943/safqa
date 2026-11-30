# ADR-0005 : évaluer sur des dossiers fictifs dont on connaît la vérité

- Date : 2026-11-30
- Statut : accepté

## Contexte
Pour noter l'extraction et la recherche, il faut connaître la bonne réponse. Avec de vrais
dossiers, il faudrait tout annoter à la main ; et on ne peut pas publier n'importe quel
document dans un dépôt public.

## Décision
`scripts/generer_exemples.py` fabrique 5 dossiers **fictifs** (organismes inventés, mention
« DOCUMENT FICTIF » sur chaque page) qui reprennent la forme des vrais avis marocains :
PDF français avec tableau, PDF français scanné, PDF arabe, PDF bilingue, PDF arabe scanné.
La vérité de chaque champ est écrite dans `eval/verite_extraction.json`, et 18 questions
(dont 2 hors sujet) dans `eval/questions.json`.

## Conséquences
- Les scores sont reproductibles et vérifiés par la CI.
- **Limite honnête** : les règles ont été mises au point sur ces 5 dossiers. Les scores
  sur de vrais dossiers seront plus bas. Prochaine étape : annoter 30 vrais dossiers
  téléchargés sur le portail des marchés publics (en respectant ses conditions d'utilisation).
