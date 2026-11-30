@echo off
rem Lance le menu des jeux de revision SysTRe (Windows).
cd /d "%~dp0"
where py >nul 2>nul && (py -3 jouer.py %* & goto :eof)
where python >nul 2>nul && (python jouer.py %* & goto :eof)
echo Python 3 introuvable : installe-le depuis https://www.python.org (coche "Add to PATH").
pause
