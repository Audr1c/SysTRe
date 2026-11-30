#!/usr/bin/env python3
"""Le bon sémaphore: choose semaphores, initial values and take/give order
(course sections 4.3 and 4.4).

For each scenario the player chooses how many semaphores to create, their
initial value, and fills the take/give slots of every task. "Simuler" then
explores EVERY interleaving of the tasks (and of the ISR, which may fire at
any time and runs atomically) and reports the first problem found:
deadlock, ISR calling semTake, two tasks in a critical section, lost data,
reading data that does not exist yet, semaphore too restrictive. The failing
(or a sample) execution is replayed step by step on a canvas.

Run:  python3 semaphores.py            (game)
      python3 semaphores.py --selftest (logic tests, no window)
      python3 semaphores.py --smoke    (play through the coverage panel, then quit;
                                        --hold=MS keeps the window open)
"""
import math
import random
import re
import sys
from collections import deque

from ui_common import _TOKEN, MONO, Coverage, RichText

# ======================================================================
# Logic (no tkinter here)
# ======================================================================

MAX_SEMS = 3
MAX_INIT = 5


def W(label, **kw):
    """Fixed (non-editable) operation of a task."""
    op = {"kind": "work", "label": label}
    op.update(kw)
    return op


SLOT = {"kind": "slot"}


def T(name, body, reps=1, isr=False):
    return {"name": name, "body": body, "reps": reps, "isr": isr}


SCENARIOS = [
    dict(
        key="mutex", title="Exclusion mutuelle : l'écran partagé",
        story=("**Objectif : les lignes ne doivent jamais se mélanger à l'écran.**\n"
               "- tacheLettre et tacheChiffre affichent chacune une ligne (printf ralenti), en boucle."),
        actors=[
            T("tacheLettre", [SLOT, W('printfSlow("abcd', enter="ecran"),
                              W('efgh\\n")', leave="ecran"), SLOT, W("taskDelay(1)")], reps=2),
            T("tacheChiffre", [SLOT, W('printfSlow("1234', enter="ecran"),
                               W('5678\\n")', leave="ecran"), SLOT, W("taskDelay(1)")], reps=2),
        ],
        zones={"ecran": dict(cap=1, label="écran",
                             over="Sortie entrelacée (« abcd1234efgh… ») : les deux tâches sont dans "
                                  "la section critique en même temps.")},
        data={},
        solution=dict(init=[1], slots=[[("take", 0), ("give", 0)], [("take", 0), ("give", 0)]]),
        explain=("- §4.3.1 Exclusion mutuelle : **UN sémaphore à 1** (la clé : ressource libre au départ) ; "
                 "semTake avant la section critique, semGive après.\n"
                 "- À 0 la première tâche ne démarre jamais ; à 2 deux tâches entrent ensemble.\n"
                 "- En pratique : un mutex semMCreate (propriétaire, reprise récursive, SEM_INVERSION_SAFE)."),
    ),
    dict(
        key="isr", title="Synchronisation ISR → tâche",
        story=("**Objectif :** tacheTraitement **attend l'interruption avant de traiter la mesure.**\n"
               "- Pas d'échange de données ; l'ISR peut survenir à tout moment."),
        actors=[
            T("isrCapteur", [W("acquitterIT()", produce="mesure"), SLOT], isr=True),
            T("tacheTraitement", [SLOT, W("traiterMesure()", consume="mesure")]),
        ],
        zones={},
        data={"mesure": dict(cap=1, label="mesure dispo",
                             over="Mesure écrasée avant traitement.",
                             under="tacheTraitement a traité une mesure qui n'existe pas encore : "
                                   "elle n'a pas attendu l'interruption.")},
        solution=dict(init=[0], slots=[[("give", 0)], [("take", 0)]]),
        explain=("- §4.3.2 Synchronisation unilatérale : **un sémaphore à 0** (drapeau créé vide, SEM_EMPTY).\n"
                 "- L'ISR ne fait QUE semGive ; la tâche fait semTake et bloque jusqu'au give. "
                 "Une ISR ne peut jamais attendre.\n"
                 "- Compteur : les événements s'accumulent ; binaire : plusieurs give comptent pour un."),
    ),
    dict(
        key="rdv", title="Rendez-vous bilatéral",
        story=("**Objectif : rendez-vous bilatéral.**\n"
               "- tache1 ne commence suite1() qu'après travail2() ; tache2 ne commence suite2() "
               "qu'après travail1()."),
        actors=[
            T("tache1", [W("travail1()", produce="fini1"), SLOT, SLOT, W("suite1()", consume="fini2")]),
            T("tache2", [W("travail2()", produce="fini2"), SLOT, SLOT, W("suite2()", consume="fini1")]),
        ],
        zones={},
        data={"fini1": dict(cap=9, label="travail1 fini",
                            under="suite2() a démarré avant la fin de travail1() : tache2 n'a pas "
                                  "attendu tache1, ce n'est pas un rendez-vous."),
              "fini2": dict(cap=9, label="travail2 fini",
                            under="suite1() a démarré avant la fin de travail2() : tache1 n'a pas "
                                  "attendu tache2, ce n'est pas un rendez-vous.")},
        solution=dict(init=[0, 0], slots=[[("give", 0), ("take", 1)], [("give", 1), ("take", 0)]]),
        explain=("- §4.3.3 Rendez-vous : **DEUX sémaphores à 0**. tache1 : semGive(S1) puis semTake(S2) ; "
                 "tache2 : semGive(S2) puis semTake(S1).\n"
                 "- D'abord signaler, ensuite attendre : deux semTake en premier = interblocage.\n"
                 "- Impossible entre une tâche et une ISR (une ISR ne peut pas attendre)."),
    ),
    dict(
        key="nres", title="N ressources identiques (2 tampons DMA)",
        story=("**Objectif : jamais plus de 2 tampons DMA utilisés, mais 2 tâches doivent pouvoir "
               "travailler en même temps.**\n"
               "- 3 tâches, 2 tampons identiques."),
        actors=[
            T("tache1", [SLOT, W("prendre un tampon", enter="dma"), W("rendre le tampon", leave="dma"), SLOT]),
            T("tache2", [SLOT, W("prendre un tampon", enter="dma"), W("rendre le tampon", leave="dma"), SLOT]),
            T("tache3", [SLOT, W("prendre un tampon", enter="dma"), W("rendre le tampon", leave="dma"), SLOT]),
        ],
        zones={"dma": dict(cap=2, label="tampons utilisés", need_full=True,
                           over="Trois tâches utilisent un tampon DMA alors qu'il n'y en a que 2 !",
                           restrictive="Jamais deux tâches en même temps : le 2e tampon ne sert à rien, "
                                       "le sémaphore est trop restrictif (valeur initiale trop petite).")},
        data={},
        solution=dict(init=[2], slots=[[("take", 0), ("give", 0)]] * 3),
        explain=("- §4.3.4 Sémaphore compteur : **un sémaphore initialisé à N** gère N ressources identiques "
                 "(ici N = 2, semCCreate(SEM_Q_PRIORITY, 2)).\n"
                 "- semTake avant d'utiliser un tampon, semGive après.\n"
                 "- À 1 c'est une exclusion mutuelle (trop strict) ; à 3 on dépasse le nombre de tampons."),
    ),
    dict(
        key="prodcons", title="Producteur / consommateur (tampon de N = 2 cases)",
        story=("**Objectif : jamais de case écrasée, jamais de lecture d'une case vide, jamais le tampon "
               "modifié par les deux en même temps.**\n"
               "- Tampon circulaire de 2 cases ; 3 données produites puis consommées."),
        actors=[
            T("producteur", [W("d = produire()"), SLOT, SLOT, W("deposer(d) : écrire", enter="tampon"),
                             W("deposer(d) : indice++", leave="tampon", produce="cases"), SLOT, SLOT], reps=3),
            T("consommateur", [SLOT, SLOT, W("retirer() : lire", enter="tampon", consume="cases"),
                               W("retirer() : indice++", leave="tampon"), SLOT, SLOT,
                               W("consommer(d)")], reps=3),
        ],
        zones={"tampon": dict(cap=1, label="dans le tampon",
                              over="Producteur et consommateur modifient le tampon (et ses indices) en "
                                   "même temps : section critique non protégée.")},
        data={"cases": dict(cap=2, label="cases pleines",
                            over="Le producteur a écrit dans un tampon plein : une donnée non lue est "
                                 "écrasée (donnée perdue).",
                            under="Le consommateur a lu une case vide : il n'a pas attendu qu'une "
                                  "donnée soit déposée.")},
        solution=dict(init=[2, 0, 1], slots=[[("take", 0), ("take", 2), ("give", 2), ("give", 1)],
                                             [("take", 1), ("take", 2), ("give", 2), ("give", 0)]]),
        explain=("- Listing 4.2 : **TROIS sémaphores** : S1 = vides = N, S2 = pleins = 0, S3 = mtx = 1.\n"
                 "- producteur : semTake(S1), semTake(S3), deposer, semGive(S3), semGive(S2) ; "
                 "consommateur : semTake(S2), semTake(S3), retirer, semGive(S3), semGive(S1).\n"
                 "- Compteur + exclusion + synchronisation : c'est ce que réalise une file de messages du noyau."),
    ),
    dict(
        key="mbox", title="Construis une boîte aux lettres (1 place)",
        story=("**Objectif : ne jamais écraser un message non lu, ne jamais lire une boîte vide.**\n"
               "- Boîte aux lettres à UNE place, 2 messages ; un PEND sur boîte vide bloque."),
        actors=[
            T("tacheEmettrice", [W("msg = preparer()"), SLOT, W("POST : écrire la boîte", produce="boite"),
                                 SLOT], reps=2),
            T("tacheReceptrice", [SLOT, W("PEND : lire la boîte", consume="boite"), SLOT,
                                  W("traiter(msg)")], reps=2),
        ],
        zones={},
        data={"boite": dict(cap=1, label="messages dans la boîte",
                            over="Message écrasé : la boîte n'a qu'une place et le message précédent "
                                 "n'avait pas été lu (donnée perdue).",
                            under="La réceptrice a lu une boîte vide : elle aurait dû bloquer (PEND).")},
        solution=dict(init=[1, 0], slots=[[("take", 0), ("give", 1)], [("take", 1), ("give", 0)]]),
        explain=("- §4.4 Boîte aux lettres = producteur / consommateur à N = 1 : **S1 = places libres (1), "
                 "S2 = messages présents (0)**.\n"
                 "- Un seul écrivain et une seule case : pas besoin de mutex.\n"
                 "- Services : POST, PEND (timeout), ACCEPT (sans bloquer) ; une ISR ne peut que déposer. "
                 "File de messages = boîte à N places."),
    ),
]


def sem_name(k):
    return f"S{k + 1}"


def op_label(op, names=None):
    nm = (lambda k: names[k]) if names else sem_name
    if op["kind"] == "take":
        return f"semTake({nm(op['sem'])})"
    if op["kind"] == "give":
        return f"semGive({nm(op['sem'])})"
    return op["label"]


def choice_label(choice):
    if choice is None:
        return "—"
    return f"sem{'Take' if choice[0] == 'take' else 'Give'}({sem_name(choice[1])})"


def parse_choice(text):
    if text in ("—", "", None):
        return None
    kind = "take" if text.startswith("semTake") else "give"
    return (kind, int(text.split("(S")[1].rstrip(")")) - 1)


def choices_for(nsems):
    out = ["—"]
    for k in range(nsems):
        out += [f"semTake({sem_name(k)})", f"semGive({sem_name(k)})"]
    return out


class Model:
    """Unrolled programs + interleaving semantics for one scenario/config."""

    def __init__(self, scn, cfg):
        self.scn = scn
        self.init = list(cfg["init"])
        self.nsems = len(self.init)
        # 'C' counting (default), 'B' binary (a give on 1 is lost), 'M' mutex (owner)
        self.types = (list(cfg.get("types") or []) + ["C"] * self.nsems)[:self.nsems]
        # wait queue: 'fifo' (SEM_Q_FIFO) or 'prio' (SEM_Q_PRIORITY, 0 = highest)
        self.queues = (list(cfg.get("queues") or []) + ["fifo"] * self.nsems)[:self.nsems]
        self.names = list(cfg.get("names") or [])
        self.zone_names = list(scn["zones"])
        self.data_names = list(scn["data"])
        self.actors = scn["actors"]
        self.progs, self.rep_len = [], []
        for a, actor in enumerate(self.actors):
            prog, slot_i = [], 0
            one = []
            for b, op in enumerate(actor["body"]):
                if op["kind"] == "slot":
                    ch = cfg["slots"][a][slot_i]
                    slot_i += 1
                    if ch is not None and ch[1] < self.nsems:
                        one.append({"kind": ch[0], "sem": ch[1], "body_idx": b})
                else:
                    o = dict(op)
                    o["body_idx"] = b
                    one.append(o)
            for _ in range(actor["reps"]):
                prog.extend(one)
            self.progs.append(prog)
            self.rep_len.append(len(one))

    def sname(self, k):
        return self.names[k] if k < len(self.names) else sem_name(k)

    def initial(self):
        n = len(self.actors)
        return ((0,) * n, tuple(self.init), ((),) * self.nsems,
                (0,) * len(self.zone_names), (0,) * len(self.data_names),
                (-1,) * self.nsems, (0,) * self.nsems)

    def finished(self, state, a):
        return state[0][a] >= len(self.progs[a])

    def all_finished(self, state):
        return all(self.finished(state, a) for a in range(len(self.actors)))

    def blocked_on(self, state, a):
        for k, q in enumerate(state[2]):
            if a in q:
                return k
        return None

    def enabled(self, state):
        return [a for a in range(len(self.actors))
                if not self.finished(state, a) and self.blocked_on(state, a) is None]

    def apply(self, state, a):
        """Run actor a one step (an ISR runs a whole firing atomically).
        Returns (new_state, events, error, acted_body_indices)."""
        pcs, vals, queues, inside, data = (list(state[0]), list(state[1]),
                                           [list(q) for q in state[2]], list(state[3]), list(state[4]))
        owners, depth = list(state[5]), list(state[6])
        actor = self.actors[a]
        name = actor["name"]
        prog = self.progs[a]
        events, acted = [], []
        if actor["isr"]:
            rl = max(self.rep_len[a], 1)
            stop = min(len(prog), (pcs[a] // rl + 1) * rl)
            events.append(f"⚡ interruption : {name} s'exécute")
        else:
            stop = pcs[a] + 1
        error = None
        while pcs[a] < stop and error is None:
            op = prog[pcs[a]]
            acted.append(op["body_idx"])
            if op["kind"] == "take":
                k = op["sem"]
                if actor["isr"]:
                    error = (f"{name} fait semTake({self.sname(k)}) : INTERDIT ! Une ISR ne peut pas "
                             f"attendre (elle bloquerait tout le système). Une ISR ne fait que semGive.")
                    break
                if vals[k] > 0:
                    vals[k] -= 1
                    pcs[a] += 1
                    if self.types[k] == "M":
                        owners[k], depth[k] = a, 1
                    events.append(f"{name} : semTake({self.sname(k)}) réussi → {self.sname(k)} = {vals[k]}")
                elif self.types[k] == "M" and owners[k] == a:
                    depth[k] += 1
                    pcs[a] += 1
                    events.append(f"{name} : semTake({self.sname(k)}) récursif (déjà propriétaire, "
                                  f"profondeur {depth[k]})")
                else:
                    queues[k].append(a)
                    events.append(f"{name} : semTake({self.sname(k)}) → BLOQUÉE ({self.sname(k)} = 0)")
                    break
            elif op["kind"] == "give":
                k = op["sem"]
                if self.types[k] == "M" and owners[k] != a:
                    who = self.actors[owners[k]]["name"] if owners[k] >= 0 else "personne"
                    error = (f"{name} fait semGive({self.sname(k)}) sans en être propriétaire "
                             f"(propriétaire : {who}) : interdit avec semMCreate, semGive retourne "
                             f"ERROR. Seule la tâche qui a pris un mutex peut le rendre.")
                    break
                pcs[a] += 1
                if self.types[k] == "M" and depth[k] > 1:
                    depth[k] -= 1
                    events.append(f"{name} : semGive({self.sname(k)}) récursif (profondeur {depth[k]})")
                elif queues[k]:
                    qk = queues[k]
                    if self.queues[k] == "prio":
                        b = min(qk, key=lambda x: (self.actors[x].get("prio", 100), qk.index(x)))
                        qk.remove(b)
                    else:
                        b = qk.pop(0)
                    pcs[b] += 1
                    if self.types[k] == "M":
                        owners[k], depth[k] = b, 1
                    events.append(f"{name} : semGive({self.sname(k)}) → réveille "
                                  f"{self.actors[b]['name']}")
                else:
                    if self.types[k] == "M":
                        owners[k], depth[k] = -1, 0
                    if self.types[k] in "BM" and vals[k] >= 1:
                        events.append(f"{name} : semGive({self.sname(k)}) → {self.sname(k)} déjà à 1 "
                                      f"(binaire) : ce give est perdu")
                    else:
                        vals[k] += 1
                        events.append(f"{name} : semGive({self.sname(k)}) → {self.sname(k)} = {vals[k]}")
            else:
                pcs[a] += 1
                events.append(f"{name} : {op['label']}")
                z = op.get("enter")
                if z:
                    zi = self.zone_names.index(z)
                    inside[zi] += 1
                    if inside[zi] > self.scn["zones"][z]["cap"]:
                        error = self.scn["zones"][z]["over"]
                d = op.get("consume")
                if d and error is None:
                    di = self.data_names.index(d)
                    data[di] -= 1
                    if data[di] < 0:
                        error = self.scn["data"][d]["under"]
                d = op.get("produce")
                if d and error is None:
                    di = self.data_names.index(d)
                    data[di] += 1
                    if data[di] > self.scn["data"][d]["cap"]:
                        error = self.scn["data"][d]["over"]
                z = op.get("leave")
                if z:
                    inside[self.zone_names.index(z)] -= 1
        new = (tuple(pcs), tuple(vals), tuple(tuple(q) for q in queues), tuple(inside), tuple(data),
               tuple(owners), tuple(depth))
        return new, events, error, acted

    def deadlock_message(self, state):
        waits = []
        for a in range(len(self.actors)):
            k = self.blocked_on(state, a)
            if k is not None:
                waits.append(f"{self.actors[a]['name']} attend {self.sname(k)}")
        if len(waits) >= 2:
            return ("Interblocage : " + " et ".join(waits) +
                    " ; plus personne ne peut faire semGive, elles attendent pour toujours.")
        return (" ; ".join(waits) + " pour toujours : plus aucune tâche ni ISR ne fera semGive "
                "(blocage définitif).")


def verify(scn, cfg, max_states=300000):
    """Explore every interleaving. Returns a result dict:
    ok, kind ('ok'|'deadlock'|'violation'|'isr_take'|'restrictive'), message,
    trace = [(actor, events, state_after, error, acted)], model, n_states."""
    m = Model(scn, cfg)
    start = m.initial()
    parent = {start: None}
    q = deque([start])
    zone_max = [0] * len(m.zone_names)

    def trace_to(s):
        steps = []
        while parent[s] is not None:
            prev, a, evs, acted = parent[s]
            steps.append((a, evs, s, None, acted))
            s = prev
        return steps[::-1]

    while q:
        s = q.popleft()
        for zi, v in enumerate(s[3]):
            zone_max[zi] = max(zone_max[zi], v)
        en = m.enabled(s)
        if not en:
            if not m.all_finished(s):
                return dict(ok=False, kind="deadlock", message=m.deadlock_message(s),
                            trace=trace_to(s), model=m, n_states=len(parent))
            continue
        for a in en:
            ns, evs, err, acted = m.apply(s, a)
            if err:
                kind = ("isr_take" if "INTERDIT" in err else
                        "owner" if "propriétaire" in err else "violation")
                return dict(ok=False, kind=kind, message=err,
                            trace=trace_to(s) + [(a, evs, ns, err, acted)], model=m,
                            n_states=len(parent))
            if ns not in parent:
                parent[ns] = (s, a, evs, acted)
                q.append(ns)
                if len(parent) > max_states:
                    q.clear()
                    break
    for zi, z in enumerate(m.zone_names):
        zdef = scn["zones"][z]
        if zdef.get("need_full") and zone_max[zi] < zdef["cap"]:
            return dict(ok=False, kind="restrictive", message=zdef["restrictive"],
                        trace=sample_trace(m), model=m, n_states=len(parent))
    return dict(ok=True, kind="ok", message="Aucun problème dans aucun entrelacement possible.",
                trace=sample_trace(m), model=m, n_states=len(parent))


def sample_trace(m, limit=200):
    """A representative execution: round robin over the enabled actors
    (the ISR fires after the first task step)."""
    s = m.initial()
    steps, turn = [], 1 if len(m.actors) > 1 else 0
    while len(steps) < limit:
        en = m.enabled(s)
        if not en:
            break
        a = None
        for d in range(len(m.actors)):
            cand = (turn + d) % len(m.actors)
            if cand in en:
                a = cand
                break
        turn = (a + 1) % len(m.actors)
        ns, evs, err, acted = m.apply(s, a)
        steps.append((a, evs, ns, err, acted))
        s = ns
        if err:
            break
    return steps


def empty_config(scn, nsems=1):
    return dict(init=[0] * nsems,
                slots=[[None] * sum(1 for op in act["body"] if op["kind"] == "slot")
                       for act in scn["actors"]])


def scenario(key):
    return next(s for s in SCENARIOS if s["key"] == key)


# ---------------- random variants ----------------

def make_nres(N, n_tasks=None):
    """N identical resources (DMA buffers) shared by n_tasks > N tasks."""
    n_tasks = n_tasks or N + 1
    actors = [T(f"tache{i + 1}", [SLOT, W("prendre un tampon", enter="dma"),
                                  W("rendre le tampon", leave="dma"), SLOT]) for i in range(n_tasks)]
    return dict(
        key=f"nres{N}", title=f"N ressources identiques ({N} tampons DMA, {n_tasks} tâches)",
        story=(f"**Objectif : jamais plus de {N} tampons DMA utilisés, mais {N} tâches doivent pouvoir "
               f"travailler en même temps.**\n- {n_tasks} tâches, {N} tampons identiques."),
        actors=actors,
        zones={"dma": dict(cap=N, label="tampons utilisés", need_full=True,
                           over=f"Plus de {N} tâches utilisent un tampon DMA alors qu'il n'y en a que {N} !",
                           restrictive=f"Jamais {N} tâches en même temps : des tampons ne servent à rien, "
                                       f"le sémaphore est trop restrictif (valeur initiale trop petite).")},
        data={},
        solution=dict(init=[N], slots=[[("take", 0), ("give", 0)]] * n_tasks),
        explain=(f"- §4.3.4 Sémaphore compteur **initialisé à N = {N}** (semCCreate(SEM_Q_PRIORITY, {N})).\n"
                 f"- semTake avant d'utiliser un tampon, semGive après.\n"
                 f"- À {N - 1} c'est trop strict, à {N + 1} on dépasse le nombre de tampons."))


def make_prodcons(N, n_prod=1, n_cons=1):
    """Bounded buffer of N slots; enough data to fill it (N+1 items or more)."""
    step = n_prod * n_cons // math.gcd(n_prod, n_cons)
    total = -(-(N + 1) // step) * step
    rp, rc = total // n_prod, total // n_cons
    prod = lambda name: T(name, [W("d = produire()"), SLOT, SLOT, W("deposer(d) : écrire", enter="tampon"),
                                 W("deposer(d) : indice++", leave="tampon", produce="cases"), SLOT, SLOT],
                          reps=rp)
    cons = lambda name: T(name, [SLOT, SLOT, W("retirer() : lire", enter="tampon", consume="cases"),
                                 W("retirer() : indice++", leave="tampon"), SLOT, SLOT,
                                 W("consommer(d)")], reps=rc)
    pn = ["producteur"] if n_prod == 1 else [f"producteur{i + 1}" for i in range(n_prod)]
    cn = ["consommateur"] if n_cons == 1 else [f"consommateur{i + 1}" for i in range(n_cons)]
    psl = [("take", 0), ("take", 2), ("give", 2), ("give", 1)]
    csl = [("take", 1), ("take", 2), ("give", 2), ("give", 0)]
    return dict(
        key=f"prodcons{N}_{n_prod}{n_cons}",
        title=f"Producteur / consommateur (N = {N} cases, {n_prod} prod., {n_cons} cons.)",
        story=(f"**Objectif : jamais de case écrasée, jamais de lecture d'une case vide, jamais deux "
               f"tâches dans le tampon en même temps.**\n"
               f"- Tampon circulaire de {N} cases ; {total} données en tout."),
        actors=[prod(n) for n in pn] + [cons(n) for n in cn],
        zones={"tampon": dict(cap=1, label="dans le tampon",
                              over="Deux tâches modifient le tampon (et ses indices) en même temps : "
                                   "section critique non protégée.")},
        data={"cases": dict(cap=N, label="cases pleines",
                            over="Un producteur a écrit dans un tampon plein : une donnée non lue est "
                                 "écrasée (donnée perdue).",
                            under="Un consommateur a lu une case vide : il n'a pas attendu qu'une "
                                  "donnée soit déposée.")},
        solution=dict(init=[N, 0, 1], slots=[psl] * n_prod + [csl] * n_cons),
        explain=(f"- Listing 4.2 avec N = {N} : **S1 = vides = {N}, S2 = pleins = 0, S3 = mtx = 1**.\n"
                 f"- Producteur : semTake(S1), semTake(S3), deposer, semGive(S3), semGive(S2) ; "
                 f"consommateur : semTake(S2), semTake(S3), retirer, semGive(S3), semGive(S1).\n"
                 f"- Avec plusieurs producteurs, le mutex les protège aussi entre eux ; prendre mtx AVANT "
                 f"vides interbloque quand le tampon est plein."))


def random_build(rng):
    if rng.random() < 0.5:
        N = rng.randint(2, 5)
        return make_nres(N, N + 1)
    N = rng.randint(2, 5)
    pc = rng.choice([(1, 1), (1, 1), (2, 1), (1, 2), (2, 2)]) if N <= 3 else (1, 1)
    return make_prodcons(N, *pc)


# ---------------- "find the bug" ----------------

def creation_call(kind, init, queue="SEM_Q_FIFO"):
    if kind == "M":
        return f"semMCreate({queue})"
    if kind == "B":
        return f"semBCreate({queue}, {'SEM_FULL' if init else 'SEM_EMPTY'})"
    return f"semCCreate({queue}, {init})"


def code_listing(scn, cfg, names):
    """Lines of C code: (line_id or None, text). line_id = ('decl', k) or ('op', a, body_idx)."""
    types = (list(cfg.get("types") or []) + ["C"] * len(cfg["init"]))[:len(cfg["init"])]
    decl = [(("decl", k), f"{names[k]} = {creation_call(types[k], v)};")
            for k, v in enumerate(cfg["init"])]
    tasks = []
    for a, actor in enumerate(scn["actors"]):
        lines = [(None, f"void {actor['name']}(void) {{" if not actor["isr"]
                  else f"void {actor['name']}(void) {{  /* ISR */")]
        ind = "    "
        if actor["reps"] > 1:
            lines.append((None, f"    for (i = 0; i < {actor['reps']}; i++) {{"))
            ind = "        "
        si = 0
        for b, op in enumerate(actor["body"]):
            if op["kind"] == "slot":
                ch = cfg["slots"][a][si]
                si += 1
                if ch is None:
                    continue
                txt = (f"semTake({names[ch[1]]}, WAIT_FOREVER);" if ch[0] == "take"
                       else f"semGive({names[ch[1]]});")
            else:
                txt = op["label"] + ";"
            lines.append((("op", a, b), ind + txt))
        if actor["reps"] > 1:
            lines.append((None, "    }"))
        lines.append((None, "}"))
        tasks.append(lines)
    return decl, tasks


def slot_body_index(scn, a, slot_i):
    """Body index of the slot_i-th slot of actor a."""
    idx = [b for b, op in enumerate(scn["actors"][a]["body"]) if op["kind"] == "slot"]
    return idx[slot_i]


def _bug(scn, cfg, names, bug_ids, kinds, explain, title):
    cfg["names"] = list(names)
    return dict(mode="bug", scn=scn, cfg=cfg, names=names, bug_ids=set(bug_ids), kinds=set(kinds),
                explain=explain, title="Trouve le bug : " + title)


def bug_prodcons_order(rng, who=None):
    N = rng.randint(2, 4)
    scn = make_prodcons(N)
    cfg = dict(init=[N, 0, 1], slots=[list(sl) for sl in scn["solution"]["slots"]],
               types=["C", "C", "M"])
    who = who or rng.choice(["prod", "cons"])
    a = 0 if who == "prod" else 1
    cfg["slots"][a][0], cfg["slots"][a][1] = cfg["slots"][a][1], cfg["slots"][a][0]
    if who == "prod":
        why = (f"Le producteur prend mtx AVANT vides : quand le tampon est plein ({N} cases), il bloque "
               f"sur vides en gardant mtx ; le consommateur bloque sur mtx et ne pourra jamais rendre "
               f"vides : interblocage. Toujours prendre le compteur d'abord, le mutex ensuite.")
    else:
        why = ("Le consommateur prend mtx AVANT pleins : quand le tampon est vide, il bloque sur pleins "
               "en gardant mtx ; le producteur bloque sur mtx et ne pourra jamais faire semGive(pleins) : "
               "interblocage.")
    return _bug(scn, cfg, ["vides", "pleins", "mtx"],
                [("op", a, slot_body_index(scn, a, 0)), ("op", a, slot_body_index(scn, a, 1))],
                {"deadlock"}, why, f"producteur / consommateur, N = {N}")


def bug_prodcons_init(rng):
    N = rng.randint(2, 4)
    scn = make_prodcons(N)
    bad = rng.choice([0, N + 1])
    cfg = dict(init=[bad, 0, 1], slots=[list(sl) for sl in scn["solution"]["slots"]],
               types=["C", "C", "M"])
    why = (f"vides doit valoir N = {N} (cases libres au départ). " +
           ("À 0, le producteur bloque dès le départ et le consommateur attend une donnée qui ne "
            "viendra jamais : interblocage." if bad == 0 else
            f"À {N + 1}, le producteur peut déposer {N + 1} données dans {N} cases : écrasement."))
    return _bug(scn, cfg, ["vides", "pleins", "mtx"], [("decl", 0)],
                {"deadlock"} if bad == 0 else {"violation"}, why, f"tampon de {N} cases")


def bug_mutex_init(rng):
    scn = scenario("mutex")
    bad = rng.choice([0, 2])
    cfg = dict(init=[bad], slots=[[("take", 0), ("give", 0)], [("take", 0), ("give", 0)]],
               types=["C"])
    why = ("Un sémaphore d'exclusion mutuelle doit valoir 1 au départ (la clé est libre). " +
           ("À 0, personne n'entre jamais : blocage définitif." if bad == 0 else
            "À 2 (semCCreate), deux tâches entrent ensemble dans la section critique."))
    return _bug(scn, cfg, ["semEcran"], [("decl", 0)], {"deadlock"} if bad == 0 else {"violation"},
                why, "l'écran partagé")


def bug_isr_take(rng):
    scn = scenario("isr")
    cfg = dict(init=[0], slots=[[("take", 0)], [("give", 0)]], types=["B"])
    return _bug(scn, cfg, ["semIT"], [("op", 0, 1), ("op", 1, 0)], {"isr_take"},
                "L'ISR fait semTake : une ISR ne peut jamais attendre. Les rôles sont inversés : "
                "l'ISR fait semGive, la tâche fait semTake.", "ISR → tâche")


def bug_rdv(rng):
    scn = scenario("rdv")
    cfg = dict(init=[0, 0], slots=[[("take", 1), ("give", 0)], [("take", 0), ("give", 1)]],
               types=["B", "B"])
    return _bug(scn, cfg, ["semA", "semB"], [("op", 0, 1), ("op", 1, 1)], {"deadlock"},
                "Les deux tâches commencent par semTake : chacune attend un signal que l'autre "
                "n'enverra jamais, interblocage. Il faut d'abord signaler (semGive), ensuite attendre "
                "(il suffit d'inverser dans une des deux tâches).", "rendez-vous")


def bug_nres_init(rng):
    N = rng.randint(2, 5)
    scn = make_nres(N, N + 1)
    bad = rng.choice([N - 1, N + 1])
    cfg = dict(init=[bad], slots=[[("take", 0), ("give", 0)]] * (N + 1), types=["C"])
    why = (f"Il y a {N} tampons : le sémaphore compteur doit valoir {N}. " +
           (f"À {bad}, jamais {N} utilisateurs simultanés (trop restrictif)." if bad < N else
            f"À {bad}, {bad} tâches peuvent prendre un tampon alors qu'il n'y en a que {N}."))
    return _bug(scn, cfg, ["semDMA"], [("decl", 0)],
                {"restrictive"} if bad < N else {"violation"}, why, f"{N} tampons DMA")


def bug_mbox(rng):
    scn = scenario("mbox")
    cfg = dict(init=[1, 0], slots=[[("take", 0), ("give", 1)], [("take", 1), ("give", 1)]],
               types=["B", "B"])
    return _bug(scn, cfg, ["libre", "plein"], [("op", 1, 2)], {"deadlock", "violation"},
                "La réceptrice rend « plein » au lieu de « libre » : l'émettrice attend une place "
                "libre qui ne revient jamais (et la réceptrice pourrait relire la boîte).",
                "boîte aux lettres")


def bug_mutex_owner(rng):
    """A mutex given by a task that does not own it (forbidden with semMCreate)."""
    scn = dict(
        key="owner", title="Mutex et propriétaire",
        story=("tacheA écrit dans le journal sous protection ; tacheB, une fois son travail fini, "
               "« libère » le journal à la place de tacheA."),
        actors=[T("tacheA", [SLOT, W("ecrire journal", enter="journal"), W("fin écriture", leave="journal"),
                             SLOT]),
                T("tacheB", [W("travailB()"), SLOT, SLOT])],
        zones={"journal": dict(cap=1, label="dans le journal", over="Deux écrivains dans le journal.")},
        data={}, solution=None, explain="")
    cfg = dict(init=[1], slots=[[("take", 0), None], [("give", 0), None]], types=["M"])
    return _bug(scn, cfg, ["mtxJournal"], [("op", 1, 1)], {"owner"},
                "tacheB rend un mutex qu'elle n'a pas pris : avec semMCreate, seule la propriétaire "
                "(tacheA) peut faire semGive, l'appel de tacheB retourne ERROR. C'est tacheA qui doit "
                "rendre le mutex à la fin de sa section critique (pour signaler entre tâches, utiliser "
                "un sémaphore binaire semBCreate).", "le mutex rendu par une autre")


BUGS = [bug_prodcons_order, bug_prodcons_order, bug_prodcons_init, bug_mutex_init, bug_isr_take,
        bug_rdv, bug_nres_init, bug_mbox, bug_mutex_owner]


# ---------------- quizzes ----------------

def binary_takes(kind, init, gives, takes):
    """semTake(S, NO_WAIT) calls that succeed after `gives` semGive in a row."""
    v = init
    for _ in range(gives):
        v = min(1, v + 1) if kind == "B" else v + 1
    return min(takes, v)


def quiz_binary(rng):
    kind = rng.choice(["B", "C"])
    init = rng.choice([0, 0, 1])
    gives = rng.randint(2, 4)
    takes = rng.randint(2, 5)
    ans = binary_takes(kind, init, gives, takes)
    create = creation_call(kind, init)
    q = (f"S = {create}. L'ISR survient {gives} fois de suite (un semGive(S) chacune) avant que "
         f"tacheT ne s'exécute. tacheT fait ensuite {takes} fois semTake(S, NO_WAIT). "
         f"Combien de ces semTake réussissent ?")
    if kind == "B":
        why = (f"Sémaphore BINAIRE : sa valeur ne dépasse pas 1, les give successifs ne comptent que pour "
               f"un (événements perdus). Valeur après les give : {min(1, init + gives)}, donc {ans} "
               f"semTake réussi(s). Pour compter les événements, il faut semCCreate.")
    else:
        why = (f"Sémaphore COMPTEUR : chaque give incrémente, {init} + {gives} = {init + gives} ; "
               f"{ans} semTake réussissent sur {takes}. Les événements non traités s'accumulent.")
    return dict(mode="quiz", title="Binaire ou compteur ?", story=q, variant=f"{kind}{init}",
                options=[(str(i), i) for i in range(takes + 1)], answer=ans, explain=why)


def wake_order(policy, arrivals, prios):
    """Order in which blocked tasks are woken by successive semGive."""
    if policy == "fifo":
        return list(arrivals)
    return sorted(arrivals, key=lambda t: (prios[t], arrivals.index(t)))


def quiz_queue(rng):
    names = rng.sample(["tacheA", "tacheB", "tacheC", "tacheD"], rng.randint(3, 4))
    vals = rng.sample([20, 50, 90, 100, 120, 150, 200], len(names))
    prios = dict(zip(names, vals))
    arrivals = names[:]
    rng.shuffle(arrivals)
    policy = rng.choice(["fifo", "prio"])
    nth = rng.randint(1, 2)
    order = wake_order(policy, arrivals, prios)
    flag = "SEM_Q_FIFO" if policy == "fifo" else "SEM_Q_PRIORITY"
    q = (f"S = semBCreate({flag}, SEM_EMPTY). Bloquent sur semTake(S), dans cet ordre : " +
         ", ".join(f"{t} (priorité {prios[t]})" for t in arrivals) +
         f". (VxWorks : 0 = priorité la plus haute.) Quelle tâche le {'1er' if nth == 1 else '2e'} "
         f"semGive(S) réveille-t-il ?")
    why = (("SEM_Q_FIFO : la plus ancienne dans la file d'abord (ordre d'arrivée)." if policy == "fifo"
            else "SEM_Q_PRIORITY : la plus prioritaire (plus petit numéro) d'abord, quel que soit "
                 "l'ordre d'arrivée.") +
           " Ordre de réveil : " + " → ".join(order) + ".")
    return dict(mode="quiz", title="SEM_Q_FIFO ou SEM_Q_PRIORITY ?", story=q, variant=policy,
                options=[(t, t) for t in names], answer=order[nth - 1], explain=why)


OWNER_OPTS = [("semGive retourne ERROR : le sémaphore reste pris", "error"),
              ("Le sémaphore est rendu (valeur 1), c'est permis", "given"),
              ("L'appel bloque", "block"),
              ("Le semTake passe (reprise récursive)", "recursive")]


def quiz_owner(rng):
    kind = rng.choice(["M", "B"])
    case = rng.choice(["other", "other", "recursive"])
    create = creation_call(kind, 1, "SEM_Q_PRIORITY")
    if case == "other":
        q = (f"S = {create}. tacheA fait semTake(S) puis commence sa section critique. tacheB fait "
             f"alors semGive(S). Que se passe-t-il ?")
        ans = "error" if kind == "M" else "given"
        why = ("Mutex (semMCreate) : il a une PROPRIÉTAIRE, seule tacheA peut le rendre ; le semGive "
               "de tacheB retourne ERROR." if kind == "M" else
               "Sémaphore binaire : pas de propriétaire, n'importe quelle tâche (ou ISR) peut faire "
               "semGive ; c'est ce qui permet la synchronisation… et c'est dangereux pour une "
               "exclusion mutuelle : ici tacheB a cassé la protection de tacheA.")
    else:
        q = (f"S = {create}. tacheA fait semTake(S), puis appelle une fonction qui refait "
             f"semTake(S, WAIT_FOREVER). Que se passe-t-il ?")
        ans = "recursive" if kind == "M" else "block"
        why = ("Mutex : reprise récursive autorisée par la propriétaire, il faudra autant de semGive."
               if kind == "M" else
               "Sémaphore binaire : il vaut 0, tacheA se bloque sur elle-même (auto-interblocage). Le "
               "mutex (semMCreate) l'évite grâce à la reprise récursive.")
    return dict(mode="quiz", title="Mutex ou binaire : la propriétaire", story=q, variant=ans,
                options=list(OWNER_OPTS), answer=ans, explain=why)


QUIZZES = [quiz_binary, quiz_queue, quiz_owner]


def random_item(rng):
    """Next item after the fixed course scenarios."""
    r = rng.random()
    if r < 0.3:
        return dict(mode="build", scn=random_build(rng))
    if r < 0.65:
        return rng.choice(BUGS)(rng)
    return rng.choice(QUIZZES)(rng)


# ---------------- coverage cases (stable ids) ----------------

COURSE_SHORT = {"mutex": "1 sémaphore à 1", "isr": "1 sémaphore à 0, l'ISR fait semGive",
                "rdv": "2 sémaphores à 0, give puis take", "nres": "1 compteur à N = 2",
                "prodcons": "vides = N, pleins = 0, mtx = 1", "mbox": "libres = 1, présents = 0"}
def _random_nres(rng):
    """random_build() restricted to the N-resources variant."""
    while True:
        sc = random_build(rng)
        if sc["key"].startswith("nres"):
            return sc


def _random_prodcons(rng):
    """random_build() restricted to the producer / consumer variant."""
    while True:
        sc = random_build(rng)
        if sc["key"].startswith("prodcons"):
            return sc


# (case id, group, question, answer, factory(rng) -> item)
CASES = (
    [("cours:" + sc["key"], "Scénarios du cours", sc["title"], COURSE_SHORT[sc["key"]],
      (lambda rng, sc=sc: dict(mode="build", scn=sc))) for sc in SCENARIOS]
    + [("build:nres", "Constructions aléatoires", "N tampons DMA (N aléatoire)", "compteur à N",
        lambda rng: dict(mode="build", scn=_random_nres(rng))),
       ("build:prodcons", "Constructions aléatoires", "Producteur / consommateur aléatoire",
        "vides = N, pleins = 0, mtx = 1",
        lambda rng: dict(mode="build", scn=_random_prodcons(rng)))]
    + [("bug:pc_order_prod", "Trouve le bug", "Prod/cons : ordre des semTake du producteur",
        "mtx pris avant vides : interblocage", lambda rng: bug_prodcons_order(rng, "prod")),
       ("bug:pc_order_cons", "Trouve le bug", "Prod/cons : ordre des semTake du consommateur",
        "mtx pris avant pleins : interblocage", lambda rng: bug_prodcons_order(rng, "cons")),
       ("bug:pc_init", "Trouve le bug", "Prod/cons : création des sémaphores", "vides doit valoir N",
        bug_prodcons_init),
       ("bug:mutex_init", "Trouve le bug", "Écran partagé : création du sémaphore",
        "exclusion mutuelle : valeur initiale 1", bug_mutex_init),
       ("bug:isr_take", "Trouve le bug", "ISR → tâche : qui fait quoi ?", "l'ISR ne fait jamais semTake",
        bug_isr_take),
       ("bug:rdv", "Trouve le bug", "Rendez-vous : ordre take / give", "signaler avant d'attendre", bug_rdv),
       ("bug:nres_init", "Trouve le bug", "N tampons DMA : création", "compteur initialisé à N",
        bug_nres_init),
       ("bug:mbox", "Trouve le bug", "Boîte aux lettres : quel semGive ?", "la réceptrice rend « libre »",
        bug_mbox),
       ("bug:owner", "Trouve le bug", "Mutex rendu par une autre tâche", "seule la propriétaire le rend",
        bug_mutex_owner)]
    + [("quiz:binary", "Quiz", "Binaire ou compteur : combien de semTake ?",
        "binaire plafonne à 1, compteur cumule", quiz_binary),
       ("quiz:queue", "Quiz", "SEM_Q_FIFO / PRIORITY : qui est réveillée ?",
        "FIFO = arrivée, PRIORITY = plus petit numéro", quiz_queue),
       ("quiz:owner", "Quiz", "Mutex ou binaire : la propriétaire",
        "mutex : ERROR ou récursif ; binaire : rendu ou bloque", quiz_owner)]
)
assert set(BUGS) <= {c[4] for c in CASES} | {bug_prodcons_order} and set(QUIZZES) <= {c[4] for c in CASES}


def case_list():
    return [dict(id=cid, group=g, hidden=q, full=f"{q} → {a}") for cid, g, q, a, _ in CASES]


def item_for(case_id, rng):
    """A fresh item of the given case (the course scenario, or a random draw of that kind)."""
    item = dict(next(c[4] for c in CASES if c[0] == case_id)(rng))
    item["case"] = case_id
    return item


def case_of(item):
    """Case id of an item (set by item_for; course scenarios are recognised by their key)."""
    if "case" in item:
        return item["case"]
    if item["mode"] == "build":
        key = item["scn"]["key"]
        if any(sc["key"] == key for sc in SCENARIOS):
            return "cours:" + key
        return "build:" + ("nres" if key.startswith("nres") else "prodcons")
    raise KeyError(item.get("title"))


def pick_case(rng, items, status):
    """Draw a case id: never done or failed ones weigh 4; a done random kind weighs 1
    and a done course scenario is not drawn again."""
    ids = [it["id"] for it in items]
    weights = [(0 if i.startswith("cours:") else 1) if status.get(i) == "ok" else 4 for i in ids]
    return rng.choices(ids, weights)[0]


def check_markup(markup, palette):
    """Self-test helper: banner markup renders without leftover braces, nothing is
    nested in bold, and every colour key exists."""
    for m in _TOKEN.finditer(markup):
        key = m.group(1)
        assert key is None or key.startswith("#") or key in palette, (key, markup)
        assert m.group(3) is None or "{" not in m.group(3), ("markup nested in bold", markup)
    plain = _TOKEN.sub("", markup)
    assert "{" not in plain and "}" not in plain and "**" not in plain, markup


# ======================================================================
# Self-test
# ======================================================================

def selftest():
    tk_, gv = ("take", 0), ("give", 0)
    # every course solution is correct
    for scn in SCENARIOS:
        r = verify(scn, scn["solution"])
        assert r["ok"], (scn["key"], r["message"])
        assert r["trace"] and r["model"].all_finished(r["trace"][-1][2]), scn["key"]

    rdv = scenario("rdv")
    # both tasks take first -> deadlock (course warning 4.3.3)
    bad = dict(init=[0, 0], slots=[[("take", 1), ("give", 0)], [("take", 0), ("give", 1)]])
    r = verify(rdv, bad)
    assert r["kind"] == "deadlock" and "Interblocage" in r["message"], r
    # one shared semaphore: a task can consume its own signal
    r = verify(rdv, dict(init=[0], slots=[[gv, tk_], [gv, tk_]]))
    assert r["kind"] == "violation", r
    # nothing at all
    assert verify(rdv, empty_config(rdv, 2))["kind"] == "violation"

    isr = scenario("isr")
    r = verify(isr, dict(init=[0], slots=[[tk_], [gv]]))
    assert r["kind"] == "isr_take", r
    assert verify(isr, dict(init=[1], slots=[[gv], [tk_]]))["kind"] == "violation"
    r = verify(isr, dict(init=[0], slots=[[None], [tk_]]))
    assert r["kind"] == "deadlock", r

    mutex = scenario("mutex")
    assert verify(mutex, dict(init=[0], slots=[[tk_, gv], [tk_, gv]]))["kind"] == "deadlock"
    assert verify(mutex, dict(init=[2], slots=[[tk_, gv], [tk_, gv]]))["kind"] == "violation"
    assert verify(mutex, empty_config(mutex))["kind"] == "violation"
    # forgetting semGive: second loop turn blocks forever
    assert verify(mutex, dict(init=[1], slots=[[tk_, None], [tk_, gv]]))["kind"] == "deadlock"

    nres = scenario("nres")
    three = lambda v: dict(init=[v], slots=[[tk_, gv]] * 3)
    assert verify(nres, three(2))["ok"]
    assert verify(nres, three(1))["kind"] == "restrictive"
    assert verify(nres, three(3))["kind"] == "violation"

    pc = scenario("prodcons")
    no_mtx = dict(init=[2, 0], slots=[[("take", 0), None, None, ("give", 1)],
                                      [("take", 1), None, None, ("give", 0)]])
    assert verify(pc, no_mtx)["kind"] == "violation"
    no_full = dict(init=[1], slots=[[tk_, None, gv, None], [tk_, None, gv, None]])
    assert verify(pc, no_full)["kind"] == "violation"   # consumer may read an empty buffer
    # mtx taken BEFORE vides in the producer -> deadlock when buffer is full
    swapped = dict(init=[2, 0, 1], slots=[[("take", 2), ("take", 0), ("give", 2), ("give", 1)],
                                          [("take", 1), ("take", 2), ("give", 2), ("give", 0)]])
    assert verify(pc, swapped)["kind"] == "deadlock"

    mb = scenario("mbox")
    assert verify(mb, dict(init=[1, 1], slots=[[("take", 0), ("give", 1)],
                                               [("take", 1), ("give", 0)]]))["kind"] == "violation"
    # binary semaphore: successive gives count for one; counting: they add up
    isr3 = dict(key="isr3", actors=[T("isr", [SLOT], reps=3, isr=True), T("t", [SLOT, W("x")])],
                zones={}, data={})
    for kind, expect in (("B", 1), ("C", 3)):
        m = Model(isr3, dict(init=[0], slots=[[("give", 0)], [None]], types=[kind]))
        st = m.initial()
        for _ in range(3):
            st = m.apply(st, 0)[0]
        assert st[1][0] == expect, (kind, st)
        assert binary_takes(kind, 0, 3, 5) == expect
    assert binary_takes("B", 1, 2, 3) == 1 and binary_takes("C", 1, 2, 2) == 2
    # mutex: same owner OK, recursion OK; binary re-take blocks itself
    assert verify(mutex, dict(init=[1], slots=[[tk_, gv], [tk_, gv]], types=["M"]))["ok"]
    rec = dict(key="rec", actors=[T("t", [SLOT, SLOT, W("x"), SLOT, SLOT])], zones={}, data={})
    rec_cfg = lambda k: dict(init=[1], slots=[[tk_, tk_, gv, gv]], types=[k])
    assert verify(rec, rec_cfg("M"))["ok"]
    assert verify(rec, rec_cfg("B"))["kind"] == "deadlock"
    # mutex given by another task: forbidden
    b = bug_mutex_owner(random.Random(0))
    assert verify(b["scn"], b["cfg"])["kind"] == "owner"
    ok_owner = dict(b["cfg"], slots=[[tk_, gv], [None, None]])
    assert verify(b["scn"], ok_owner)["ok"]
    # wait queue policy: three tasks block, one give wakes the oldest (FIFO) or the highest prio
    qs = dict(key="q", actors=[dict(T(n, [SLOT]), prio=p) for n, p in
                               (("a", 100), ("b", 20), ("c", 50))] + [T("g", [SLOT])], zones={}, data={})
    for pol, woken in (("fifo", 0), ("prio", 1)):
        m = Model(qs, dict(init=[0], slots=[[tk_], [tk_], [tk_], [gv]], queues=[pol]))
        st = m.initial()
        for a in (0, 1, 2, 3):
            st = m.apply(st, a)[0]
        assert m.finished(st, woken) and sum(m.finished(st, a) for a in range(3)) == 1, (pol, st)
    assert wake_order("fifo", ["x", "y"], {"x": 9, "y": 1}) == ["x", "y"]
    assert wake_order("prio", ["x", "y"], {"x": 9, "y": 1}) == ["y", "x"]
    # parametrised variants
    for N in range(2, 6):
        sc = make_nres(N, N + 1)
        assert verify(sc, sc["solution"])["ok"]
        bad = lambda v: dict(init=[v], slots=[[tk_, gv]] * (N + 1))
        assert verify(sc, bad(N - 1))["kind"] == "restrictive"
        assert verify(sc, bad(N + 1))["kind"] == "violation"
        for pc in ((1, 1), (2, 1), (1, 2), (2, 2)):
            if N > 3 and pc != (1, 1):
                continue
            sc = make_prodcons(N, *pc)
            assert verify(sc, sc["solution"])["ok"], (N, pc)
            sw = dict(init=[N, 0, 1], slots=[list(x) for x in sc["solution"]["slots"]])
            sw["slots"][0] = [("take", 2), ("take", 0), ("give", 2), ("give", 1)]
            assert verify(sc, sw)["kind"] == "deadlock", (N, pc)
    # 1000 random items: variety, every bug really breaks, its line is in the listing
    rng = random.Random(5)
    cache, seen = {}, set()
    for _ in range(1000):
        it = random_item(rng)
        if it["mode"] == "build":
            sc = it["scn"]
            seen.add(("build", sc["key"]))
            if sc["key"] not in cache:
                cache[sc["key"]] = verify(sc, sc["solution"])["ok"]
            assert cache[sc["key"]], sc["key"]
        elif it["mode"] == "bug":
            k = (it["title"], repr(it["cfg"]))
            if k not in cache:
                cache[k] = verify(it["scn"], it["cfg"])["kind"]
            assert cache[k] in it["kinds"], (it["title"], cache[k], it["kinds"])
            decl, tasks = code_listing(it["scn"], it["cfg"], it["names"])
            ids = {i for i, _ in decl} | {i for lines in tasks for i, _ in lines}
            assert it["bug_ids"] <= ids, it["title"]
            seen.add(("bug", it["title"].split(",")[0], cache[k]))
        else:
            assert it["answer"] in [v for _, v in it["options"]], it
            seen.add(("quiz", it["title"], it["variant"]))
    kinds = {x[0] for x in seen}
    assert kinds == {"build", "bug", "quiz"}
    builds = {x[1] for x in seen if x[0] == "build"}
    assert {f"nres{N}" for N in range(2, 6)} <= builds and len(builds) >= 12, builds
    bugs = {x[2] for x in seen if x[0] == "bug"}
    assert {"deadlock", "violation", "isr_take", "owner", "restrictive"} <= bugs, bugs
    assert any("producteur / consommateur" in x[1] for x in seen if x[0] == "bug")
    quiz = {x for x in seen if x[0] == "quiz"}
    assert {q[2] for q in quiz if q[1].startswith("Mutex")} == {"error", "given", "block", "recursive"}
    assert {q[2] for q in quiz if q[1].startswith("SEM_Q")} == {"fifo", "prio"}
    assert {q[2] for q in quiz if q[1].startswith("Binaire")} == {"B0", "B1", "C0", "C1"}
    # choice helpers
    assert parse_choice("semGive(S2)") == ("give", 1) and parse_choice("—") is None
    assert choice_label(("take", 2)) == "semTake(S3)"
    assert len(choices_for(3)) == 7
    # coverage: every case enumerated once, drawable, its texts well formed
    items = case_list()
    ids = [it["id"] for it in items]
    assert len(ids) == len(set(ids)) == len(SCENARIOS) + 2 + 9 + len(QUIZZES), ids
    rng = random.Random(13)
    for cid in ids:
        for _ in range(4):
            it = item_for(cid, rng)
            assert case_of(it) == cid and case_of({k: v for k, v in it.items() if k != "case"}
                                                  if it["mode"] == "build" else it) == cid, cid
            scn = it.get("scn")
            pal = palette_for(scn, it.get("names"))
            texts = [it.get("explain", ""), it.get("story", "")]
            if scn:
                texts += [scn["story"], scn["explain"]]
            for t in texts:
                check_markup(colorize(as_lines(t), pal), pal)
    # course texts: short lines with bullets
    for sc in SCENARIOS:
        assert all(len(line) < 260 for line in sc["explain"].split("\n")), sc["key"]
        assert sc["explain"].startswith("- ") and "\n- " in sc["explain"], sc["key"]
    assert colorize("tache1 prend S1 puis {S2|S2} et **x**", palette_for(scenario("rdv"), None)) == \
        "{tache1|tache1} prend {S1|S1} puis {S2|S2} et **x**"
    # the normal draw favours the cases never done or failed
    status = {i: "ok" for i in ids}
    status["quiz:owner"] = "ko"
    draws = [pick_case(rng, items, status) for _ in range(600)]
    assert draws.count("quiz:owner") > 0.2 * len(draws), draws.count("quiz:owner")
    assert not any(d.startswith("cours:") for d in draws)
    assert set(pick_case(rng, items, {}) for _ in range(2000)) == set(ids)
    print("semaphores selftest OK")
    return 0


# ======================================================================
# User interface (tkinter)
# ======================================================================

BG = "#fdfdfd"
PANEL = "#eef1f6"
INK = "#222"
OK_FG = "#1e8449"
KO_FG = "#c0392b"
F_TITLE = ("Helvetica", 19, "bold")
F_TEXT = ("Helvetica", 13)
F_MED = ("Helvetica", 14, "bold")
F_BTN = ("Helvetica", 12, "bold")
F_OP = ("Helvetica", 11)
F_SMALL = ("Helvetica", 11)
F_MONO = (MONO, 9)
ACTOR_COLORS = ["#2980b9", "#8e44ad", "#16a085"]
ISR_COLOR = "#d35400"
SEM_COLORS = ["#c0392b", "#2c3e50", "#b7950b"]
CANVAS_W, CANVAS_H = 920, 250
LIST_W = 36                      # coverage list width (characters)
_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-ZÀÂÉÈÊÎÔÙÛÇ«(])")


def actor_color(actor, a):
    return ISR_COLOR if actor["isr"] else ACTOR_COLORS[a % 3]


def palette_for(scn, sem_names):
    """Colour keys of the banners: the same colours as the drawing (tasks, ISR, semaphores)."""
    pal = {sem_name(k): SEM_COLORS[k] for k in range(MAX_SEMS)}
    pal.update({n: SEM_COLORS[k] for k, n in enumerate(sem_names or [])})
    if scn:
        pal.update({act["name"]: actor_color(act, a) for a, act in enumerate(scn["actors"])})
    return pal


def colorize(text, palette):
    """Wrap every task / semaphore name found outside existing markup with its colour."""
    names = sorted(palette, key=len, reverse=True)
    if not names:
        return text
    rx = re.compile(r"(?<![\w{])(" + "|".join(re.escape(n) for n in names) + r")(?![\w|])")
    out, pos = [], 0
    for m in _TOKEN.finditer(text):
        out.append(rx.sub(lambda x: "{%s|%s}" % (x.group(1), x.group(1)), text[pos:m.start()]))
        out.append(m.group(0))
        pos = m.end()
    out.append(rx.sub(lambda x: "{%s|%s}" % (x.group(1), x.group(1)), text[pos:]))
    return "".join(out)


def as_lines(text, bullet=True):
    """A long paragraph -> one short line (bullet) per sentence; markup texts are kept."""
    if "\n" in text or text.startswith("- "):
        return text
    parts = [p for p in _SENT.split(text.strip()) if p]
    return "\n".join(("- " if bullet else "") + p for p in parts)


def verdict(ok, head, bullets=""):
    line = "{%s|%s %s}" % (OK_FG if ok else KO_FG, "✔" if ok else "✘", head)
    return line + ("\n" + bullets if bullets else "")


class Banner(RichText):
    """RichText that re-measures its height when its width changes."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._fit_w = 0
        self.bind("<Configure>", self._fit, add="+")

    def _fit(self, ev):
        if ev.width == self._fit_w:
            return
        self._fit_w = ev.width
        n = self.count("1.0", "end", "displaylines")
        n = n[0] if isinstance(n, tuple) else (n or 1)
        self.config(height=max(1, min(self.max_lines, n)))


def fit_panel(cov, list_w):
    """Narrow the coverage panel (keeps the window under 1280 px).
    Works around a layout quirk of ui_common.Coverage.build: the hint label
    "double-clic = rejouer ce cas" is packed side='bottom' AFTER the list, so it
    lands to the right of the scrollbar and widens the panel by ~150 px."""
    cov.listbox.config(width=list_w)
    for w in cov.body.winfo_children():
        if w.winfo_class() == "Label" and "double-clic" in str(w.cget("text")):
            w.pack_forget()
            w.pack(side="bottom", before=cov.listbox)
        elif w.winfo_class() == "Frame":
            for b in w.winfo_children():
                b.config(font=("Helvetica", 9))


class SemApp:
    def __init__(self, root, cover_path=None):
        import tkinter as tk
        self.tk = tk
        self.root = root
        root.title("Le bon sémaphore (SysTRe 4.3-4.4)")
        root.configure(bg=BG)
        self.cases = case_list()
        self.cov = Coverage("semaphores", self.cases, self.pick_case)
        if cover_path:
            self.cov.path = cover_path
            self.cov._load()
        panel = self.cov.build(root)
        fit_panel(self.cov, LIST_W)
        panel.pack(side="right", fill="y")
        main = tk.Frame(root, bg=BG)
        main.pack(side="left", fill="both", expand=True)
        self.title = tk.Label(main, font=F_TITLE, bg=BG, fg=INK)
        self.title.pack(pady=(6, 0))
        self.story = Banner(main, font=F_TEXT, bg=BG, fg="#333", width=60, max_lines=5)
        self.story.pack(fill="x", padx=10)
        self.cfg_frame = tk.Frame(main, bg=BG)
        self.cfg_frame.pack(fill="x", padx=10, pady=4)
        bar = tk.Frame(main, bg=BG)
        bar.pack(pady=3)

        def button(text, cmd, color):
            b = tk.Button(bar, text=text, command=cmd, font=F_BTN, bg=color, fg="white",
                          activebackground=color, relief="flat", padx=7, pady=3)
            b.pack(side="left", padx=3)
            return b

        self.b_sim = button("Simuler ▶", self.simulate, "#27ae60")
        self.b_step = button("Pas suivant", self.step_once, "#2980b9")
        self.b_end = button("Fin ⏭", self.jump_end, "#5d6d7e")
        self.b_sol = button("Solution", self.show_solution, "#b7950b")
        self.b_next = button("Suivant ▶", self.next_scenario, "#8e44ad")
        self.b_replay = button("Rejouer", self.replay_all, "#2c3e50")
        self.score_lbl = tk.Label(bar, font=F_MED, bg=BG, fg=INK)
        self.score_lbl.pack(side="left", padx=8)
        self.canvas = tk.Canvas(main, width=CANVAS_W, height=CANVAS_H, bg=BG, highlightthickness=0)
        self.canvas.pack(padx=10)
        self.text = Banner(main, font=F_TEXT, bg="#fbfbf3", fg=INK, width=60, max_lines=8)
        self.text.pack(fill="x", padx=10, pady=(2, 8))
        self.after_id = None
        self.replay_all()

    # ---------- flow ----------
    def replay_all(self):
        self.stop_anim()
        self.items = [item_for("cours:" + sc["key"], None) for sc in SCENARIOS]
        self.rng = random.Random()
        self.idx = 0
        self.visited = 1
        self.score = 0
        self.attempts = 0
        self.solved = set()
        self.shown_solution = -1
        self.load_scenario()

    def pick_case(self, case_id):
        """Coverage panel: play this case now (a fresh draw for a random kind)."""
        self.stop_anim()
        self.items.insert(self.idx + 1, item_for(case_id, self.rng))
        self.idx += 1
        self.visited = max(self.visited, self.idx + 1)
        self.load_scenario()

    def next_scenario(self):
        self.idx += 1
        if self.idx >= len(self.items):
            # favour the cases never done or failed
            self.items.append(item_for(pick_case(self.rng, self.cases, self.cov.status), self.rng))
        self.visited = max(self.visited, self.idx + 1)
        self.load_scenario()

    def record(self, ok):
        """Coverage: a success of this item is final, a failure counts until it is redone."""
        if self.item_ok:
            return
        self.item_ok = ok
        self.cov.record(case_of(self.item), ok)

    def update_score(self):
        self.score_lbl.config(text=f"Score : {self.score}/{self.visited} · essais : {self.attempts}")

    def grid_frame(self, widget, k):
        """Lay the k-th panel of the configuration area out (5 per row, 3 for code)."""
        per_row = 3 if self.mode == "bug" else 5
        widget.grid(row=k // per_row, column=k % per_row, sticky="nw", padx=3, pady=2)

    def mk(self, text):
        """Plain or markup text -> markup with task / semaphore names in their colour."""
        return colorize(text, self.palette)

    def load_scenario(self, cfg=None):
        self.stop_anim()
        self.item = self.items[self.idx]
        self.mode = self.item["mode"]
        self.result, self.trace, self.pos = None, [], 0
        self.answered = False
        self.item_ok = False
        case = case_of(self.item)
        if case.startswith("cours:"):
            k = next(i for i, sc in enumerate(SCENARIOS) if "cours:" + sc["key"] == case)
            where = f"(cours {k + 1}/{len(SCENARIOS)})"
        else:
            where = "(aléatoire)"
        for w in self.cfg_frame.winfo_children():
            w.destroy()
        self.op_widgets = []
        if self.mode == "quiz":
            self.scn = None
            self.palette = {}
            self.title.config(text=f"{self.item['title']}   {where}")
            self.story.set("**Question de cours (ch. 4.3) : un seul essai.**")
            for b in (self.b_sim, self.b_step, self.b_end, self.b_sol):
                b.config(state="disabled")
            self.build_quiz_ui()
            self.canvas.delete("all")
            self.canvas.config(height=1)
            self.set_text("Choisis une réponse.")
            self.update_score()
            return
        self.canvas.config(height=CANVAS_H)
        for b in (self.b_sim, self.b_step, self.b_end, self.b_sol):
            b.config(state="normal")
        self.scn = self.item["scn"]
        if self.mode == "bug":
            self.fixed_cfg = self.item["cfg"]
            self.palette = palette_for(self.scn, self.item["names"])
            self.story.palette = self.palette
            self.title.config(text=f"{self.item['title']}   {where}")
            self.story.set(self.mk(as_lines(self.scn["story"])) +
                           "\n- **Ce code contient UNE erreur : clique la ligne fautive** (un seul essai). "
                           "« Simuler » exécute le code tel quel.")
            self.build_listing_ui()
            self.set_text("Lis le code, trouve la ligne fautive et clique-la.\n"
                          "- Tu peux d'abord « Simuler » pour voir ce qui se passe.")
        else:
            self.palette = palette_for(self.scn, None)
            self.story.palette = self.palette
            self.title.config(text=f"{self.scn['title']}   {where}")
            self.story.set(self.mk(self.scn["story"]))
            self.build_config_ui(cfg or empty_config(self.scn, 1))
            self.set_text("Choisis le nombre de sémaphores et leurs valeurs initiales, place les "
                          "semTake / semGive, puis « Simuler ».\n"
                          "- Le simulateur essaie **TOUS les entrelacements** (l'ISR peut survenir à tout moment).")
        self.update_score()
        self.draw_state(None, None)

    def build_quiz_ui(self):
        tk = self.tk
        box = tk.Frame(self.cfg_frame, bg=BG)
        box.pack(fill="x")
        q = Banner(box, font=("Helvetica", 14), bg=BG, fg=INK, width=60, max_lines=8)
        q.pack(fill="x", pady=4)
        q.set(as_lines(self.item["story"], bullet=False))
        row = tk.Frame(box, bg=BG)
        row.pack(anchor="w", pady=4)
        self.quiz_buttons = []
        for label, val in self.item["options"]:
            b = tk.Button(row, text=label, font=F_MED, bg="#5d6d7e", fg="white", relief="flat",
                          activebackground="#5d6d7e", padx=8, pady=3, wraplength=200,
                          command=lambda v=val: self.answer_quiz(v))
            b.pack(side="left", padx=4)
            self.quiz_buttons.append((b, val))

    def answer_quiz(self, v):
        if self.answered:
            return
        self.answered = True
        self.attempts += 1
        ok = v == self.item["answer"]
        if ok:
            self.score += 1
        self.record(ok)
        right = next(lbl for lbl, val in self.item["options"] if val == self.item["answer"])
        for b, val in self.quiz_buttons:
            b.config(bg="#27ae60" if val == self.item["answer"] else
                     ("#c0392b" if val == v else "#aab7b8"))
        self.update_score()
        self.set_text(verdict(ok, ("Exact : " if ok else "Réponse : ") + right,
                              as_lines(self.item["explain"])))

    def build_listing_ui(self):
        tk = self.tk
        decl, tasks = code_listing(self.scn, self.fixed_cfg, self.item["names"])
        self.line_buttons = {}

        def line(parent, lid, text, color=INK):
            if lid is None:
                w = tk.Label(parent, text=text, font=F_MONO, bg=BG, fg="#777", anchor="w")
            else:
                w = tk.Button(parent, text=text, font=F_MONO, bg=PANEL, fg=color, anchor="w",
                              relief="flat", padx=4, pady=1, bd=0, highlightthickness=0,
                              activebackground="#ffe082",
                              command=lambda: self.pick_line(lid))
                self.line_buttons[lid] = w
            w.pack(fill="x")
            return w

        fr = tk.LabelFrame(self.cfg_frame, text=" Création (main) ", font=F_MED, bg=BG, padx=4, pady=3)
        self.grid_frame(fr, 0)
        for lid, text in decl:
            line(fr, lid, text, SEM_COLORS[lid[1]])
        for a, lines in enumerate(tasks):
            actor = self.scn["actors"][a]
            color = actor_color(actor, a)
            fr = tk.LabelFrame(self.cfg_frame, text=f" {actor['name']} ", font=F_MED, fg=color, bg=BG,
                               padx=4, pady=3)
            self.grid_frame(fr, a + 1)
            ws = {}
            for lid, text in lines:
                w = line(fr, lid, text)
                if lid is not None:
                    ws[lid[2]] = w
            self.op_widgets.append(ws)

    def pick_line(self, lid):
        if self.answered:
            return
        self.answered = True
        self.attempts += 1
        ok = lid in self.item["bug_ids"]
        if ok:
            self.score += 1
        self.record(ok)
        self.update_score()
        self.mark_bug_lines(lid)
        self.set_text(verdict(ok, "Bien vu : c'est cette ligne." if ok else
                              "Réponse : la ligne surlignée en rouge.",
                              self.mk(as_lines(self.item["explain"])) +
                              "\n- « Simuler » montre la conséquence."))

    def mark_bug_lines(self, picked=None):
        for lid, w in self.line_buttons.items():
            if lid in self.item["bug_ids"]:
                w.config(bg="#f5b7b1")
            elif lid == picked:
                w.config(bg="#fdebd0")

    def build_config_ui(self, cfg):
        tk = self.tk
        for w in self.cfg_frame.winfo_children():
            w.destroy()
        semf = tk.LabelFrame(self.cfg_frame, text=" Sémaphores ", font=F_MED, bg=BG, padx=4, pady=3)
        self.grid_frame(semf, 0)
        tk.Label(semf, text="nombre :", font=F_TEXT, bg=BG).grid(row=0, column=0, sticky="e")
        self.nsems_var = tk.IntVar(value=len(cfg["init"]))
        tk.Spinbox(semf, from_=1, to=MAX_SEMS, width=3, font=F_MED, textvariable=self.nsems_var,
                   command=self.on_nsems, state="readonly").grid(row=0, column=1, sticky="w")
        self.init_vars = []
        for k in range(MAX_SEMS):
            v = tk.IntVar(value=cfg["init"][k] if k < len(cfg["init"]) else 0)
            self.init_vars.append(v)
            lbl = tk.Label(semf, text=f"{sem_name(k)} au départ :", font=F_TEXT, bg=BG,
                           fg=SEM_COLORS[k])
            sp = tk.Spinbox(semf, from_=0, to=MAX_INIT, width=3, font=F_MED, textvariable=v,
                            state="readonly")
            lbl.grid(row=k + 1, column=0, sticky="e")
            sp.grid(row=k + 1, column=1, sticky="w")
            v.widgets = (lbl, sp)
        self.slot_vars, self.slot_menus, self.op_widgets = [], [], []
        for a, actor in enumerate(self.scn["actors"]):
            color = actor_color(actor, a)
            head = actor["name"] + (" (ISR)" if actor["isr"] else "")
            if actor["reps"] > 1:
                head += f" ×{actor['reps']}"
            fr = tk.LabelFrame(self.cfg_frame, text=f" {head} ", font=F_MED, fg=color, bg=BG,
                               padx=4, pady=2)
            self.grid_frame(fr, a + 1)
            vars_a, menus_a, widgets_a = [], [], []
            si = 0
            for b, op in enumerate(actor["body"]):
                if op["kind"] == "slot":
                    ch = cfg["slots"][a][si]
                    si += 1
                    var = tk.StringVar(value=choice_label(ch))
                    menu = tk.OptionMenu(fr, var, *choices_for(len(cfg["init"])))
                    menu.config(font=F_OP, width=12, bg="#fff8e1", activebackground="#ffe082",
                                pady=1)
                    menu["menu"].config(font=F_OP)
                    menu.pack(fill="x", pady=1)
                    vars_a.append(var)
                    menus_a.append(menu)
                    widgets_a.append(menu)
                else:
                    lbl = tk.Label(fr, text=op["label"], font=F_OP, bg=PANEL, anchor="w")
                    lbl.pack(fill="x", pady=1)
                    widgets_a.append(lbl)
            self.slot_vars.append(vars_a)
            self.slot_menus.append(menus_a)
            self.op_widgets.append(widgets_a)
        self.on_nsems()

    def on_nsems(self):
        n = self.nsems_var.get()
        for k, v in enumerate(self.init_vars):
            for w in v.widgets:
                if k < n:
                    w.grid()
                else:
                    w.grid_remove()
        opts = choices_for(n)
        for vars_a, menus_a in zip(self.slot_vars, self.slot_menus):
            for var, menu in zip(vars_a, menus_a):
                if var.get() not in opts:
                    var.set("—")
                m = menu["menu"]
                m.delete(0, "end")
                for o in opts:
                    m.add_command(label=o, command=lambda v=var, o=o: v.set(o))

    def read_config(self):
        if self.mode != "build":
            return self.fixed_cfg
        n = self.nsems_var.get()
        return dict(init=[self.init_vars[k].get() for k in range(n)],
                    slots=[[parse_choice(v.get()) for v in vars_a] for vars_a in self.slot_vars])

    def show_solution(self):
        if self.mode == "bug":
            if not self.answered:
                self.answered = True
                self.attempts += 1
                self.record(False)
                self.update_score()
            self.mark_bug_lines()
            self.set_text(verdict(False, "Réponse : la ligne fautive est en rouge (sans point).",
                                  self.mk(as_lines(self.item["explain"]))))
            return
        if self.mode != "build":
            return
        sol = self.scn["solution"]
        self.result, self.trace, self.pos = None, [], 0
        self.record(False)
        self.build_config_ui(dict(init=list(sol["init"]), slots=[list(s) for s in sol["slots"]]))
        self.set_text("{%s|Solution du cours chargée (sans point) : « Simuler » pour la voir tourner.}\n"
                      % OK_FG + self.mk(self.scn["explain"]))
        self.shown_solution = self.idx

    def simulate(self):
        self.stop_anim()
        self.reset_highlight()
        cfg = self.read_config()
        self.result = verify(self.scn, cfg)
        if self.mode == "build":
            self.attempts += 1
            if self.shown_solution != self.idx:
                self.record(self.result["ok"])
        if (self.mode == "build" and self.result["ok"] and self.idx not in self.solved
                and self.shown_solution != self.idx):
            self.solved.add(self.idx)
            self.score += 1
        self.update_score()
        self.trace, self.pos = self.result["trace"], 0
        self.set_text("Simulation en cours… (exécution "
                      + ("représentative" if self.result["ok"] else "qui mène au problème") + ")")
        self.draw_state(None, None)
        self.after_id = self.root.after(600, self.auto_play)

    def auto_play(self):
        self.after_id = None
        if self.step_once() and self.pos < len(self.trace):
            self.after_id = self.root.after(650, self.auto_play)

    def stop_anim(self):
        if self.after_id is not None:
            self.root.after_cancel(self.after_id)
            self.after_id = None

    def step_once(self):
        if not self.trace or self.pos >= len(self.trace):
            return False
        step = self.trace[self.pos]
        self.pos += 1
        self.draw_state(step, self.pos)
        if self.pos >= len(self.trace):
            self.finish()
        return True

    def jump_end(self):
        self.stop_anim()
        if not self.trace:
            return
        self.pos = len(self.trace) - 1
        self.step_once()

    def finish(self):
        r = self.result
        if r["ok"]:
            text = verdict(True, f"Correct : {r['n_states']} états explorés, aucun problème.",
                           "- Aucun interblocage, aucune donnée perdue, aucune section critique violée.")
        else:
            names = {"deadlock": "INTERBLOCAGE", "violation": "ERREUR", "isr_take": "ISR INTERDITE",
                     "restrictive": "TROP RESTRICTIF", "owner": "MUTEX"}
            text = verdict(False, names[r["kind"]], self.mk(as_lines(r["message"])))
        if self.mode == "bug":
            if self.answered:
                text += "\n**Le bug :**\n" + self.mk(as_lines(self.item["explain"]))
            else:
                text += "\n**À toi : quelle ligne du code est fautive ?**"
        else:
            text += "\n**Le cours :**\n" + self.mk(self.scn["explain"])
        self.set_text(text)

    def set_text(self, markup):
        self.text.palette = self.palette
        self.text.set(self.mk(markup))

    # ---------- drawing ----------
    def reset_highlight(self):
        for widgets_a in self.op_widgets:
            for w in (widgets_a.values() if isinstance(widgets_a, dict) else widgets_a):
                w.config(bg="#fff8e1" if isinstance(w, self.tk.OptionMenu) else PANEL)
        if self.mode == "bug" and self.answered:
            self.mark_bug_lines()

    def draw_state(self, step, pos):
        c = self.canvas
        c.delete("all")
        if self.mode == "quiz":
            return
        actors = self.scn["actors"]
        if self.result is None:
            m = Model(self.scn, self.read_config())
            state = m.initial()
        else:
            m = self.result["model"]
            state = step[2] if step else m.initial()
        acting = step[0] if step else None
        error = step[3] if step else None
        self.reset_highlight()
        if step:
            for b in step[4]:
                w = self.op_widgets[acting][b]
                w.config(bg="#f5b7b1" if error else "#abebc6")
        n = len(actors)
        bw = min(300, (CANVAS_W - 20) / n - 10)
        for a, actor in enumerate(actors):
            x = 10 + a * (bw + 10)
            done = m.finished(state, a)
            k = m.blocked_on(state, a)
            if error and a == acting:
                fill, status = "#f1948a", "ERREUR"
            elif k is not None:
                fill, status = "#f5b7b1", f"BLOQUÉE sur {m.sname(k)}"
            elif done:
                fill, status = "#d5d8dc", "terminée"
            elif a == acting:
                fill, status = "#abebc6", "s'exécute"
            else:
                fill, status = PANEL, ("prête" if not actor["isr"] else "peut survenir à tout moment")
            color = actor_color(actor, a)
            c.create_rectangle(x, 6, x + bw, 96, fill=fill, outline=color, width=3)
            c.create_text(x + bw / 2, 24, text=actor["name"], font=F_MED, fill=color)
            c.create_text(x + bw / 2, 50, text=status, font=("Helvetica", 12, "bold"),
                          fill="#922b21" if (k is not None or error) else INK, width=bw - 6)
            prog = m.progs[a]
            pc = state[0][a]
            nxt = "fin" if pc >= len(prog) else op_label(prog[pc], m.names)
            c.create_text(x + bw / 2, 78, text=f"prochaine : {nxt}   ({min(pc, len(prog))}/{len(prog)})",
                          font=F_SMALL, fill="#555", width=bw - 6)
        # semaphores
        y = 110
        for k in range(m.nsems):
            x = 10 + k * 232
            c.create_rectangle(x, y, x + 222, y + 70, fill="white", outline=SEM_COLORS[k], width=3)
            short = len(m.sname(k)) <= 4
            c.create_text(x + 52, y + 35, text=f"{m.sname(k)}{' ' if short else chr(10)}= {state[1][k]}",
                          font=("Helvetica", 17 if short else 14, "bold"), fill=SEM_COLORS[k],
                          justify="center")
            qn = [actors[b]["name"] for b in state[2][k]]
            c.create_text(x + 106, y + 18, anchor="w", text="file d'attente :", font=F_SMALL, fill="#555")
            c.create_text(x + 106, y + 44, anchor="w", text="\n".join(qn) or "vide",
                          font=("Helvetica", 11, "bold"), fill="#c0392b" if qn else "#888")
        # zones and data
        x = 10 + max(m.nsems, 1) * 232
        lines = []
        for zi, z in enumerate(m.zone_names):
            zd = self.scn["zones"][z]
            lines.append(f"{zd['label']} : {state[3][zi]} / {zd['cap']} max")
        for di, d in enumerate(m.data_names):
            dd = self.scn["data"][d]
            lines.append(f"{dd['label']} : {state[4][di]}")
        c.create_text(x, y + 35, anchor="w", text="\n".join(lines), font=F_TEXT, fill="#34495e",
                      width=CANVAS_W - x - 4)
        # event log
        if step:
            txt = f"Pas {pos}/{len(self.trace)} : " + " ; ".join(step[1])
            c.create_text(10, 203, anchor="w", text=txt, font=("Helvetica", 12, "bold"),
                          fill="#c0392b" if error else INK, width=CANVAS_W - 20)
        if error or (self.result and not self.result["ok"] and pos == len(self.trace)):
            c.create_rectangle(8, 222, CANVAS_W - 8, 248, fill="#fdecea", outline="#c0392b")
            c.create_text(14, 235, anchor="w", text="✘ Problème : voir l'explication ci-dessous.",
                          font=("Helvetica", 12, "bold"), fill="#c0392b", width=CANVAS_W - 30)
        elif self.result and self.result["ok"] and pos == len(self.trace):
            c.create_rectangle(8, 222, CANVAS_W - 8, 248, fill="#e9f7ef", outline="#27ae60")
            c.create_text(14, 235, anchor="w", text="✔ Toutes les tâches ont terminé sans problème.",
                          font=("Helvetica", 12, "bold"), fill="#1e8449")


def smoke(hold_ms=500):
    """Open the window, play through the coverage panel, check the window size."""
    import tempfile
    import tkinter as tk
    from pathlib import Path
    root = tk.Tk()
    app = SemApp(root, cover_path=Path(tempfile.mkdtemp()) / "cov.json")
    root.update()
    app.cov._toggle()                         # open the panel
    root.update()
    sizes = []
    # course scenario 1 with the course solution -> ok
    app.show_solution()
    app.result = verify(app.scn, app.read_config())
    assert app.result["ok"]
    for case in ("cours:prodcons", "build:prodcons", "bug:pc_order_prod", "quiz:queue", "bug:nres_init"):
        row = app.cov._row_ids.index(case)
        app.cov.listbox.selection_clear(0, "end")
        app.cov.listbox.selection_set(row)
        app.cov._clicked()                    # double-click on the case
        assert case_of(app.item) == case, (case, case_of(app.item))
        root.update()
        sizes.append((root.winfo_width(), root.winfo_height(), case))
    app.pick_line(next(iter(app.item["bug_ids"])))
    assert app.cov.status["bug:nres_init"] == "ok"
    app.simulate()
    app.jump_end()
    root.update()
    sizes.append((root.winfo_width(), root.winfo_height(), "bug:nres_init simulated"))
    for w, h, case in sizes:
        print(f"semaphores smoke: window {w}x{h} with the panel open ({case})")
        assert w <= 1280 and h <= 1040, (w, h, case)
    root.after(hold_ms, root.destroy)
    root.mainloop()
    return 0


def main():
    import tkinter as tk
    root = tk.Tk()
    SemApp(root)
    root.mainloop()


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    if "--smoke" in sys.argv:
        hold = next((int(a.split("=")[1]) for a in sys.argv if a.startswith("--hold=")), 500)
        sys.exit(smoke(hold))
    main()
