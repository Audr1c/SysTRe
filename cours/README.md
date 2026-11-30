# Cours SysTRe — notes en LaTeX

- `main.pdf` : le cours compilé (74 pages), à lire directement.
- `make` : recompile (XeLaTeX requis, avec polyglossia ; MiKTeX ou TeX Live).
- `make lire` : recompile et ouvre le PDF.
- `make figures` : régénère les chronogrammes avec `scripts/figures.py` (Python 3), puis recompile.
- `make propre` : supprime les fichiers intermédiaires.

Structure : `chapitres/` (un fichier par chapitre), `chronos/` (chronogrammes TikZ générés),
`scripts/sim.py` (simulateur RM/DM/EDF/LST, serveurs, PIP/OCPP/ICPP) et `scripts/figures.py`.
Pour vérifier un exercice : modifier ou ajouter un appel dans `scripts/figures.py`, puis `make figures`.
