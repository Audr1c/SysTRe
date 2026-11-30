#!/bin/sh
# Lance le menu des jeux de révision SysTRe (Linux / macOS).
cd "$(dirname "$0")" && exec python3 jouer.py "$@"
