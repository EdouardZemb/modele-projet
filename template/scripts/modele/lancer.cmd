@echo off
rem Fichier du modele, a ne pas modifier dans le projet. Le pendant de lancer.sh pour cmd.exe :
rem sous Windows, Codex lance la commande d'un hook par cmd.exe, qui ne trouve pas sh.
rem Il lance un script avec un Python 3.10 ou suivant qui fonctionne vraiment : le python3 du
rem Microsoft Store peut n'etre qu'un raccourci d'installation.
rem Aucun __pycache__ dans le projet, comme sous lancer.sh.
rem Ce fichier reste en ASCII, que cmd.exe lit dans toute page de codes, et sans etiquette, pour
rem tourner avec les fins de ligne LF du depot.
setlocal
set PYTHONDONTWRITEBYTECODE=1
set "ESSAI=import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
set "PY="
python3 -c "%ESSAI%" >nul 2>&1
if not errorlevel 1 set "PY=python3"
if not defined PY python -c "%ESSAI%" >nul 2>&1
if not defined PY if not errorlevel 1 set "PY=python"
if not defined PY py -3 -c "%ESSAI%" >nul 2>&1
if not defined PY if not errorlevel 1 set "PY=py -3"
if defined PY %PY% %*
rem Le code du script, sur sa propre ligne : cmd.exe remplace la variable en lisant la ligne.
if defined PY exit /b %errorlevel%
echo modele-projet : aucun Python 3.10 ou suivant (essais : python3, python, py -3). 1>&2
rem Sous --codex, tout code qui n'est ni 0 ni 2 laisserait Codex lancer la commande.
for %%a in (%*) do if "%%~a"=="--codex" exit /b 2
exit /b 1
