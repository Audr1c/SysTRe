"""Question bank for the SysTRe revision game (course chapters 1 to 8).

Each question is a dict:
    {"chap": "3.8", "type": "qcm" | "vf" | "calcul", "q": str,
     "choix": [str, ...], "rep": int | value, "explication": str}

- "qcm": "rep" is the index of the right answer in "choix".
- "vf": "choix" is ["Vrai", "Faux"], "rep" is 0 (Vrai) or 1 (Faux).
- "calcul": "rep" is the numeric value of the right answer; "choix" holds
  numeric candidates (one of them equals "rep"). Calcul questions can carry
  a "gen" callable that builds fresh random values each time.
- A generator may also return a ready "qcm" dict (q, choix, rep, explication):
  random data, but the answer is a verdict (e.g. "the test does not conclude").

Use get_questions() to obtain concrete questions (generators instantiated),
each with a stable "id" used by the error tracker.
"""

import hashlib
import math
import random

# ---------------------------------------------------------------------------
# Static questions
# ---------------------------------------------------------------------------

VF = ["Vrai", "Faux"]

STATIC_QUESTIONS = [
    # ------------------------------------------------------------- Chapter 1
    {"chap": "1.1", "type": "vf",
     "q": "Un système temps réel est avant tout un système qui va vite.",
     "choix": VF, "rep": 1,
     "explication": "Faux : temps réel = comportement temporel PRÉVISIBLE (pire cas connu), pas rapidité. "
                    "Un µC à 16 MHz peut être temps réel pour un procédé lent (§1.1.1)."},
    {"chap": "1.1", "type": "qcm",
     "q": "Un processeur plus rapide rend-il un système temps réel ?",
     "choix": ["Oui, toujours", "Non, si son pire cas reste inconnu (cache, pagination, IT non bornées)",
               "Oui, si la moyenne baisse", "Seulement en temps réel souple"],
     "rep": 1,
     "explication": "Ce qui compte est de pouvoir borner le pire cas, pas la vitesse moyenne (§1.1.1, encadré « Temps réel ≠ rapide »)."},
    {"chap": "1.1", "type": "qcm",
     "q": "Un résultat correct en temps réel doit être…",
     "choix": ["juste seulement", "à temps seulement", "juste ET obtenu à temps", "obtenu le plus vite possible"],
     "rep": 2,
     "explication": "Exactitude logique + exactitude temporelle : un freinage bien calculé mais 200 ms trop tard est faux (§1.1)."},
    {"chap": "1.1", "type": "qcm",
     "q": "Une trame vidéo arrivée en retard est jetée, sans danger. C'est du temps réel…",
     "choix": ["strict (hard)", "ferme (firm)", "souple (soft)", "non temps réel"],
     "rep": 1,
     "explication": "Ferme : un résultat tardif a une utilité nulle mais sans dommage (§1.1.1, fig. 1.1)."},
    {"chap": "1.1", "type": "qcm",
     "q": "En temps réel strict, l'utilité d'un résultat tardif est…",
     "choix": ["négative (dommage)", "nulle", "décroissante", "inchangée"],
     "rep": 0,
     "explication": "Strict : dépasser l'échéance met le système en danger, utilité négative. Nulle = ferme, décroissante = souple (fig. 1.1)."},
    {"chap": "1.1", "type": "vf",
     "q": "En temps réel strict, une bonne campagne de tests suffit à garantir les échéances.",
     "choix": VF, "rep": 1,
     "explication": "Faux : il faut une PREUVE (test d'ordonnançabilité), pas seulement des tests. Le souple parle de test d'acceptabilité (§1.1.1)."},
    {"chap": "1.2", "type": "qcm",
     "q": "Dans un calculateur moteur, l'injection déclenchée par le capteur de vilebrequin est une tâche…",
     "choix": ["périodique", "sporadique (événementielle)", "de fond", "non temps réel"],
     "rep": 1,
     "explication": "Déclenchée par des événements angulaires dont la fréquence varie avec le régime : sporadique ; la lecture des sondes est périodique (§1.2)."},
    {"chap": "1.3", "type": "qcm",
     "q": "Quel terme du temps de réaction la théorie d'IL2212 suppose-t-elle nul, mais que SysTRe étudie ?",
     "choix": ["l'interférence des tâches prioritaires", "le blocage B_i", "le masquage des IT et le surcoût du noyau", "le WCET"],
     "rep": 2,
     "explication": "Fig. 1.2 : la théorie calcule interférence et blocage ; SysTRe ajoute les termes « système » (latence d'IT, surcoût noyau) (§1.3)."},
    {"chap": "1.4", "type": "qcm",
     "q": "Contre une faute de CONCEPTION logicielle, quelle redondance faut-il ?",
     "choix": ["TMR (3 unités identiques + vote)", "NVP (N versions indépendantes + vote)", "Un chien de garde", "Doubler la RAM"],
     "rep": 1,
     "explication": "Trois copies du même programme ont le même bogue : il faut la diversité de la N-version programming. La TMR ne protège que des pannes matérielles aléatoires (§1.4)."},
    {"chap": "1.4", "type": "vf",
     "q": "La TMR (Triple Modular Redundancy) protège contre les bogues logiciels.",
     "choix": VF, "rep": 1,
     "explication": "Faux : la TMR exécute le même calcul sur 3 unités identiques et vote ; elle masque une panne matérielle, pas un bogue commun (§1.4, fig. 1.3)."},
    {"chap": "1.4", "type": "qcm",
     "q": "Quelle norme concerne le logiciel avionique ?",
     "choix": ["ISO 26262", "DO-178C", "EN 50128", "IEC 61508"],
     "rep": 1,
     "explication": "DO-178C : avionique ; ISO 26262 : automobile (ASIL A à D) ; EN 50128 : ferroviaire ; IEC 61508 : industrie (§1.4)."},
    {"chap": "1.4", "type": "qcm",
     "q": "Pourquoi la certification pousse-t-elle vers des systèmes statiques ?",
     "choix": ["Pour réduire le coût", "Pour démontrer le respect des contraintes temporelles (analysabilité)",
               "Pour économiser l'énergie", "Pour utiliser Linux"],
     "rep": 1,
     "explication": "Il faut pouvoir démontrer le respect des contraintes : pas de création dynamique de tâches ni d'allocation dynamique (§1.4)."},
    {"chap": "1.5", "type": "qcm",
     "q": "Quel outil sert au calcul du WCET par analyse statique du binaire ?",
     "choix": ["Cheddar", "AADL/OSATE", "aiT (AbsInt)", "cyclictest"],
     "rep": 2,
     "explication": "aiT modélise pipeline et cache ; Cheddar = analyse d'ordonnancement ; AADL/OSATE = modélisation d'architecture (tab. 1.1)."},

    # ------------------------------------------------------------- Chapter 2
    {"chap": "2.1", "type": "qcm",
     "q": "Dans un exécutif cyclique, le cycle majeur vaut…",
     "choix": ["la plus petite période", "la somme des périodes", "le ppcm des périodes", "le pgcd des périodes"],
     "rep": 2,
     "explication": "Le cycle majeur est un multiple commun des périodes : ppcm(4, 8, 16) = 16 dans la fig. 2.2 (§2.1)."},
    {"chap": "2.1", "type": "qcm",
     "q": "Dans un exécutif cyclique, quand est calculé l'ordonnancement ?",
     "choix": ["À chaque tick, en ligne", "Entièrement hors ligne (timeline scheduling)", "À la création des tâches", "Par l'ordonnanceur du RTOS"],
     "rep": 1,
     "explication": "La table des trames est figée hors ligne ; le timer ne fait que démarrer chaque trame mineure (§2.1, listing 2.1)."},
    {"chap": "2.1", "type": "vf",
     "q": "Dans un exécutif cyclique, ajouter un traitement oblige à recalculer toute la table.",
     "choix": VF, "rep": 0,
     "explication": "Vrai : c'est le défaut d'évolutivité du bare-metal ; en plus, la communication se fait par variables globales (§2.1, Bilan)."},
    {"chap": "2.1", "type": "qcm",
     "q": "En scrutation (polling), le temps de réponse à un événement est borné par…",
     "choix": ["la latence d'IT", "la durée d'un tour de boucle", "le tick", "rien du tout"],
     "rep": 1,
     "explication": "La boucle interroge les périphériques à tour de rôle : la borne est la durée d'un tour, qui dépend de tout ce que fait la boucle (§2.1)."},
    {"chap": "2.1", "type": "qcm",
     "q": "En architecture avant-plan / arrière-plan, qui fixe les priorités ?",
     "choix": ["L'ordonnanceur", "Le contrôleur d'interruptions", "La boucle principale", "Le BSP"],
     "rep": 1,
     "explication": "Les traitements urgents sont dans les ISR (avant-plan) : leurs priorités sont celles du contrôleur d'IT (§2.1)."},
    {"chap": "2.1", "type": "vf",
     "q": "Les coroutines sont un multitâche coopératif « à la main ».",
     "choix": VF, "rep": 0,
     "explication": "Vrai : chaque traitement est découpé en morceaux qui rendent explicitement la main au suivant (§2.1)."},
    {"chap": "2.2", "type": "qcm",
     "q": "Dans un RTOS léger (FreeRTOS, VxWorks), application et noyau…",
     "choix": ["sont séparés par la MMU", "partagent un seul espace d'adressage", "tournent sur deux cœurs", "communiquent par sockets"],
     "rep": 1,
     "explication": "Un seul espace d'adressage : pas de protection mémoire, mais des appels système = simples appels de fonction, très prévisibles (§2.2)."},
    {"chap": "2.2", "type": "qcm",
     "q": "Qu'apporte un BSP (Board Support Package) ?",
     "choix": ["La protection mémoire", "La portabilité entre cartes (démarrage, timer du tick, contrôleur d'IT…)",
               "L'héritage de priorité", "La norme POSIX"],
     "rep": 1,
     "explication": "Le BSP adapte le RTOS à chaque carte : c'est la portabilité entre matériels (§2.2, §5.4)."},
    {"chap": "2.3", "type": "qcm",
     "q": "« Pourquoi pas un OS généraliste pour du temps réel strict ? » La réponse attendue porte sur…",
     "choix": ["la vitesse", "la prévisibilité (sections non préemptibles, IT masquées, pagination, ordonnanceur équitable)",
               "le prix", "le nombre de pilotes"],
     "rep": 1,
     "explication": "Question type du §2.5 : pas la vitesse, la prévisibilité."},
    {"chap": "2.4", "type": "qcm",
     "q": "Que standardise la norme ARINC 653 ?",
     "choix": ["Le bus CAN", "L'interface d'un OS à partitionnement temporel et spatial (TSP)", "L'API POSIX temps réel", "Le calcul du WCET"],
     "rep": 1,
     "explication": "ARINC 653 = OS TSP pour l'avionique modulaire intégrée (IMA) (§2.4)."},
    {"chap": "2.4", "type": "qcm",
     "q": "Sous ARINC 653, l'ordonnancement est…",
     "choix": ["EDF global", "hiérarchique : cyclique entre partitions, par priorités à l'intérieur",
               "par priorités entre partitions", "tourniquet pur"],
     "rep": 1,
     "explication": "Chaque partition a des fenêtres fixes dans la trame majeure, et ordonnance ses propres processus (§2.4, fig. 2.3)."},
    {"chap": "2.4", "type": "vf",
     "q": "Sous ARINC 653, une partition qui déborde peut voler le temps d'une autre.",
     "choix": VF, "rep": 1,
     "explication": "Faux : c'est l'isolation temporelle ; l'isolation spatiale donne à chaque partition sa mémoire protégée (§2.4)."},
    {"chap": "2.4", "type": "qcm",
     "q": "Lequel est un noyau ARINC 653 LIBRE ?",
     "choix": ["PikeOS", "POK", "VxWorks 653", "INTEGRITY-178"],
     "rep": 1,
     "explication": "POK est libre ; PikeOS, VxWorks 653 et INTEGRITY-178 sont commerciaux (§2.4)."},
    {"chap": "2.5", "type": "qcm",
     "q": "Quelle architecture a la meilleure prévisibilité (+++) ?",
     "choix": ["Bare-metal", "RTOS léger", "OS généraliste étendu", "TSP"],
     "rep": 0,
     "explication": "Tab. 2.1 : bare-metal +++, RTOS et TSP ++, OS généraliste « – à + » selon extension."},

    # ------------------------------------------------------------- Chapter 3
    {"chap": "3.1", "type": "qcm",
     "q": "Ce qui distingue un RTOS d'un OS quelconque, c'est que ses services…",
     "choix": ["sont plus nombreux", "ont un comportement temporel prévisible (borné et connu)", "sont plus rapides en moyenne", "sont écrits en Ada"],
     "rep": 1,
     "explication": "Borné et connu : condition nécessaire pour appliquer la théorie d'ordonnancement (§3.1)."},
    {"chap": "3.2", "type": "qcm",
     "q": "Que contient le TCB d'une tâche ?",
     "choix": ["Son code", "Identifiant, priorité, état, pointeur de pile sauvegardé", "La table des pages", "Toutes ses variables locales"],
     "rep": 1,
     "explication": "Task Control Block : id, priorité, état et SP sauvegardé ; chaque tâche a aussi sa propre pile (§3.2)."},
    {"chap": "3.2", "type": "qcm",
     "q": "La priorité d'une tâche change à cause de l'héritage de priorité : c'est une priorité…",
     "choix": ["statique", "dynamique", "nice", "matérielle"],
     "rep": 1,
     "explication": "Dynamique : changée par l'algorithme (EDF, LST) ou par un protocole d'accès aux ressources (§3.2)."},
    {"chap": "3.3", "type": "qcm",
     "q": "Sous µC/OS-II, une tâche supprimée par OSTaskDel() passe dans l'état…",
     "choix": ["COMPLETED", "WAITING", "DORMANT", "ISR"],
     "rep": 2,
     "explication": "Pas d'état « terminé » sous µC/OS-II : elle redevient DORMANT (§3.3, fig. 3.1)."},
    {"chap": "3.3", "type": "qcm",
     "q": "Sous µC/OS-II, quel appel fait passer une tâche de RUNNING à WAITING ?",
     "choix": ["OSSemPost()", "OSSemPend()", "OSTaskCreate()", "OSIntExit()"],
     "rep": 1,
     "explication": "OSSemPend, OSQPend, OSTimeDly, OSTaskSuspend bloquent ; OSSemPost, OSQPost, OSTimeTick réveillent (fig. 3.1)."},
    {"chap": "3.3", "type": "vf",
     "q": "Sous µC/OS-II, l'ordonnanceur est invoqué chaque fois qu'une tâche entre dans l'état READY.",
     "choix": VF, "rep": 0,
     "explication": "Vrai (fig. 3.1) : une seule tâche est running à la fois, et toute nouvelle tâche prête peut être plus prioritaire."},
    {"chap": "3.4", "type": "qcm",
     "q": "Lors d'un changement de contexte, qu'est-ce qui est rangé dans le TCB de la tâche sortante ?",
     "choix": ["Tous les registres", "Seulement le pointeur de pile (SP)", "Le PC seul", "Rien"],
     "rep": 1,
     "explication": "Les registres (PC, SR, R0…Rn) sont empilés sur SA pile ; seul le SP est rangé dans le TCB (§3.4, fig. 3.2)."},
    {"chap": "3.5", "type": "qcm",
     "q": "En noyau NON préemptif, une ISR rend prête une tâche H plus prioritaire que B (en cours). Que se passe-t-il ?",
     "choix": ["H démarre dès la fin de l'ISR", "L'ISR revient à B ; H attend que B rende la main", "B est tuée", "H s'exécute dans l'ISR"],
     "rep": 1,
     "explication": "En coopératif, l'ISR revient toujours à la tâche interrompue (§3.5, fig. 3.3a)."},
    {"chap": "3.5", "type": "qcm",
     "q": "Inconvénient majeur d'un noyau non préemptif ?",
     "choix": ["Latence d'IT élevée", "Le temps de réponse d'une tâche haute dépend de la plus longue section des tâches basses",
               "Il faut des fonctions réentrantes", "Il consomme trop de RAM"],
     "rep": 1,
     "explication": "Avantages : peu de problèmes de partage et latence d'IT faible ; mais la réactivité dépend du plus long code non rendu (§3.5)."},
    {"chap": "3.5", "type": "vf",
     "q": "En noyau préemptif, les fonctions partagées entre tâches doivent être réentrantes.",
     "choix": VF, "rep": 0,
     "explication": "Vrai : une tâche peut être préemptée au milieu d'une fonction puis celle-ci rappelée par une autre (§3.5)."},
    {"chap": "3.6", "type": "qcm",
     "q": "Pourquoi strtok() n'est-elle pas réentrante ?",
     "choix": ["Elle alloue de la mémoire", "Elle mémorise sa position dans une variable statique interne", "Elle masque les IT", "Elle fait un appel système"],
     "rep": 1,
     "explication": "Deux tâches qui découpent leur chaîne se mélangent ; strtok_r() fait porter l'état par l'appelant (saveptr) (§3.6)."},
    {"chap": "3.6", "type": "qcm",
     "q": "Quelle version est sûre en multitâche ?",
     "choix": ["strtok(s, delim)", "strtok_r(s, delim, &saveptr)", "les deux", "aucune"],
     "rep": 1,
     "explication": "Les fonctions suffixées _r de POSIX (rand_r, localtime_r…) font porter l'état par l'appelant (§3.6)."},
    {"chap": "3.6", "type": "vf",
     "q": "Une fonction qui n'utilise que ses paramètres et des variables locales est réentrante.",
     "choix": VF, "rep": 0,
     "explication": "Vrai. À l'inverse, globales, statiques ou appel d'une fonction non réentrante la rendent non réentrante (ex. swap() avec Temp global) (§3.6)."},
    {"chap": "3.7", "type": "vf",
     "q": "Une ISR peut faire semTake(sem, WAIT_FOREVER) pour attendre une donnée.",
     "choix": VF, "rep": 1,
     "explication": "Faux : une ISR ne se bloque JAMAIS, elle n'a pas d'état waiting. Elle peut poster (semGive, xSemaphoreGiveFromISR), jamais attendre (§3.7)."},
    {"chap": "3.7", "type": "qcm",
     "q": "Que doit faire une ISR bien écrite ?",
     "choix": ["Tout le traitement, IT masquées", "Lire le périphérique, acquitter, signaler une tâche qui fera le traitement long",
               "Attendre un sémaphore", "Appeler printf"],
     "rep": 1,
     "explication": "Règle n°1 : être la plus concise possible et déléguer le traitement long à une tâche (§3.7)."},
    {"chap": "3.7", "type": "qcm",
     "q": "Quelle interruption ne peut pas être masquée ?",
     "choix": ["Le tick", "La NMI", "L'IT du port série", "Toutes peuvent l'être"],
     "rep": 1,
     "explication": "NMI = Non Maskable Interrupt (§3.7)."},
    {"chap": "3.7", "type": "qcm",
     "q": "Avec des interruptions imbriquées IT1 < IT2 < IT3 (priorités), dans quel ordre se terminent les ISR ?",
     "choix": ["ISR1, ISR2, ISR3", "ISR3, ISR2, ISR1", "dans un ordre aléatoire", "ISR2, ISR1, ISR3"],
     "rep": 1,
     "explication": "Chaque IT plus prioritaire suspend l'ISR en cours : elles se terminent dans l'ordre inverse (§3.7, fig. 3.4)."},
    {"chap": "3.8", "type": "qcm",
     "q": "La latence d'interruption, c'est…",
     "choix": ["la durée de l'ISR", "masquage max des IT + temps pour commencer la 1re instruction de l'ISR",
               "latence + sauvegarde du contexte + OSIntEnter()", "ordonnancement + restauration + retour"],
     "rep": 1,
     "explication": "Latence = masquage max + branchement vers l'ISR. La 3e réponse est la RÉPONSE, la 4e le RETOUR (recovery) (§3.8)."},
    {"chap": "3.8", "type": "qcm",
     "q": "Le temps de réponse à l'interruption (interrupt response) =",
     "choix": ["latence + sauvegarde du contexte + OSIntEnter()", "latence seule", "durée du code utile de l'ISR", "OSIntExit() + restauration"],
     "rep": 0,
     "explication": "C'est l'instant où le code UTILE de l'ISR commence (§3.8, Labrosse)."},
    {"chap": "3.8", "type": "qcm",
     "q": "Le temps de retour d'interruption (interrupt recovery) comprend…",
     "choix": ["le masquage des IT", "la sauvegarde du contexte", "l'ordonnancement (OSIntExit), la restauration du contexte et l'instruction de retour",
               "OSIntEnter()"],
     "rep": 2,
     "explication": "Recovery = décider quelle tâche exécuter + restaurer son contexte + RETI (§3.8)."},
    {"chap": "3.8", "type": "qcm",
     "q": "Quel est le terme dominant de la latence d'interruption, en général ?",
     "choix": ["Le branchement sur le vecteur", "Le masquage des interruptions dans les sections critiques", "OSIntExit()", "La restauration du contexte"],
     "rep": 1,
     "explication": "D'où la minimisation des sections critiques et le fait que la latence d'IT soit le 1er critère de choix d'un RTOS (§3.8)."},
    {"chap": "3.8", "type": "vf",
     "q": "En noyau non préemptif, la sortie d'ISR passe par l'ordonnanceur et peut revenir à une autre tâche.",
     "choix": VF, "rep": 1,
     "explication": "Faux : retour toujours à la tâche interrompue, sans appel à l'ordonnanceur ; réponse et retour sont plus courts (fig. 3.5b)."},
    {"chap": "3.9", "type": "qcm",
     "q": "Effet d'un tick plus court (fréquence plus élevée) ?",
     "choix": ["Meilleure résolution mais surcoût proportionnel à la fréquence", "Moins de surcoût", "Aucun effet", "Supprime la gigue"],
     "rep": 0,
     "explication": "Compromis : chaque tick coûte une ISR et un passage dans l'ordonnanceur (§3.9)."},
    {"chap": "3.9", "type": "qcm",
     "q": "Un noyau « tickless »…",
     "choix": ["n'a pas de timer", "programme le timer pour la prochaine échéance utile seulement",
               "fait du polling", "utilise un tick de 1 µs"],
     "rep": 1,
     "explication": "Il économise l'énergie en évitant les ticks inutiles (§3.9)."},
    {"chap": "3.9.1", "type": "qcm",
     "q": "Un appel delay(n) attend avant de rendre la tâche prête…",
     "choix": ["exactement n ticks", "entre n-1 et n ticks", "entre n et n+1 ticks", "au moins n ticks"],
     "rep": 1,
     "explication": "L'appel tombe n'importe où entre deux ticks : entre (n-1) et n périodes, puis il faut encore que les plus prioritaires laissent le CPU (§3.9.1)."},
    {"chap": "3.9.1", "type": "qcm",
     "q": "Pour attendre AU MOINS n ticks, il faut demander…",
     "choix": ["n-1 ticks", "n ticks", "n+1 ticks", "2n ticks"],
     "rep": 2,
     "explication": "delay(n+1) attend entre n et n+1 ticks, donc au moins n (§3.9.1, règle pratique)."},
    {"chap": "3.9.1", "type": "vf",
     "q": "Si la charge des tâches plus prioritaires dépasse un tick, le réveil peut glisser d'un tick entier.",
     "choix": VF, "rep": 0,
     "explication": "Vrai : cas 3 de Labrosse, le délai réel peut approcher 2 ticks pour un delay(1), l'échéance est manquée (§3.9.1, fig. 3.6)."},
    {"chap": "3.9.2", "type": "qcm",
     "q": "for(;;){ calcul(); vTaskDelay(10 ms); } : quelle est la période réelle ?",
     "choix": ["10 ms exactement", "10 ms + durée du calcul + gigue (dérive)", "10 ms - durée du calcul", "durée du calcul"],
     "rep": 1,
     "explication": "Délai relatif = dérive. Il faut un réveil absolu : vTaskDelayUntil ou clock_nanosleep(TIMER_ABSTIME) (§3.9.2)."},
    {"chap": "3.9.2", "type": "qcm",
     "q": "Sous FreeRTOS, quel appel donne une tâche périodique SANS dérive ?",
     "choix": ["vTaskDelay()", "vTaskDelayUntil(&next, T)", "taskDelay()", "vTaskSuspendAll()"],
     "rep": 1,
     "explication": "vTaskDelayUntil calcule le réveil à partir de la date théorique précédente (next), initialisée par xTaskGetTickCount() (listing 3.1)."},
    {"chap": "3.9.2", "type": "qcm",
     "q": "Sous POSIX, quel appel fait un réveil absolu indépendant du tick ?",
     "choix": ["sleep()", "usleep()", "clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next, NULL)", "sched_yield()"],
     "rep": 2,
     "explication": "On incrémente next de la période (en ns) puis on dort jusqu'à cette date absolue (listing 3.1)."},

    # ------------------------------------------------------------- Chapter 4
    {"chap": "4.1", "type": "qcm",
     "q": "Deux tâches font cpt++ sans protection, cpt = 5. Valeur possible après les deux ?",
     "choix": ["7 seulement", "6 ou 7", "5", "8"],
     "rep": 1,
     "explication": "cpt++ = lire, ajouter, écrire : si H préempte B entre lecture et écriture, une incrémentation est perdue (fig. 4.1)."},
    {"chap": "4.1", "type": "qcm",
     "q": "Les trois exigences du problème de la section critique (Ingo) ?",
     "choix": ["Exclusion mutuelle, absence d'interblocage, absence de famine", "Rapidité, équité, priorité",
               "Masquage, verrouillage, sémaphore", "FIFO, LIFO, priorité"],
     "rep": 0,
     "explication": "Exclusion mutuelle, pas d'interblocage, pas de famine (§4.1)."},
    {"chap": "4.2", "type": "qcm",
     "q": "Une donnée est partagée entre une tâche et une ISR. Quelle protection côté tâche ?",
     "choix": ["Un sémaphore", "Verrouiller l'ordonnanceur", "Masquer les interruptions (section très courte)", "Rien"],
     "rep": 2,
     "explication": "Seule méthode possible avec une ISR : elle ne peut pas attendre un sémaphore, et taskLock n'arrête pas les IT (tab. 4.1)."},
    {"chap": "4.2", "type": "qcm",
     "q": "Verrouiller l'ordonnanceur (taskLock / vTaskSuspendAll) a pour effet de…",
     "choix": ["bloquer les IT", "retarder TOUTES les tâches plus prioritaires, même celles qui n'utilisent pas la ressource",
               "ne retarder que les tâches qui veulent la ressource", "rendre le noyau préemptible"],
     "rep": 1,
     "explication": "Les IT restent servies mais aucun changement de tâche : c'est le protocole NPP d'Ingo, simple mais il bloque tout le monde (§4.2)."},
    {"chap": "4.2", "type": "qcm",
     "q": "Quelle méthode d'exclusion mutuelle est la plus fine ?",
     "choix": ["Masquer les IT", "Verrouiller l'ordonnanceur", "Sémaphore / mutex", "Désactiver le tick"],
     "rep": 2,
     "explication": "Seules les tâches qui veulent la ressource attendent ; coût : un appel système, risque d'inversion de priorité et d'interblocage (tab. 4.1)."},
    {"chap": "4.3", "type": "qcm",
     "q": "Valeur initiale d'un sémaphore d'EXCLUSION MUTUELLE ?",
     "choix": ["0", "1", "N", "-1"],
     "rep": 1,
     "explication": "La ressource est libre au départ (la « clé ») : semBCreate(..., SEM_FULL) (§4.3.1)."},
    {"chap": "4.3", "type": "qcm",
     "q": "Valeur initiale d'un sémaphore de SYNCHRONISATION (ISR → tâche) ?",
     "choix": ["0", "1", "N", "peu importe"],
     "rep": 0,
     "explication": "Créé vide (le « drapeau ») : la tâche qui fait take bloque jusqu'au give de l'ISR (§4.3.2)."},
    {"chap": "4.3", "type": "qcm",
     "q": "Rendez-vous bilatéral entre deux tâches : combien de sémaphores, et quelle valeur initiale ?",
     "choix": ["1 sémaphore à 1", "2 sémaphores à 1", "2 sémaphores à 0", "1 sémaphore à 2"],
     "rep": 2,
     "explication": "Chaque tâche signale l'autre puis attend son signal : deux sémaphores vides (§4.3.3)."},
    {"chap": "4.3", "type": "qcm",
     "q": "Dans un rendez-vous, les deux tâches commencent par semTake puis semGive. Résultat ?",
     "choix": ["Ça marche", "Interblocage", "Famine d'une seule tâche", "Inversion de priorité"],
     "rep": 1,
     "explication": "Chacune attend un signal que l'autre ne peut plus envoyer : il faut d'abord signaler, ensuite attendre (§4.3.3)."},
    {"chap": "4.3", "type": "vf",
     "q": "On peut réaliser un rendez-vous bilatéral entre une tâche et une ISR.",
     "choix": VF, "rep": 1,
     "explication": "Faux : une ISR ne peut pas attendre (§4.3.3)."},
    {"chap": "4.3", "type": "qcm",
     "q": "Producteur/consommateur sur N cases : valeurs initiales de « vides » et « pleins » ?",
     "choix": ["vides = 0, pleins = N", "vides = N, pleins = 0", "vides = 1, pleins = 1", "vides = N, pleins = N"],
     "rep": 1,
     "explication": "N cases libres au départ, aucune donnée ; plus un mutex pour la manipulation du tampon (listing 4.2)."},
    {"chap": "4.3", "type": "vf",
     "q": "Avec un sémaphore BINAIRE de synchronisation, trois give successifs avant le take comptent pour trois événements.",
     "choix": VF, "rep": 1,
     "explication": "Faux : ils ne comptent que pour un. Un sémaphore COMPTEUR accumule les événements non traités (§4.3.2)."},
    {"chap": "4.3", "type": "qcm",
     "q": "Qu'apporte un mutex VxWorks (semMCreate) par rapport à un sémaphore binaire ?",
     "choix": ["Rien", "Un propriétaire, la reprise récursive et l'option SEM_INVERSION_SAFE (héritage de priorité)",
               "Il peut être pris par une ISR", "Il est plus rapide à créer"],
     "rep": 1,
     "explication": "Seule la tâche qui l'a pris peut le rendre ; SEM_INVERSION_SAFE active l'héritage de priorité (§4.3.1)."},
    {"chap": "4.4", "type": "qcm",
     "q": "Combien de places a une boîte aux lettres (mailbox) ?",
     "choix": ["0", "1", "N", "illimitée"],
     "rep": 1,
     "explication": "Une seule place (souvent un pointeur) ; la file de messages est une boîte à N places, gérée en FIFO (§4.4)."},
    {"chap": "4.4", "type": "vf",
     "q": "Une variable partagée synchronise les tâches en plus de leur faire échanger des données.",
     "choix": VF, "rep": 1,
     "explication": "Faux : la plus rapide, mais elle exige une protection et ne synchronise pas. Mailbox et file combinent les deux (§4.4)."},
    {"chap": "4.4", "type": "qcm",
     "q": "Quel service de mailbox lit SANS bloquer ?",
     "choix": ["POST", "PEND", "ACCEPT", "INIT"],
     "rep": 2,
     "explication": "POST dépose, PEND attend (avec timeout), ACCEPT lit sans bloquer (§4.4)."},
    {"chap": "4.5", "type": "qcm",
     "q": "Laquelle n'est PAS une condition de Coffman ?",
     "choix": ["Exclusion mutuelle", "Détention et attente", "Préemption des ressources", "Attente circulaire"],
     "rep": 2,
     "explication": "C'est l'ABSENCE de préemption des ressources qui est requise. Les 4 conditions doivent être réunies simultanément (§4.5)."},
    {"chap": "4.5", "type": "vf",
     "q": "Avec des ressources à un exemplaire, il y a interblocage si et seulement si le graphe d'allocation contient un cycle.",
     "choix": VF, "rep": 0,
     "explication": "Vrai (§4.5.1). Arc ressource → tâche = allouée, tâche → ressource = attend."},
    {"chap": "4.5", "type": "qcm",
     "q": "Solution d'interblocage la plus utilisée (et attendue au DS) ?",
     "choix": ["Augmenter les priorités", "Imposer un ordre global d'acquisition des ressources", "Ajouter de la RAM", "Masquer les IT"],
     "rep": 1,
     "explication": "On casse l'attente circulaire : toujours SPI avant MEM avant SD (« modifier deux lignes de code ») (§4.5.2)."},
    {"chap": "4.5", "type": "qcm",
     "q": "Prendre un sémaphore avec timeout et tout relâcher en cas d'échec casse quelle condition ? Quel risque ?",
     "choix": ["L'exclusion mutuelle ; famine", "La non-préemption ; livelock", "L'attente circulaire ; inversion", "Aucune"],
     "rep": 1,
     "explication": "On autorise la « préemption » des ressources ; attention au livelock (§4.5.2)."},
    {"chap": "4.5", "type": "qcm",
     "q": "Dîner des philosophes : quel sémaphore compteur évite l'interblocage ?",
     "choix": ["initialisé à 5", "initialisé à 4 (au plus 4 à table)", "initialisé à 1", "initialisé à 0"],
     "rep": 1,
     "explication": "Avec 4 philosophes pour 5 baguettes, l'attente circulaire est impossible. Autre solution : prendre toujours la plus petite baguette d'abord (§4.5.3)."},
    {"chap": "4.5", "type": "qcm",
     "q": "Quel protocole rend l'interblocage impossible sur monoprocesseur ?",
     "choix": ["L'héritage de priorité simple", "Le plafond de priorité (OCPP/ICPP)", "Le tourniquet", "FIFO"],
     "rep": 1,
     "explication": "Le protocole à plafond de priorité (§4.5.2, détaillé au chapitre 8)."},

    # ------------------------------------------------------------- Chapter 5
    {"chap": "5.1", "type": "qcm",
     "q": "Pourquoi malloc/free est-il déconseillé en temps réel ?",
     "choix": ["Trop lent en moyenne", "Fragmentation + temps de recherche non borné", "Interdit par POSIX", "Il masque les IT"],
     "rep": 1,
     "explication": "Assez d'octets libres mais pas de bloc contigu, et un temps qui dépend de l'historique (§5.1)."},
    {"chap": "5.1", "type": "qcm",
     "q": "La solution temps réel à l'allocation dynamique ?",
     "choix": ["Un ramasse-miettes", "Des pools de blocs de taille fixe (pré-partitionnement)", "La pagination", "Un tas plus grand"],
     "rep": 1,
     "explication": "OSMemCreate (µC/OS-II), memPartCreate (VxWorks) : allouer = retirer un bloc d'une liste chaînée, en temps constant, sans fragmentation (§5.1)."},
    {"chap": "5.1", "type": "vf",
     "q": "Une tâche ne doit être admise que si ses besoins mémoire « pic » peuvent être satisfaits.",
     "choix": VF, "rep": 0,
     "explication": "Vrai : il faut pouvoir satisfaire le besoin au pire moment (§5.1)."},
    {"chap": "5.2", "type": "qcm",
     "q": "Sous Linux, au lancement d'un programme, son code est…",
     "choix": ["entièrement copié en RAM", "seulement projeté dans l'espace virtuel (pages absentes)", "compilé", "verrouillé en RAM"],
     "rep": 1,
     "explication": "Mémoire chargée à la demande : le 1er accès à une page absente déclenche une faute de page, parfois des ms (§5.2)."},
    {"chap": "5.2", "type": "qcm",
     "q": "mlockall(MCL_CURRENT) seul…",
     "choix": ["verrouille les pages déjà projetées", "verrouille aussi les pages futures", "alloue la pile", "désactive le swap du système"],
     "rep": 0,
     "explication": "MCL_CURRENT : pages déjà projetées ; MCL_FUTURE : celles projetées plus tard. On met les deux (listing 5.1)."},
    {"chap": "5.2", "type": "qcm",
     "q": "Pourquoi « pré-toucher » la pile après mlockall(MCL_CURRENT | MCL_FUTURE) ?",
     "choix": ["Pour l'effacer", "Parce que les pages de pile ne sont allouées qu'au premier accès", "Pour la rendre réentrante", "C'est inutile"],
     "rep": 1,
     "explication": "On parcourt un tableau local de la taille max prévue, une écriture tous les 4096 octets (§5.2)."},
    {"chap": "5.2", "type": "qcm",
     "q": "mlockall() échoue avec EPERM/ENOMEM. Cause probable ?",
     "choix": ["Mauvaise priorité", "Limite RLIMIT_MEMLOCK atteinte (ulimit -l) ou mémoire insuffisante", "Pas de MMU", "Le noyau est préemptible"],
     "rep": 1,
     "explication": "§5.2 : l'appel peut échouer si la mémoire est insuffisante ou si la limite du processus est atteinte."},
    {"chap": "5.3", "type": "qcm",
     "q": "Premier critère de choix d'un RTOS cité par le cours ?",
     "choix": ["Le prix", "La latence d'interruption", "Le nombre de pilotes", "La taille du code source"],
     "rep": 1,
     "explication": "Performances temporelles : latence d'IT, temps de changement de tâche, services bornés (tab. 5.1, §3.8)."},
    {"chap": "5.3", "type": "qcm",
     "q": "Système critique : quelle latence d'interruption préférer ?",
     "choix": ["moyenne 2 µs, max 400 µs", "constante 20 µs", "moyenne 1 µs, max inconnu", "peu importe"],
     "rep": 1,
     "explication": "En temps réel strict seule la valeur MAXIMALE compte (§5.3, encadré « Valeur moyenne ou maximale ? »)."},
    {"chap": "5.3", "type": "vf",
     "q": "Les benchmarks montrent qu'un RTOS l'emporte sur tous les critères.",
     "choix": VF, "rep": 1,
     "explication": "Faux : chacun est meilleur sur certains services ; il faut mesurer ceux dont l'application a besoin (§5.3)."},
    {"chap": "5.4", "type": "qcm",
     "q": "Quelle norme assure la portabilité ENTRE RTOS ?",
     "choix": ["ARINC 653", "POSIX 1003.1b (temps réel) et 1003.1c (pthreads)", "DO-178C", "AADL"],
     "rep": 1,
     "explication": "sched_setscheduler, sem_t, mq_send, timer_create, clock_nanosleep… ; entre matériels, c'est le BSP (§5.4)."},

    # ------------------------------------------------------------- Chapter 6
    {"chap": "6.1", "type": "qcm",
     "q": "Sous Linux SCHED_FIFO, quelle est la priorité la plus haute ?",
     "choix": ["0", "1", "99", "-20"],
     "rep": 2,
     "explication": "Priorités statiques 1 à 99, 99 = la plus haute (fig. 6.1)."},
    {"chap": "6.1", "type": "qcm",
     "q": "Sous VxWorks, quelle est la priorité la plus haute ?",
     "choix": ["0", "99", "255", "1"],
     "rep": 0,
     "explication": "VxWorks / µC/OS-II / théorie : petite valeur = haute priorité (0 à 255). FreeRTOS, Linux, Ada : l'inverse (Notations, « Sens des priorités »)."},
    {"chap": "6.1", "type": "qcm",
     "q": "Dans quel OS une GRANDE valeur numérique signifie-t-elle une priorité HAUTE ?",
     "choix": ["VxWorks", "µC/OS-II", "FreeRTOS", "La théorie de Liu"],
     "rep": 2,
     "explication": "FreeRTOS, Linux SCHED_FIFO et Ada : grande valeur = plus prioritaire. Toujours vérifier la convention de l'énoncé (Notations)."},
    {"chap": "6.1", "type": "qcm",
     "q": "Différence entre SCHED_FIFO et SCHED_RR ?",
     "choix": ["RR n'a pas de priorités", "RR ajoute un tourniquet par quantum à l'intérieur d'un même niveau de priorité",
               "FIFO partage équitablement", "RR est du temps partagé"],
     "rep": 1,
     "explication": "En RR, une tâche garde le CPU au plus un quantum (sched_rr_get_interval) puis passe en fin de file de son niveau (§6.1)."},
    {"chap": "6.1", "type": "qcm",
     "q": "Une tâche SCHED_FIFO est préemptée par une plus prioritaire. Où est-elle replacée ?",
     "choix": ["En fin de file de son niveau", "En tête de file de son niveau", "En SCHED_OTHER", "Elle est tuée"],
     "rep": 1,
     "explication": "Préemptée : reste en tête. Bloquée puis de nouveau prête : en fin de file. sched_setscheduler/sched_setparam la replace en tête (§6.1)."},
    {"chap": "6.1", "type": "vf",
     "q": "Une tâche SCHED_FIFO qui se bloque puis redevient prête est placée en tête de file de son niveau.",
     "choix": VF, "rep": 1,
     "explication": "Faux : en FIN de file. C'est la tâche PRÉEMPTÉE qui reste en tête (§6.1)."},
    {"chap": "6.1", "type": "qcm",
     "q": "SCHED_OTHER, c'est…",
     "choix": ["du temps réel à priorité fixe", "du temps partagé équitable (priorité statique 0, nice -20 à +19)", "EDF", "des tâches de fond uniquement"],
     "rep": 1,
     "explication": "Pour les processus interactifs non temps réel ; nice -20 = plus favorable, +19 = moins (§6.1)."},
    {"chap": "6.1", "type": "qcm",
     "q": "Que vaut par défaut /proc/sys/kernel/sched_rt_runtime_us ?",
     "choix": ["1000000", "950000", "100000", "500000"],
     "rep": 1,
     "explication": "950000 µs par seconde : 5 % du temps restent aux tâches non temps réel. Garde-fou contre une boucle infinie à prio 99, mais source de gigue (§6.1)."},
    {"chap": "6.1", "type": "qcm",
     "q": "Quelle commande lance ./mesure en SCHED_FIFO priorité 99 ?",
     "choix": ["nice -n 99 ./mesure", "chrt -f 99 ./mesure", "chrt -r 99 ./mesure", "renice 99 ./mesure"],
     "rep": 1,
     "explication": "chrt -f = FIFO, chrt -r = RR, chrt -p PID affiche la politique (§6.1)."},
    {"chap": "6.1", "type": "qcm",
     "q": "Quel appel cède le processeur SANS se bloquer ?",
     "choix": ["sched_yield()", "sched_setparam()", "nice()", "sleep(0) obligatoirement"],
     "rep": 0,
     "explication": "Tab. 6.1 (Blaess) : sched_yield() cède le processeur sans se bloquer."},
    {"chap": "6.1", "type": "vf",
     "q": "Depuis Linux 2.6.12, un processus non privilégié peut fixer une priorité temps réel, jusqu'à RLIMIT_RTPRIO.",
     "choix": VF, "rep": 0,
     "explication": "Vrai ; avant 2.6.12, seul un processus privilégié le pouvait (§6.1)."},
    {"chap": "6.2", "type": "qcm",
     "q": "Par quoi CFS a-t-il été remplacé dans le noyau 6.6 (2023) ?",
     "choix": ["L'ordonnanceur O(1)", "EEVDF", "BFS", "SCHED_DEADLINE"],
     "rep": 1,
     "explication": "EEVDF = Earliest Eligible Virtual Deadline First (§6.2)."},
    {"chap": "6.2", "type": "vf",
     "q": "Les évolutions O(1), CFS, EEVDF ont profondément changé SCHED_FIFO et SCHED_RR.",
     "choix": VF, "rep": 1,
     "explication": "Faux : elles concernent le temps partagé ; FIFO/RR restent des ordonnanceurs à priorités fixes très simples, comme le veut la théorie (§6.2)."},
    {"chap": "6.3", "type": "qcm",
     "q": "Sur quoi juge-t-on un système temps réel (Blaess) ?",
     "choix": ["La moyenne des latences", "La distribution des latences et surtout son maximum, sous forte charge",
               "Le débit", "La latence à vide"],
     "rep": 1,
     "explication": "Fig. 6.2 : la moyenne vaut 1000 µs partout, seule la plage [min, max] distingue un comportement temps réel (§6.3)."},
    {"chap": "6.3", "type": "qcm",
     "q": "Timer 1 kHz sous charge : max mesuré en SCHED_FIFO 99 vs temps partagé ?",
     "choix": ["1048 µs vs 4234 µs", "1000 µs vs 1001 µs", "4234 µs vs 1048 µs", "identiques"],
     "rep": 0,
     "explication": "Tab. 6.2 : FIFO 99 chargé = pire cas +48 µs, temps partagé chargé = +3234 µs (§6.3)."},
    {"chap": "6.3", "type": "vf",
     "q": "Sur un noyau standard, une tâche SCHED_FIFO 99 est insensible à toute activité du système.",
     "choix": VF, "rep": 1,
     "explication": "Faux : peu sensible aux tâches en temps partagé, mais sensible au noyau (appels système longs, traitement des IT) (§6.3)."},
    {"chap": "6.3", "type": "qcm",
     "q": "Outil standard actuel pour mesurer les latences d'un Linux temps réel ?",
     "choix": ["top", "cyclictest (rt-tests)", "valgrind", "perf stat"],
     "rep": 1,
     "explication": "cyclictest, de la suite rt-tests (§6.3)."},

    # ------------------------------------------------- Chapter 6.4 to 6.8
    {"chap": "6.4", "type": "qcm",
     "q": "DS 2020-2021 : un processus utilisateur sur un noyau Linux NON préemptible peut-il être préempté "
          "par un autre processus utilisateur ?",
     "choix": ["Non, jamais : le noyau n'est pas préemptible",
               "Oui en mode utilisateur ; pendant un appel système, la préemption attend le retour en mode utilisateur",
               "Oui, à tout instant, même au milieu d'un appel système",
               "Seulement s'il appelle sched_yield()"],
     "rep": 1,
     "explication": "L'ordonnancement des processus a toujours été préemptif. Ce qui n'est pas préemptible, "
                    "c'est l'exécution en mode noyau : la préemption est différée au retour en mode utilisateur "
                    "(§6.4, encadré « Ne pas confondre »)."},
    {"chap": "6.4", "type": "qcm",
     "q": "DS 2020-2021 : différence entre un noyau Linux préemptible et un noyau non préemptible ?",
     "choix": ["Préemptible : le code noyau (appel système, traitement d'IT) peut être interrompu pour élire une tâche plus prioritaire",
               "Préemptible : les processus utilisateur deviennent préemptibles",
               "Non préemptible : aucune interruption n'est servie",
               "Préemptible : l'ordonnanceur passe en EDF"],
     "rep": 0,
     "explication": "Les processus utilisateur ont toujours été préemptibles ; la différence porte sur le code "
                    "exécuté en mode noyau. Non préemptible : une tâche RT réveillée attend la fin de l'appel "
                    "système (fig. 6.3, §6.4)."},
    {"chap": "6.4", "type": "qcm",
     "q": "Niveau « Preemptible kernel » : où le code noyau reste-t-il NON préemptible ?",
     "choix": ["Nulle part", "Dans les sections sous spinlock ou avec IT masquées",
               "Dans tous les appels système", "Seulement dans les pilotes réseau"],
     "rep": 1,
     "explication": "Le code noyau est préemptible partout sauf sous spinlock ou IT masquées. Le « Fully "
                    "preemptible » vient de PREEMPT_RT (§6.4)."},
    {"chap": "6.4", "type": "vf",
     "q": "Noyau non préemptible : une tâche SCHED_FIFO 99 réveillée pendant l'appel système d'un processus "
          "moins prioritaire attend la fin de cet appel système.",
     "choix": VF, "rep": 0,
     "explication": "Vrai : latence = fin de l'appel système (fig. 6.3 a). Avec un noyau préemptible, elle "
                    "préempte au prochain point autorisé (§6.4)."},
    {"chap": "6.5", "type": "qcm",
     "q": "Traitement d'une IT sous Linux : qu'est-ce qui s'exécute tout de suite, le plus vite possible ?",
     "choix": ["La top half (acquitter, copier la trame, planifier la suite)",
               "La bottom half (softirq, tasklet, workqueue)",
               "Toute la pile IP", "Le processus destinataire"],
     "rep": 0,
     "explication": "Top half immédiate ; bottom half différée, IT démasquées (§6.5, exemple du ping)."},
    {"chap": "6.5", "type": "qcm",
     "q": "Noyau standard : une tâche chrt -f 99 prend des retards de plusieurs ms sous trafic réseau intense. Pourquoi ?",
     "choix": ["Les softirqs réseau s'exécutent avant tout processus, même SCHED_FIFO 99",
               "Le garde-fou sched_rt_runtime_us", "Le quantum de SCHED_RR",
               "Une inversion de priorité sur un mutex"],
     "rep": 0,
     "explication": "Les softirqs passent avant tout processus. Solutions : PREEMPT_RT (IT threadées) ou "
                    "co-noyau (§6.5, exercice 8.4)."},
    {"chap": "6.6", "type": "qcm",
     "q": "Avec PREEMPT_RT, où s'exécute l'essentiel du traitement d'une interruption ?",
     "choix": ["Dans un thread noyau SCHED_FIFO, priorité 50 par défaut (réglable avec chrt)",
               "Dans l'ISR, IT masquées", "Dans un processus SCHED_OTHER", "Dans le co-noyau"],
     "rep": 0,
     "explication": "IT threadées : le thread d'IT se place dans l'échelle des priorités comme une tâche, "
                    "comme le veut l'analyse RM/DM (fig. 6.4, §6.6)."},
    {"chap": "6.6", "type": "qcm",
     "q": "Sous PREEMPT_RT, les spinlocks deviennent des rt_mutex. Quel protocole du ch. 8 implantent-ils ?",
     "choix": ["L'héritage de priorité (PIP)", "Le plafond immédiat (ICPP)", "Aucun", "Le protocole non préemptif"],
     "rep": 0,
     "explication": "Mutex à héritage de priorité : un verrou devenu préemptible doit borner l'inversion de "
                    "priorité (§6.6, TD 6)."},
    {"chap": "6.6", "type": "vf",
     "q": "Pour profiter de PREEMPT_RT, il faut réécrire l'application avec une API spécifique.",
     "choix": VF, "rep": 1,
     "explication": "Faux : l'API POSIX est inchangée ; PREEMPT_RT est dans le noyau officiel depuis 6.12 "
                    "(fin 2024). C'est Xenomai qui impose son API ou une skin (tab. 6.3)."},
    {"chap": "6.7", "type": "qcm",
     "q": "DS 2020-2021 : sur Xenomai, une tâche utilisateur Linux peut-elle s'exécuter alors qu'une tâche "
          "ordonnancée par le Nucleus est prête ?",
     "choix": ["Oui, si elle est plus prioritaire",
               "Non : Linux entier est la tâche de plus basse priorité du co-noyau",
               "Oui : Linux et le Nucleus se partagent le processeur en tourniquet",
               "Seulement sur un noyau PREEMPT_RT"],
     "rep": 1,
     "explication": "Linux ne reçoit le processeur que si aucune tâche du domaine temps réel n'est prête. Une "
                    "tâche Xenomai en mode secondaire n'est plus, à ce moment, une tâche du Nucleus (§6.7)."},
    {"chap": "6.7", "type": "qcm",
     "q": "Une tâche Xenomai appelle printf() dans sa boucle. Conséquence ?",
     "choix": ["Aucune", "Elle passe en mode secondaire, ordonnancée par Linux, et perd ses garanties",
               "Elle est tuée par le Nucleus", "Elle passe en mode primaire"],
     "rep": 1,
     "explication": "printf est un appel système Linux : mode secondaire jusqu'au retour en mode primaire "
                    "(§6.7, exercice 8.6)."},
    {"chap": "6.7", "type": "qcm",
     "q": "Quelle couche fait circuler chaque interruption le long d'un pipeline de domaines (temps réel d'abord) ?",
     "choix": ["ADEOS / I-pipe (aujourd'hui Dovetail)", "RTDM", "CFS", "cyclictest"],
     "rep": 0,
     "explication": "ADEOS (Karim Yaghmour) : RTAI s'appuie dessus dès 2001 pour contourner le brevet de "
                    "RTLinux. RTDM = interface de pilotes temps réel de Xenomai (§6.7)."},
    {"chap": "6.8", "type": "qcm",
     "q": "Quelle solution impose une API spécifique (ou une skin) et des pilotes RTDM ?",
     "choix": ["Le noyau standard", "Linux-rt (PREEMPT_RT)", "Le co-noyau (Xenomai)", "Aucune"],
     "rep": 2,
     "explication": "Tab. 6.3 : PREEMPT_RT ne change pas le code ; le co-noyau isole les tâches de Linux au "
                    "prix d'une API spécifique (§6.8)."},
    {"chap": "6.8", "type": "vf",
     "q": "Au TP, 10^5 fronts mesurés donnent un maximum de 32 µs : la latence est donc garantie ≤ 32 µs.",
     "choix": VF, "rep": 1,
     "explication": "Faux : une mesure n'est pas une borne. Elle dépend de la charge testée ; on compare des "
                    "maxima sous forte charge CPU ET IT, jamais des moyennes (§6.8, « À retenir »)."},

    # ------------------------------------------------------------- Chapter 7
    {"chap": "7.2", "type": "vf",
     "q": "U ≤ 1 suffit à garantir l'ordonnançabilité, quel que soit l'algorithme.",
     "choix": VF, "rep": 1,
     "explication": "Faux : U ≤ 1 est une condition NÉCESSAIRE pour tout algorithme ; elle n'est suffisante que "
                    "pour EDF/LST avec D = T (§7.2, formulaire)."},
    {"chap": "7.3.1", "type": "vf",
     "q": "Sous RM, si U > U_RM(n), le système n'est pas ordonnançable.",
     "choix": VF, "rep": 1,
     "explication": "Faux : le test de Liu et Layland est suffisant, pas nécessaire ; au-dessus il ne conclut "
                    "pas. Ex. : τ1(4,1), τ2(5,2), τ3(20,5), U = 0,9 > 0,780, et pourtant ordonnançable (fig. 7.2)."},
    {"chap": "7.3.1", "type": "qcm",
     "q": "Tâches simplement périodiques (chaque période divise les plus grandes) sous RM : la borne devient…",
     "choix": ["ln 2", "0,828", "1", "n(2^(1/n) − 1)"],
     "rep": 2,
     "explication": "Avec des périodes harmoniques, RM ordonnance jusqu'à U = 1 (§7.3.1)."},
    {"chap": "7.3.2", "type": "qcm",
     "q": "DM échoue sur un système (priorités fixes, D ≤ T). Que peut-on dire ?",
     "choix": ["RM peut encore réussir", "Aucune affectation de priorités fixes ne réussit",
               "EDF échoue aussi", "Il suffit d'inverser deux priorités"],
     "rep": 1,
     "explication": "DM est optimal parmi les priorités fixes quand D ≤ T : si DM échoue, RM échoue. EDF peut "
                    "encore réussir (§7.3.2)."},
    {"chap": "7.3.3", "type": "qcm",
     "q": "EDF, τ1(2; 0,9) et τ2(5; 2,3) : à t = 4, un job de τ1 (échéance 6) arrive pendant τ2 (échéance 5). Que se passe-t-il ?",
     "choix": ["τ1 préempte τ2 : sa période est plus courte", "τ2 continue : son échéance est plus proche",
               "Les deux alternent à chaque tick", "τ2 est abandonné"],
     "rep": 1,
     "explication": "EDF compare les échéances absolues (5 < 6). Sous RM, τ1 aurait préempté (fig. 7.4, §7.3.3)."},
    {"chap": "7.3.4", "type": "qcm",
     "q": "LST : que devient la laxité du job EN COURS d'exécution d'un tick au suivant ?",
     "choix": ["Elle reste constante", "Elle diminue d'une unité", "Elle augmente d'une unité", "Elle devient nulle"],
     "rep": 0,
     "explication": "L = d − t − C_rest : t et C_rest baissent ensemble. Celle des jobs en attente diminue d'une "
                    "unité par unité de temps (§7.3.4)."},
    {"chap": "7.3.4", "type": "qcm",
     "q": "Pourquoi LST est-il rarement implanté, alors qu'il est optimal ?",
     "choix": ["Il n'est pas optimal en monoprocesseur",
               "Laxités à recalculer à chaque tick, et préemptions en rafale quand elles sont voisines (thrashing)",
               "Il ne gère pas D < T", "Il impose des priorités fixes"],
     "rep": 1,
     "explication": "EDF a la même optimalité à moindre coût (exercice 8.8, §7.3.4)."},
    {"chap": "7.3.5", "type": "qcm",
     "q": "Pourquoi les RTOS préfèrent-ils RM/DM à EDF ?",
     "choix": ["EDF ordonnance moins de systèmes",
               "En surcharge, EDF est moins prévisible (effet domino) et plus coûteux",
               "RM est optimal parmi tous les algorithmes", "EDF n'est pas préemptif"],
     "rep": 1,
     "explication": "Avec des priorités fixes, la tâche la plus prioritaire est toujours servie (§7.3.5)."},
    {"chap": "7.4", "type": "qcm",
     "q": "Priorités fixes : quand une tâche atteint-elle son pire temps de réponse (instant critique) ?",
     "choix": ["Quand elle est activée en même temps que toutes les tâches plus prioritaires",
               "Quand elle est seule", "À la fin de l'hyperpériode", "Quand U = 1"],
     "rep": 0,
     "explication": "Théorème de Liu (6.5) : c'est l'hypothèse de l'analyse des temps de réponse, test exact "
                    "pour des tâches synchrones (§7.4)."},
    {"chap": "7.5", "type": "qcm",
     "q": "Quel serveur peut s'exécuter en fin de période puis aussitôt en début de la suivante (« double impact ») ?",
     "choix": ["Le serveur ajournable", "Le serveur par scrutation", "Le serveur sporadique", "La tâche de fond"],
     "rep": 0,
     "explication": "Il garde son budget toute la période : terme C_S supplémentaire dans w_i(t) (éq. 7.2). Le "
                    "sporadique, lui, s'analyse comme une tâche (T_S, C_S) (§7.5.2)."},
    {"chap": "7.5.3", "type": "qcm",
     "q": "Test d'acceptation, Δ = 0,6 ; S1 (t = 2, C = 2, d = 12) déjà acceptée. S2 arrive à t = 4 avec C = 1,5 et d = 9. Décision ?",
     "choix": ["Acceptée : 1,5/5 = 0,3 ≤ 0,4", "Refusée : 0,3 + 0,2 = 0,5 > 0,4",
               "Acceptée : 0,5 ≤ 1", "Refusée : 1,5 > 9 − 4"],
     "rep": 1,
     "explication": "C/(d − t) + Δs ≤ 1 − Δ : 1,5/5 + 0,2 = 0,5 > 0,4. Avec d = 14 : 0,15 + 0,2 = 0,35, acceptée "
                    "(exemple du §7.5.3)."},
    {"chap": "7.5.3", "type": "vf",
     "q": "Le test d'acceptation refuse une sporadique, mais la simulation EDF montre qu'elle aurait tenu : le test est faux.",
     "choix": VF, "rep": 1,
     "explication": "Faux : le test est suffisant, pas nécessaire. Il ne se trompe jamais dans l'autre sens : "
                    "une tâche acceptée tient son échéance (TD 7)."},

    # ------------------------------------------------------------- Chapter 8
    {"chap": "8.2", "type": "qcm",
     "q": "Quand l'inversion de priorité devient-elle NON bornée ?",
     "choix": ["Quand des jobs de priorité intermédiaire, qui n'utilisent pas la ressource, prolongent l'attente",
               "Dès qu'il y a une section critique", "Quand la section critique est longue",
               "Jamais sur monoprocesseur"],
     "rep": 0,
     "explication": "Attendre la fin d'une section critique est inévitable ; les intermédiaires rendent "
                    "l'attente non bornée (fig. 8.1, §8.2)."},
    {"chap": "8.2", "type": "qcm",
     "q": "Mars Pathfinder (1997) se réinitialisait en boucle. Correction appliquée à distance ?",
     "choix": ["Activer l'héritage de priorité sur le mutex en cause", "Changer de RTOS",
               "Augmenter la fréquence du tick", "Désactiver le chien de garde"],
     "rep": 0,
     "explication": "Inversion de priorité non bornée sous VxWorks ; un seul paramètre changé : "
                    "SEM_INVERSION_SAFE (§8.2, TD 8)."},
    {"chap": "8.3", "type": "vf",
     "q": "L'héritage de priorité (PIP, SEM_INVERSION_SAFE) empêche l'interblocage.",
     "choix": VF, "rep": 1,
     "explication": "Faux : deux jobs qui prennent S1 et S2 dans des ordres opposés s'interbloquent sous PIP. "
                    "OCPP et ICPP l'empêchent (fig. 8.4, §8.4.3)."},
    {"chap": "8.3", "type": "qcm",
     "q": "Avec PIP, combien de fois un job peut-il être bloqué ?",
     "choix": ["Au plus une fois", "Plusieurs : une par ressource ou par job moins prioritaire (blocage en chaîne)",
               "Jamais", "Exactement deux fois"],
     "rep": 1,
     "explication": "D'où B_i grand et pénible à calculer. OCPP/ICPP : au plus une section critique (§8.3)."},
    {"chap": "8.3", "type": "vf",
     "q": "Avec PIP, un job qui n'utilise aucune ressource peut quand même être bloqué.",
     "choix": VF, "rep": 0,
     "explication": "Vrai : blocage par héritage, quand un job moins prioritaire a hérité d'une priorité "
                    "supérieure à la sienne (§8.3)."},
    {"chap": "8.4.1", "type": "qcm",
     "q": "OCPP : une tâche obtient une ressource LIBRE si…",
     "choix": ["sa priorité courante est strictement supérieure au plafond système (ressources tenues par les autres)",
               "la ressource est libre (protocole glouton)",
               "sa priorité est ≥ au plafond de la ressource demandée",
               "aucune autre tâche n'est prête"],
     "rep": 0,
     "explication": "OCPP est non glouton : ce refus anticipé (blocage par évitement) empêche l'interblocage "
                    "et le blocage multiple (§8.4.1)."},
    {"chap": "8.4.2", "type": "vf",
     "q": "Avec ICPP, une tâche ne se bloque jamais au moment de demander une ressource.",
     "choix": VF, "rep": 0,
     "explication": "Vrai : le détenteur s'exécute au plafond, donc toute tâche qui pourrait la vouloir ne "
                    "démarre pas. Le blocage a lieu avant le démarrage (§8.4.2)."},
    {"chap": "8.4.2", "type": "qcm",
     "q": "Quel attribut de mutex POSIX met en œuvre ICPP ?",
     "choix": ["PTHREAD_PRIO_INHERIT", "PTHREAD_PRIO_PROTECT avec pthread_mutexattr_setprioceiling",
               "PTHREAD_PRIO_NONE", "SCHED_FIFO"],
     "rep": 1,
     "explication": "PRIO_PROTECT = plafond (ICPP) ; PRIO_INHERIT = héritage (PIP), comme SEM_INVERSION_SAFE "
                    "de VxWorks (§8.4.2, annexe B)."},
    {"chap": "8.4.2", "type": "qcm",
     "q": "Linux : threads SCHED_FIFO de priorités 30, 55 et 72 partagent un mutex PTHREAD_PRIO_PROTECT. Plafond ?",
     "choix": ["30", "55", "72", "99"],
     "rep": 2,
     "explication": "Plus haute priorité des utilisateurs ; sous POSIX, la plus haute est le plus GRAND nombre "
                    "(TD 8, « Des protocoles aux API »)."},
    {"chap": "8.5", "type": "qcm",
     "q": "NPP (taskLock) : la tâche la plus prioritaire, qui n'utilise aucune ressource, peut-elle avoir B_1 > 0 ?",
     "choix": ["Non", "Oui : n'importe quelle section critique d'une tâche moins prioritaire la retarde",
               "Seulement avec PIP", "Oui, mais d'un tick au plus"],
     "rep": 1,
     "explication": "NPP : B_i = max des sections critiques des tâches moins prioritaires, quelle que soit la "
                    "ressource (§8.5)."},
    {"chap": "8.6", "type": "qcm",
     "q": "Tab. 8.1 : quels protocoles exigent de connaître à l'avance les ressources de chaque tâche ?",
     "choix": ["NPP", "PIP", "OCPP et ICPP", "Aucun"],
     "rep": 2,
     "explication": "Il faut calculer les plafonds hors ligne, avec des priorités fixes (§8.4, tab. 8.1)."},
    {"chap": "8.6", "type": "qcm",
     "q": "Au DS, sur un chronogramme avec ressources, qu'est-ce qui rapporte les points ?",
     "choix": ["La priorité courante, le plafond système (OCPP), les instants et la cause de chaque blocage",
               "Seulement les échéances manquées", "Les laxités", "La valeur de U"],
     "rep": 0,
     "explication": "Encadré « Pour le DS » du §8.6 : blocage direct, par héritage ou par évitement."},
]


# ---------------------------------------------------------------------------
# Random generators for "calcul" questions
# ---------------------------------------------------------------------------

def _fmt(x):
    """Format a number the French way, without useless decimals."""
    if abs(x - round(x)) < 1e-9:
        return str(int(round(x)))
    return f"{x:.4g}".replace(".", ",")


def _numeric_choices(answer, distractors, rng, step=1.0):
    """Return 4 distinct numeric candidates including the answer."""
    values = [answer]
    shown = {_fmt(answer)}
    for d in distractors:
        if len(values) == 4:
            break
        if d > 0 and _fmt(d) not in shown:
            values.append(d)
            shown.add(_fmt(d))
    k = 1
    while len(values) < 4:
        cand = answer + rng.choice([-1, 1]) * k * step
        if cand > 0 and _fmt(cand) not in shown:
            values.append(cand)
            shown.add(_fmt(cand))
        k += 1
    rng.shuffle(values)
    return values


def gen_interrupt_budget(rng):
    mask = rng.choice([5, 8, 10, 12, 15, 20, 25])
    vec = rng.choice([0.5, 1, 1.5])
    enter = rng.choice([2, 2.5, 3, 4])
    isr = rng.choice([4, 5, 6, 8, 10])
    leave = rng.choice([3, 4, 5])
    latency = mask + vec
    response = latency + enter
    start = response + isr + leave
    what = rng.choice(["latence", "réponse", "tâche"])
    base = (f"Noyau préemptif : IT masquées au plus {_fmt(mask)} µs, branchement sur le vecteur {_fmt(vec)} µs, "
            f"sauvegarde du contexte + OSIntEnter() {_fmt(enter)} µs, ISR utile {_fmt(isr)} µs, "
            f"OSIntExit() + restauration {_fmt(leave)} µs. ")
    if what == "latence":
        q = base + "Latence d'interruption (µs) ?"
        ans = latency
        dis = [response, mask, latency + isr]
        expl = f"Latence = masquage max + branchement = {_fmt(mask)} + {_fmt(vec)} = {_fmt(latency)} µs (§3.8)."
    elif what == "réponse":
        q = base + "Temps de réponse à l'interruption (µs) ?"
        ans = response
        dis = [latency, response + isr, mask + enter]
        expl = (f"Réponse = latence + sauvegarde/OSIntEnter = {_fmt(latency)} + {_fmt(enter)} = {_fmt(response)} µs : "
                "début du code utile de l'ISR (§3.8).")
    else:
        q = base + "L'ISR réveille une tâche plus prioritaire : au plus combien de µs après l'événement démarre-t-elle ?"
        ans = start
        dis = [response + isr, start - vec, latency + isr + leave]
        expl = (f"Réponse {_fmt(response)} + ISR {_fmt(isr)} + recovery {_fmt(leave)} = {_fmt(start)} µs "
                "(exemple « budget de réactivité », §3.8).")
    return q, ans, _numeric_choices(ans, dis, rng, step=0.5), expl


def gen_major_cycle(rng):
    periods = rng.choice([(4, 8, 16), (5, 10, 20), (4, 6, 12), (6, 8, 12), (10, 15, 30),
                          (4, 10, 20), (5, 8, 20), (6, 9, 18), (3, 4, 6), (10, 25, 50)])
    major = math.lcm(*periods)
    minor = math.gcd(*periods)
    if rng.random() < 0.6:
        q = f"Exécutif cyclique, tâches de périodes {', '.join(map(str, periods))} ms. Cycle majeur (ms) ?"
        ans = major
        dis = [sum(periods), max(periods) if max(periods) != major else major * 2, min(periods), periods[0] * periods[1]]
        expl = f"Cycle majeur = ppcm({', '.join(map(str, periods))}) = {major} ms (§2.1)."
    else:
        q = (f"Exécutif cyclique, périodes {', '.join(map(str, periods))} ms, trame mineure de {minor} ms. "
             "Combien de trames mineures par cycle majeur ?")
        ans = major // minor
        dis = [len(periods), major, ans * 2, max(1, ans // 2)]
        expl = f"ppcm = {major} ms, donc {major} / {minor} = {ans} trames mineures (§2.1, fig. 2.2)."
    return q, ans, _numeric_choices(ans, dis, rng), expl


def gen_delay_bounds(rng):
    tick = rng.choice([1, 2, 4, 5, 10, 20])
    n = rng.randint(2, 6)
    kind = rng.choice(["min", "max", "atleast"])
    if kind == "min":
        q = f"Tick de {tick} ms. delay({n}) rend la tâche prête au plus tôt après combien de ms (environ) ?"
        ans = (n - 1) * tick
        dis = [n * tick, (n + 1) * tick, n * tick / 2]
        expl = f"delay(n) attend entre (n-1) et n ticks : au plus tôt ({n}-1) × {tick} = {ans} ms (§3.9.1)."
    elif kind == "max":
        q = f"Tick de {tick} ms. delay({n}) rend la tâche prête au plus tard après combien de ms ?"
        ans = n * tick
        dis = [(n - 1) * tick, (n + 1) * tick, 2 * n * tick]
        expl = f"Entre (n-1) et n ticks : au plus tard {n} × {tick} = {ans} ms, puis il faut encore obtenir le CPU (§3.9.1)."
    else:
        wait = n * tick
        q = f"Tick de {tick} ms. Combien de ticks passer à delay() pour attendre AU MOINS {wait} ms ?"
        ans = n + 1
        dis = [n, n - 1, n + 2]
        expl = f"{wait} ms = {n} ticks ; pour attendre au moins n ticks, demander n+1 = {ans} (§3.9.1)."
    return q, ans, _numeric_choices(ans, dis, rng, step=tick if kind != "atleast" else 1), expl


def gen_rt_runtime(rng):
    runtime = rng.choice([950000, 900000, 800000, 990000, 750000, 980000])
    if rng.random() < 0.5:
        q = (f"sched_rt_runtime_us = {runtime} (période 1000000 µs). "
             "Quel pourcentage du temps est réservé aux tâches NON temps réel ?")
        ans = round(100 - runtime / 10000, 2)
        dis = [runtime / 10000, 5 if ans != 5 else 10, 100 - ans / 2]
        expl = (f"{runtime} µs sur 1 s pour FIFO/RR, donc {_fmt(ans)} % restent aux autres. "
                "Défaut : 950000, soit 5 % (§6.1).")
    else:
        q = (f"sched_rt_runtime_us = {runtime}. Combien de ms par seconde les tâches SCHED_FIFO/RR "
             "peuvent-elles consommer au maximum ?")
        ans = runtime / 1000
        dis = [1000, 1000 - ans, ans / 10]
        expl = f"{runtime} µs = {_fmt(ans)} ms par seconde ; défaut 950 ms (§6.1, garde-fou du noyau)."
    return q, ans, _numeric_choices(ans, dis, rng, step=5), expl


def gen_tick_overhead(rng):
    cost = rng.choice([2, 4, 5, 6, 8, 10])
    freq = rng.choice([100, 250, 1000, 2000])
    ans = round(cost * freq / 1e6 * 100, 3)
    q = f"L'ISR du tick coûte {cost} µs. Quelle part du CPU (%) consomme-t-elle à {freq} Hz ?"
    dis = [ans * 10, ans / 10, cost * freq / 1000]
    expl = (f"{cost} µs × {freq} /s = {_fmt(cost * freq)} µs par seconde, soit {_fmt(ans)} % : "
            "surcoût proportionnel à la fréquence du tick (§3.9).")
    return q, ans, _numeric_choices(ans, dis, rng, step=max(ans / 2, 0.01)), expl


def gen_drift(rng):
    period = rng.choice([10, 20, 50, 100])
    comp = rng.choice([1, 2, 3, 5, 8])
    count = rng.choice([10, 100])
    ans = count * (period + comp)
    q = (f"for(;;){{ calcul(); vTaskDelay({period} ms); }} avec un calcul de {comp} ms (gigue négligée). "
         f"Date (ms) du début de la {count + 1}e exécution, la 1re démarrant à 0 ?")
    dis = [count * period, count * (period - comp), (count + 1) * (period + comp)]
    expl = (f"Délai relatif : période réelle T + C = {period + comp} ms, donc {count} × {period + comp} = {ans} ms. "
            f"vTaskDelayUntil donnerait {count * period} ms (§3.9.2).")
    return q, ans, _numeric_choices(ans, dis, rng, step=period), expl


def gen_sem_init(rng):
    n = rng.randint(2, 9)
    kind = rng.choice(["pool", "pleins", "vides"])
    if kind == "pool":
        q = f"Un sémaphore compteur gère {n} tampons DMA identiques. Valeur initiale ?"
        ans = n
        dis = [0, 1, n - 1]
        expl = f"Un sémaphore initialisé à N gère N ressources identiques : {n} (§4.3.4)."
    elif kind == "pleins":
        q = f"Producteur/consommateur sur un tampon de {n} cases : valeur initiale du sémaphore « pleins » ?"
        ans = 0
        dis = [n, 1, n - 1]
        expl = "Aucune donnée au départ : pleins = 0 ; vides = N (listing 4.2)."
    else:
        q = f"Producteur/consommateur sur un tampon de {n} cases : valeur initiale du sémaphore « vides » ?"
        ans = n
        dis = [0, 1, n + 1]
        expl = f"{n} cases libres au départ : vides = {n} ; pleins = 0 (listing 4.2)."
    # 0 is a valid answer here, so build the choices by hand.
    values = [ans]
    for d in dis:
        if d >= 0 and d not in values:
            values.append(d)
    k = 2
    while len(values) < 4:
        if n + k not in values:
            values.append(n + k)
        k += 1
    values = values[:4]
    rng.shuffle(values)
    return q, ans, values, expl


# ---------------------------------------------------------------- chapters 7 and 8

PERIOD_POOL = [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 14, 15, 18, 20, 25]


def u_rm(n):
    return n * (2 ** (1 / n) - 1)


def rta(tasks, i, blocking=0.0, limit=1000):
    """Worst-case response time of tasks[i] (tasks sorted by decreasing priority,
    each (T, C)) by iteration; None if it exceeds `limit`."""
    c = tasks[i][1]
    r = c + blocking
    for _ in range(200):
        nxt = c + blocking + sum(math.ceil(r / t - 1e-9) * cj for t, cj in tasks[:i])
        if abs(nxt - r) < 1e-9:
            return r
        if nxt > limit:
            return None
        r = nxt
    return None


def blocking_bounds(delta, i):
    """B_i for NPP, OCPP/ICPP and PIP (course §8.5).

    delta[j][k]: longest critical section of task j on resource k (None = unused);
    tasks are indexed by decreasing priority (0 = highest)."""
    n, m = len(delta), len(delta[0])
    ceil = [min(j for j in range(n) if delta[j][k] is not None) for k in range(m)]
    lower = range(i + 1, n)
    npp = max([delta[j][k] for j in lower for k in range(m) if delta[j][k] is not None], default=0)
    res = [k for k in range(m) if ceil[k] <= i]
    ocpp = max([delta[j][k] for j in lower for k in res if delta[j][k] is not None], default=0)
    per_task = sum(max([delta[j][k] for k in res if delta[j][k] is not None], default=0) for j in lower)
    per_res = sum(max([delta[j][k] for j in lower if delta[j][k] is not None], default=0) for k in res)
    return {"NPP": npp, "OCPP": ocpp, "PIP": min(per_task, per_res)}, ceil


def _dec(x, n=3):
    """French decimal with n digits (0,860)."""
    return f"{x:.{n}f}".replace(".", ",")


def _task_list(tasks, names=None):
    names = names or [f"τ{i + 1}" for i in range(len(tasks))]
    out = []
    for name, t in zip(names, tasks):
        out.append(f"{name}(" + "; ".join(_fmt(x) for x in t) + ")")
    return ", ".join(out)


def _draw_ct(rng, n, target_lo, target_hi, tries=200):
    """n tasks (T, C) with distinct non-harmonic-looking periods and U in the target range."""
    for _ in range(tries):
        periods = rng.sample(PERIOD_POOL, n)
        cs = [max(0.5, round(rng.uniform(0.1, 0.6) * t * 2) / 2) for t in periods]
        u = sum(c / t for c, t in zip(cs, periods))
        if target_lo <= u <= target_hi and all(c < t for c, t in zip(cs, periods)):
            return list(zip(periods, cs)), u
    return None, None


LL_CHOICES = ["Ordonnançable par RM (le test conclut)", "Le test ne conclut pas : il faut une analyse plus fine",
              "Non ordonnançable par RM", "Le test ne s'applique pas ici"]


def gen_ll_test(rng):
    case = rng.choice(["below", "between", "between", "above1", "dnet"])
    n = rng.choice([2, 3, 4])
    b = u_rm(n)
    rng_u = {"below": (0.35, b - 0.02), "between": (b + 0.01, 0.99), "above1": (1.02, 1.35),
             "dnet": (0.35, b - 0.02)}[case]
    tasks = None
    while tasks is None:
        tasks, u = _draw_ct(rng, n, *rng_u)
    names = [f"τ{i + 1}" for i in range(n)]
    shown = [list(t) for t in tasks]
    extra = ""
    if case == "dnet":
        k = rng.randrange(n)
        d = max(tasks[k][1], round(tasks[k][0] * rng.uniform(0.4, 0.8) * 2) / 2)
        if d >= tasks[k][0]:
            d = tasks[k][0] - 1
        shown[k] = [tasks[k][0], tasks[k][1], d]
        extra = f" ({names[k]} est donnée en (T; C; D))"
    q = (f"Tâches {_task_list(shown, names)}{extra}, D = T sinon. "
         "Que conclut le test de Liu et Layland pour RM ?")
    usum = " + ".join(f"{_fmt(c)}/{t}" for t, c in tasks)
    head = f"U = {usum} ≈ {_dec(u)}, U_RM({n}) ≈ {_dec(b)}"
    if case == "below":
        rep, expl = 0, f"{head} : U ≤ U_RM(n), le test (suffisant) conclut : ordonnançable (§7.3.1)."
    elif case == "between":
        rep, expl = 1, (f"{head} : U_RM(n) < U ≤ 1, le test ne conclut pas (suffisant, pas nécessaire) : "
                        "analyse des temps de réponse ou chronogramme (§7.3.1, §7.4).")
    elif case == "above1":
        rep, expl = 2, f"{head} : U > 1, la condition NÉCESSAIRE est violée : aucun algorithme ne convient (§7.2)."
    else:
        rep, expl = 3, (f"{head}, mais une tâche a D < T : le test suppose D = T, il ne s'applique pas. Piège de "
                        "l'exercice 5 : densité ou RTA (§7.3.2).")
    return {"type": "qcm", "q": q, "choix": list(LL_CHOICES), "rep": rep, "explication": expl}


def gen_hyperperiod(rng):
    while True:
        periods = sorted(rng.sample(PERIOD_POOL, rng.choice([2, 3, 3])))
        h = math.lcm(*periods)
        if h <= 300 and h != max(periods):
            break
    q = f"Tâches de périodes {', '.join(map(str, periods))} (phases nulles). Hyperpériode H ?"
    dis = [max(periods), math.prod(periods), sum(periods), math.lcm(*periods[:2])]
    expl = (f"H = ppcm({', '.join(map(str, periods))}) = {h} : l'ordonnancement se répète avec la période H, "
            "on le simule sur [0, H] (§7.2).")
    return q, h, _numeric_choices(h, dis, rng, step=max(1, h // 6)), expl


def gen_laxity(rng):
    t_per = rng.choice([4, 5, 6, 8, 10, 12])
    c = rng.choice([x / 2 for x in range(2, 2 * t_per - 1)])
    k = rng.randint(0, 3)
    r = k * t_per
    a = rng.choice([x / 2 for x in range(1, 2 * t_per)])
    e = rng.choice([x / 2 for x in range(0, int(2 * min(c, a)))] or [0])
    now = r + a
    d = r + t_per
    lax = d - now - (c - e)
    q = (f"LST : job de τ({t_per}; {_fmt(c)}) activé à t = {_fmt(r)}, il a déjà reçu {_fmt(e)} unité(s) "
         f"à t = {_fmt(now)}. Sa laxité ?")
    dis = [d - now, d - now - c, t_per - c, d - now + e]
    expl = (f"L = d − t − C_rest = {_fmt(d)} − {_fmt(now)} − ({_fmt(c)} − {_fmt(e)}) = {_fmt(lax)}"
            + (" < 0 : l'échéance sera manquée" if lax < 0 else "") + " (§7.3.4).")
    return q, lax, _numeric_choices(lax, [x for x in dis if x != lax] + [lax + 1, lax - 1], rng, step=0.5), expl


def _numeric_any(answer, distractors, rng, step):
    """Like _numeric_choices, but negative and zero values are allowed."""
    values, shown = [answer], {_fmt(answer)}
    for dv in distractors:
        if len(values) == 4:
            break
        if _fmt(dv) not in shown:
            values.append(dv)
            shown.add(_fmt(dv))
    k = 1
    while len(values) < 4:
        cand = answer + rng.choice([-1, 1]) * k * step
        if _fmt(cand) not in shown:
            values.append(cand)
            shown.add(_fmt(cand))
        k += 1
    rng.shuffle(values)
    return values


def gen_laxity_any(rng):
    q, lax, _, expl = gen_laxity(rng)
    dis = [lax + 1, lax - 1, lax + 0.5, -lax if lax else 2]
    return q, lax, _numeric_any(lax, dis, rng, 0.5), expl


ACCEPT_CHOICES = ["Acceptée", "Refusée", "On ne peut pas conclure sans simuler EDF",
                  "Acceptée seulement si U périodique ≤ ln 2"]


def gen_acceptance(rng):
    delta = rng.choice([0.4, 0.5, 0.55, 0.6, 0.65, 0.7])
    ds = rng.choice([0, 0.1, 0.15, 0.2, 0.25])
    while 1 - delta - ds < 0.05:
        ds = rng.choice([0, 0.1])
    t = rng.choice([0, 1, 2, 3, 4, 5, 6])
    w = rng.choice([4, 5, 6, 8, 10, 12])
    room = 1 - delta - ds
    accept = rng.random() < 0.5
    for _ in range(100):
        c = round(rng.uniform(0.3, 1.2) * room * w * 2) / 2
        dens = c / w
        if c > 0 and abs(dens - room) > 1e-9 and (dens <= room) == accept:
            break
    else:
        c, dens, accept = 0.5, 0.5 / w, 0.5 / w <= room
    rep = 0 if dens <= room + 1e-12 else 1
    q = (f"EDF, densité des périodiques Δ = {_fmt(delta)}, sporadiques actives Δs = {_fmt(ds)}. "
         f"Une sporadique arrive à t = {t} avec C = {_fmt(c)} et d = {t + w}. Test d'acceptation ?")
    expl = (f"C/(d − t) + Δs = {_fmt(c)}/{w} + {_fmt(ds)} = {_dec(dens + ds)} "
            f"{'≤' if rep == 0 else '>'} 1 − Δ = {_fmt(1 - delta)} : "
            f"{'acceptée' if rep == 0 else 'refusée'} (éq. 7.3). Le test est suffisant : il peut refuser à tort, "
            "jamais accepter à tort (§7.5.3).")
    return {"type": "qcm", "q": q, "choix": list(ACCEPT_CHOICES), "rep": rep, "explication": expl}


def gen_rta(rng):
    for _ in range(400):
        tasks, u = _draw_ct(rng, 3, 0.5, 0.97)
        if tasks is None:
            continue
        order = sorted(range(3), key=lambda i: tasks[i][0])       # RM: shortest period first
        prio = [tasks[i] for i in order]
        r = rta(prio, 2, limit=prio[2][0])
        if r is None or r <= prio[2][1] + prio[0][1] or abs(r - sum(c for _, c in prio)) < 1e-9:
            continue
        low = order[2]
        q = (f"RM, tâches {_task_list(tasks)}. Pire temps de réponse de τ{low + 1}, la moins prioritaire "
             "(analyse des temps de réponse) ?")
        first = sum(c for _, c in prio)
        dis = [first, r - prio[0][1], r + prio[0][1], prio[2][1] + prio[0][1] + prio[1][1] * 2]
        expl = (f"Ordre RM : {', '.join(f'τ{i + 1}' for i in order)} (indice ≠ priorité !). "
                f"R = C + Σ ⌈R/T_j⌉ C_j, itéré depuis {_fmt(prio[2][1])} jusqu'à stabilité : R = {_fmt(r)} "
                f"≤ {prio[2][0]} (§7.4, éq. 7.1).")
        return q, r, _numeric_choices(r, dis, rng, step=0.5), expl
    raise RuntimeError("gen_rta")


def gen_dm_priority(rng):
    while True:
        ts = rng.sample([6, 8, 10, 12, 15, 20], 3)
        cs = [rng.choice([1, 1.5, 2]) for _ in ts]
        ds = [max(c + 1, rng.choice([t, t, round(t * rng.uniform(0.3, 0.9))])) for t, c in zip(ts, cs)]
        ds = [min(d, t) for d, t in zip(ds, ts)]
        if len(set(ds)) == 3:
            break
    names = ["τ1", "τ2", "τ3"]
    dm = min(range(3), key=lambda i: ds[i])
    q = (f"Tâches (T; C; D) : {_task_list(list(zip(ts, cs, ds)), names)}. "
         "Sous DM, quelle tâche est la plus prioritaire ?")
    choix = names + ["RM et DM donnent toujours le même ordre"]
    rm = min(range(3), key=lambda i: ts[i])
    expl = (f"DM classe par échéance relative D : {names[dm]} (D = {ds[dm]}). "
            + (f"RM aurait choisi {names[rm]} (T = {ts[rm]}). " if rm != dm else "Ici RM donne la même. ")
            + "DM et RM ne coïncident que si D = T partout (§7.3.2).")
    return {"type": "qcm", "q": q, "choix": choix, "rep": dm, "explication": expl}


def _delta_table(rng, n=4, m=3):
    while True:
        delta = [[rng.choice([None, None, 0.5, 1, 1.5, 2, 3, 4]) for _ in range(m)] for _ in range(n)]
        if all(any(delta[j][k] is not None for j in range(n)) for k in range(m)) and \
                sum(x is not None for row in delta for x in row) >= 5:
            return delta


def _delta_text(delta):
    rows = []
    for j, row in enumerate(delta):
        cells = [f"S{k + 1}={_fmt(x)}" for k, x in enumerate(row) if x is not None]
        rows.append(f"τ{j + 1} : " + (", ".join(cells) if cells else "–"))
    return " ; ".join(rows)


def gen_ceiling(rng):
    delta = _delta_table(rng)
    k = rng.randrange(3)
    top = rng.choice([0, 1, 2])                    # the answer is uniform over P1..P3
    others = [j for j in range(top + 1, 4) if rng.random() < 0.6] or [rng.randrange(top + 1, 4)]
    for j in range(4):
        delta[j][k] = rng.choice([0.5, 1, 1.5, 2, 3]) if (j == top or j in others) else None
    users = [j for j in range(4) if delta[j][k] is not None]
    _, ceil = blocking_bounds(delta, 0)
    q = (f"Priorités fixes, τ1 la plus prioritaire. Sections critiques δ : {_delta_text(delta)}. "
         f"Plafond Π(S{k + 1}) ?")
    choix = ["P1", "P2", "P3", "P4"]
    expl = (f"S{k + 1} est utilisée par " + ", ".join(f"τ{j + 1}" for j in users)
            + f" : Π = plus haute priorité des utilisateurs = P{ceil[k] + 1} (§8.4).")
    return {"type": "qcm", "q": q, "choix": choix, "rep": ceil[k], "explication": expl}


def gen_blocking(rng):
    for _ in range(200):
        delta = _delta_table(rng)
        i = rng.choice([0, 1, 1, 2])
        bounds, ceil = blocking_bounds(delta, i)
        proto = rng.choice(["NPP", "OCPP", "PIP"])
        ans = bounds[proto]
        others = [v for p, v in bounds.items() if p != proto and v != ans]
        if ans > 0 and others:
            break
    pname = {"NPP": "NPP (non préemptif)", "OCPP": "OCPP ou ICPP", "PIP": "PIP (héritage)"}[proto]
    q = (f"RM, τ1 la plus prioritaire. Sections critiques δ : {_delta_text(delta)}. "
         f"Borne du temps de blocage B{i + 1} avec {pname} ?")
    rule = {"NPP": "n'importe quelle section d'une tâche moins prioritaire",
            "OCPP": "une seule section d'une tâche moins prioritaire, sur une ressource de plafond ≥ P_i",
            "PIP": "min(Σ par tâche moins prioritaire, Σ par ressource de plafond ≥ P_i)"}[proto]
    expl = (f"Plafonds : " + ", ".join(f"S{k + 1}→P{c + 1}" for k, c in enumerate(ceil))
            + f". {proto} : {rule} → B{i + 1} = {_fmt(ans)}. (NPP {_fmt(bounds['NPP'])}, "
            f"OCPP/ICPP {_fmt(bounds['OCPP'])}, PIP {_fmt(bounds['PIP'])} ; §8.5.)")
    dis = others + [sum(x for row in delta[i + 1:] for x in row if x is not None)]
    return q, ans, _numeric_choices(ans, dis, rng, step=0.5), expl


GENERATORS = [
    {"chap": "3.8", "key": "gen_interrupt_budget", "gen": gen_interrupt_budget},
    {"chap": "3.8", "key": "gen_interrupt_budget_2", "gen": gen_interrupt_budget},
    {"chap": "2.1", "key": "gen_major_cycle", "gen": gen_major_cycle},
    {"chap": "3.9.1", "key": "gen_delay_bounds", "gen": gen_delay_bounds},
    {"chap": "6.1", "key": "gen_rt_runtime", "gen": gen_rt_runtime},
    {"chap": "3.9", "key": "gen_tick_overhead", "gen": gen_tick_overhead},
    {"chap": "3.9.2", "key": "gen_drift", "gen": gen_drift},
    {"chap": "4.3", "key": "gen_sem_init", "gen": gen_sem_init},
    {"chap": "7.3.1", "key": "gen_ll_test", "gen": gen_ll_test},
    {"chap": "7.2", "key": "gen_hyperperiod", "gen": gen_hyperperiod},
    {"chap": "7.3.4", "key": "gen_laxity", "gen": gen_laxity_any},
    {"chap": "7.5.3", "key": "gen_acceptance", "gen": gen_acceptance},
    {"chap": "7.4", "key": "gen_rta", "gen": gen_rta},
    {"chap": "7.3.2", "key": "gen_dm_priority", "gen": gen_dm_priority},
    {"chap": "8.4", "key": "gen_ceiling", "gen": gen_ceiling},
    {"chap": "8.5", "key": "gen_blocking", "gen": gen_blocking},
]


def _qid(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


def instantiate_generator(g, rng=None):
    """Build a concrete calcul question from a generator entry."""
    rng = rng or random.Random()
    out = g["gen"](rng)
    if isinstance(out, dict):          # generated verdict question (qcm)
        d = {"id": g["key"], "chap": g["chap"]}
        d.update(out)
        return d
    q, ans, values, expl = out
    return {
        "id": g["key"],
        "chap": g["chap"],
        "type": "calcul",
        "q": q,
        "choix": [_fmt(v) for v in values],
        "rep": ans,
        "values": values,
        "explication": expl,
    }


def correct_index(question):
    """Index of the right answer in question['choix'], for every type."""
    if question["type"] == "calcul":
        for i, v in enumerate(question["values"]):
            if abs(v - question["rep"]) < 1e-9:
                return i
        raise ValueError(f"no correct choice for {question['id']}")
    return question["rep"]


def get_questions(rng=None):
    """Return the full list of concrete questions (fresh random values)."""
    rng = rng or random.Random()
    out = []
    for q in STATIC_QUESTIONS:
        d = dict(q)
        d["id"] = _qid(q["q"])
        out.append(d)
    for g in GENERATORS:
        out.append(instantiate_generator(g, rng))
    return out


def chapter_of(question):
    """Main chapter number (1..8) of a question."""
    return int(question["chap"].split(".")[0])


QUESTIONS = get_questions(random.Random(0))
