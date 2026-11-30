# SysTRe : cours, jeux et fiche de révision

Révisions de **Systèmes temps réel** (Phelma SEI) : le cours remasterisé, 12 mini-jeux pour s'entraîner et une fiche recto verso pour le DS.

| | |
|---|---|
| ![Jeu : les états µC/OS-II](images/jeu-etats-ucos.png) | ![Jeu : qui bloque qui ?](images/jeu-ressources.png) |

## Jouer

Python 3 suffit, rien à installer.

```bash
./jeu/launch.sh          # Linux, macOS
```

Sous Windows : double-clic sur `jeu/launch.bat` (ou `py jeu/jouer.py`).

```
╭────────────────────────────────────────────────────────╮
│ ✻ Révision SysTRe                                      │
│   Cours complet · DS                                   │
╰────────────────────────────────────────────────────────╯
  ↑↓ choisir · Entrée lancer · 1-12 direct · q quitter

 ❯  1. Quiz arcade (+ DS blanc)          Tout le cours
    2. Exécutif cyclique & ARINC 653     Architectures
    …
   12. Lis le code comme au DS           Sujet de DS
```

La liste des jeux est dans [`jeu/README.md`](jeu/README.md).

## Contenu

- [`Cours-SysTRe.pdf`](Cours-SysTRe.pdf) : le cours remasterisé (74 pages). Sources LaTeX dans [`cours/`](cours/).
- [`Fiche-SysTRe.pdf`](Fiche-SysTRe.pdf) : la fiche A4 recto verso, à imprimer en couleur. Schémas draw.io et LaTeX dans [`fiche/`](fiche/).
- [`jeu/`](jeu/) : les 12 jeux de révision.

| Recto | Verso |
|---|---|
| ![Fiche, recto](images/fiche-recto.png) | ![Fiche, verso](images/fiche-verso.png) |

| | |
|---|---|
| ![Schéma : états µC/OS-II](images/schema-etats-ucos.png) | ![Schéma : PIP, OCPP, ICPP](images/schema-pip-ocpp-icpp.png) |

## Sources et licence

Ce sont des notes de révision personnelles, pas un support officiel. Le cours est celui de **Sylvain Huet** (Phelma, OS temps réel), remasterisé avec le cours d'**Ingo Sander** (KTH, *Embedded System Design*, IL2206). Autres sources : le cours d'ordonnancement de S. Mancini (Phelma), J. W. S. Liu (*Real-Time Systems*), G. Buttazzo (*Hard Real-Time Computing Systems*), J. J. Labrosse (*MicroC/OS-II*), C. Blaess (*Solutions temps réel sous Linux*), I. Puaut (Université de Rennes), Trinquet et Elloy (Techniques de l'Ingénieur). La bibliographie complète est à la fin du cours. Les contenus repris restent à leurs auteurs.

> **Fait avec Claude Code (Opus 5.5).** C'est loin d'être parfait : certaines actions des jeux ne sont pas toujours claires et il peut rester des erreurs. Mais globalement ça marche bien, et ça m'a beaucoup aidé à retenir le cours.
