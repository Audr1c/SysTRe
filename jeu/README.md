# Jeux de révision SysTRe

Des mini-jeux tkinter pour réviser le cours (`../Cours-SysTRe.pdf`). Python 3 suffit, rien à installer.

| Système | Lancer |
|---|---|
| Linux, macOS | `./launch.sh` |
| Windows | double-clic sur `launch.bat` |
| Partout | `python3 jouer.py` (ou `py jouer.py`) |

Le menu se pilote au clavier : ↑↓ pour choisir, Entrée pour lancer, un chiffre pour aller direct, q pour quitter. `python3 jouer.py 10` lance directement le jeu n° 10.

| # | Jeu | Thème |
|---|---|---|
| 1 | Quiz arcade (Sprint, Survie, Revoir mes erreurs, DS blanc) | Tout le cours |
| 2 | Construis l'exécutif cyclique, puis ARINC 653 | Architectures |
| 3 | Les états µC/OS-II | Noyau µC/OS-II |
| 4 | Chrono d'interruption (latence, réponse, retour) | Interruptions |
| 5 | La gigue du tick, et la dérive delay ou delayUntil | Temps et tick |
| 6 | La course au compteur (race condition) | Concurrence |
| 7 | Le bon sémaphore | Synchronisation |
| 8 | Le graphe d'allocation | Interblocage |
| 9 | Qui tourne ? (politiques Linux) | Linux temps réel |
| 10 | Construis le chronogramme (RM, DM, EDF, LST, serveurs) | Ordonnancement |
| 11 | Qui bloque qui ? (PIP, OCPP, ICPP, B_i, temps de réponse) | Partage de ressources |
| 12 | Lis le code comme au DS (VxWorks : incohérence, interblocage) | Sujet de DS |

- Les erreurs du quiz sont gardées dans `jeux/.erreurs.json` : « Revoir mes erreurs » les repropose jusqu'à ce que tu les réussisses deux fois.
- Chaque jeu a un panneau « Couverture » repliable : cas réussis (✔), ratés (✘), jamais vus (○), avec un mode anti-spoiler. Un double-clic rejoue un cas.
- Les « § » et numéros de figure cités dans les jeux renvoient au cours remasterisé (`../Cours-SysTRe.pdf`), pas aux slides d'origine.

Pour préparer le DS : « Lis le code comme au DS » (partie I), « Construis le chronogramme » en mode DS (partie II), puis le DS blanc du quiz (partie III).
