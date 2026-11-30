# Cours SysTRe — compilation avec XeLaTeX (polyglossia)
#   make          : compile main.pdf (deux passes pour la table des matières et les renvois)
#   make lire     : compile puis ouvre le PDF
#   make figures  : régénère les chronogrammes (Python 3) puis recompile
#   make propre   : supprime les fichiers intermédiaires
#   make purge    : supprime aussi le PDF
LATEX  = xelatex -interaction=nonstopmode -halt-on-error
PYTHON ?= python3
SRC    = main.tex preambule.tex $(wildcard chapitres/*.tex) $(wildcard chronos/*.tex)

ifeq ($(OS),Windows_NT)
  OUVRIR = start ""
  RM     = del /Q
else ifeq ($(shell uname),Darwin)
  OUVRIR = open
  RM     = rm -f
else
  OUVRIR = xdg-open
  RM     = rm -f
endif

.PHONY: all lire figures propre purge
all: main.pdf

main.pdf: $(SRC)
	$(LATEX) main.tex
	$(LATEX) main.tex

lire: main.pdf
	$(OUVRIR) main.pdf

figures:
	$(PYTHON) scripts/figures.py
	$(MAKE) main.pdf

propre:
	-$(RM) *.aux *.log *.out *.toc *.lof *.lot *.fls *.fdb_latexmk *.xdv

purge: propre
	-$(RM) main.pdf
