"""Terminal launcher for the SysTRe revision games (Linux, macOS, Windows).

Arrow keys + Enter, or the game number. Standard library only.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

GAMES_DIR = Path(__file__).resolve().parent / "jeux"

GAMES = [
    ("Quiz arcade (+ DS blanc)", "quiz_arcade.py", "Tout le cours",
     "Sprint, survie, revoir mes erreurs, DS blanc"),
    ("Exécutif cyclique & ARINC 653", "executif.py", "Architectures",
     "Construis la table de l'exécutif, puis les partitions ARINC"),
    ("États µC/OS-II", "etats_taches.py", "Noyau µC/OS-II",
     "Fais passer les tâches d'un état à l'autre"),
    ("Chrono d'interruption", "interruptions.py", "Interruptions",
     "Latence, temps de réponse, temps de retour"),
    ("La gigue du tick", "tick.py", "Temps et tick",
     "Gigue du tick, dérive de delay contre delayUntil"),
    ("La course au compteur", "course_cpt.py", "Concurrence",
     "Provoque (puis évite) la race condition"),
    ("Le bon sémaphore", "semaphores.py", "Synchronisation",
     "Exclusion mutuelle, synchronisation, rendez-vous"),
    ("Graphe d'allocation", "interblocage.py", "Interblocage",
     "Repère l'interblocage dans le graphe"),
    ("Qui tourne ? (Linux)", "linux_sched.py", "Linux temps réel",
     "SCHED_FIFO, SCHED_RR, SCHED_OTHER"),
    ("Construis le chronogramme", "chrono_ordo.py", "Ordonnancement",
     "RM, DM, EDF, LST et serveurs de tâches apériodiques"),
    ("Qui bloque qui ? (protocoles)", "ressources_ordo.py", "Partage de ressources",
     "PIP, OCPP, ICPP, B_i et temps de réponse"),
    ("Lis le code comme au DS", "ds_vxworks.py", "Sujet de DS",
     "Code VxWorks : incohérences et interblocages"),
]

# Claude-Code-like palette (truecolor ANSI).
ORANGE = "\x1b[38;2;217;119;87m"
BOLD = "\x1b[1m"
DIM = "\x1b[2m"
GREEN = "\x1b[32m"
RED = "\x1b[31m"
RESET = "\x1b[0m"
CLEAR = "\x1b[2J\x1b[H"
HIDE_CURSOR, SHOW_CURSOR = "\x1b[?25l", "\x1b[?25h"

WINDOWS = os.name == "nt"


def setup_console() -> None:
    """Enable UTF-8 output and ANSI escape codes (needed on Windows)."""
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    if WINDOWS:
        os.system("")  # turns on VT100 processing in the Windows console


def read_key() -> str:
    """Return 'up', 'down', 'enter', 'quit', a digit, or '' for anything else."""
    if WINDOWS:
        import msvcrt
        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):
            return {"H": "up", "P": "down"}.get(msvcrt.getwch(), "")
    else:
        import select
        import termios
        import tty
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        try:
            tty.setraw(fd)
            # Read raw bytes from the fd: sys.stdin would buffer the whole
            # escape sequence and hide it from select().
            data = os.read(fd, 1)
            if data == b"\x1b":
                if not select.select([fd], [], [], 0.05)[0]:
                    return "quit"  # lone Esc
                seq = os.read(fd, 8)
                return {b"[A": "up", b"[B": "down", b"OA": "up", b"OB": "down"}.get(seq[:2], "")
            ch = data.decode("utf-8", errors="ignore")
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
    if ch in ("\r", "\n"):
        return "enter"
    if ch in ("q", "Q", "\x03", "\x04"):
        return "quit"
    if ch in ("k", "K"):
        return "up"
    if ch in ("j", "J"):
        return "down"
    return ch if ch.isdigit() else ""


def header() -> str:
    width = min(shutil.get_terminal_size((60, 20)).columns - 2, 58)
    inner = width - 2
    line1 = f" {ORANGE}✻{RESET} {BOLD}Révision SysTRe{RESET}"
    line2 = f"   {DIM}Cours complet · DS{RESET}"
    pad1 = inner - len(" ✻ Révision SysTRe")
    pad2 = inner - len("   Cours complet · DS")
    return (f"{ORANGE}╭{'─' * inner}╮{RESET}\n"
            f"{ORANGE}│{RESET}{line1}{' ' * pad1}{ORANGE}│{RESET}\n"
            f"{ORANGE}│{RESET}{line2}{' ' * pad2}{ORANGE}│{RESET}\n"
            f"{ORANGE}╰{'─' * inner}╯{RESET}\n")


def render(cursor: int, status: str) -> str:
    out = [CLEAR, header(), f"\n  {DIM}↑↓ choisir · Entrée lancer · 1-12 direct · q quitter{RESET}\n\n"]
    title_w = max(len(g[0]) for g in GAMES) + 3
    for i, (title, _file, theme, _desc) in enumerate(GAMES):
        num = f"{i + 1:>2}."
        if i == cursor:
            out.append(f" {ORANGE}❯ {num} {BOLD}{title:<{title_w}}{RESET}{DIM}{theme}{RESET}\n")
        else:
            out.append(f"   {num} {title:<{title_w}}{DIM}{theme}{RESET}\n")
    out.append(f"\n  {ORANGE}⏵{RESET} {DIM}{GAMES[cursor][3]}{RESET}\n")
    out.append(f"\n  {status}\n" if status else "\n")
    return "".join(out)


def launch(index: int) -> str:
    title, filename, _theme, _desc = GAMES[index]
    path = GAMES_DIR / filename
    if not path.exists():
        return f"{RED}✘ {filename} introuvable{RESET}"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if WINDOWS else 0
    subprocess.Popen([sys.executable, str(path)], cwd=GAMES_DIR, creationflags=flags)
    return f"{GREEN}✔ Lancé : {title}{RESET} {DIM}(la fenêtre peut mettre une seconde){RESET}"


def menu_interactive() -> None:
    cursor, status, digits = 0, "", ""
    sys.stdout.write(HIDE_CURSOR)
    try:
        while True:
            sys.stdout.write(render(cursor, status))
            sys.stdout.flush()
            key = read_key()
            if key == "quit":
                break
            if key == "up":
                cursor, digits = (cursor - 1) % len(GAMES), ""
            elif key == "down":
                cursor, digits = (cursor + 1) % len(GAMES), ""
            elif key == "enter":
                status, digits = launch(cursor), ""
            elif key.isdigit():
                # "1" then "2" selects 12; a lone digit selects directly.
                digits = (digits + key)[-2:]
                n = int(digits)
                if not 1 <= n <= len(GAMES):
                    digits, n = key, int(key)
                if 1 <= n <= len(GAMES):
                    cursor = n - 1
    except KeyboardInterrupt:
        pass
    finally:
        sys.stdout.write(SHOW_CURSOR + CLEAR)
        sys.stdout.flush()


def menu_plain() -> None:
    """Fallback when stdin is not a terminal (IDE run panel, pipe...)."""
    for i, (title, _f, theme, _d) in enumerate(GAMES):
        print(f"{i + 1:>3}. {title:<34}{theme}")
    while True:
        try:
            choice = input("Numéro du jeu (q pour quitter) › ").strip()
        except (EOFError, KeyboardInterrupt):
            return
        if choice.lower() == "q":
            return
        if choice.isdigit() and 1 <= int(choice) <= len(GAMES):
            print(launch(int(choice) - 1))


def main() -> None:
    setup_console()
    if len(sys.argv) > 1:
        arg = sys.argv[1]
        if arg.isdigit() and 1 <= int(arg) <= len(GAMES):
            print(launch(int(arg) - 1))
        else:
            print(f"Usage : jouer.py [1-{len(GAMES)}]")
            sys.exit(1)
    elif sys.stdin.isatty() and sys.stdout.isatty():
        menu_interactive()
    else:
        menu_plain()


if __name__ == "__main__":
    main()
