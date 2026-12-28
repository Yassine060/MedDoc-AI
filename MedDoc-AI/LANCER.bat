@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  MedDoc AI - lancement
echo ============================================
if not exist ".venv\Scripts\python.exe" (
  echo Creation de l'environnement Python...
  py -m venv .venv
  if errorlevel 1 (
    echo ERREUR : Python introuvable. Installez Python 3.11 ou plus recent depuis python.org
    pause
    exit /b 1
  )
)
if not exist ".venv\.meddoc-installe-v4" (
  echo Premiere installation des dependances et du moteur OCR, patientez...
  echo Telechargement environ 120 Mo, une seule fois. Internet requis.
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo ERREUR pendant l'installation des dependances.
    pause
    exit /b 1
  )
  echo Preparation du moteur OCR francais/arabe/anglais...
  ".venv\Scripts\python.exe" -m scripts.preparer_ocr
  if errorlevel 1 (
    echo ATTENTION : OCR arabe peut-etre incomplet. Verifiez Internet puis relancez LANCER.bat.
  )
  echo Preparation des donnees de demonstration...
  ".venv\Scripts\python.exe" -m scripts.seed
  if errorlevel 1 (
    echo ERREUR pendant la preparation des donnees.
    pause
    exit /b 1
  )
  echo ok> ".venv\.meddoc-installe-v4"
) else (
  echo Installation deja faite, demarrage direct.
)
echo.
echo MedDoc AI demarre : le navigateur va s'ouvrir sur http://127.0.0.1:8000
echo Comptes demo : medecin@meddoc.local / secretaire@meddoc.local / admin@meddoc.local
echo Mot de passe demo : MedDoc2026!  (a changer avant tout usage reel)
echo Pour arreter le serveur : Ctrl+C, puis fermez cette fenetre.
echo Laissez cette fenetre ouverte pendant l'utilisation.
echo.
start /b cmd /c "timeout /t 3 /nobreak >nul & start http://127.0.0.1:8000"
".venv\Scripts\python.exe" -m uvicorn app.main:app --reload --port 8000
pause
