# Planifie la sauvegarde quotidienne MedDoc AI dans le Planificateur de tâches Windows.
# Usage (PowerShell, depuis le dossier MedDoc-AI) :
#   .\scripts\planifier_sauvegarde.ps1 -Heure "02:00" -Dossier "D:\Sauvegardes\MedDoc"
param(
    [string]$Heure = "02:00",
    [string]$Dossier = "D:\Sauvegardes\MedDoc",
    [string]$NomTache = "MedDoc-AI-Sauvegarde"
)
$ErrorActionPreference = "Stop"
$Racine = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Racine ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) { $Python = "python" }
$Commande = "`"$Python`" -m scripts.backup --output `"$Dossier`" --chiffrer --garder 14"
$Action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c cd /d `"$Racine`" && $Commande" -WorkingDirectory $Racine
$Declencheur = New-ScheduledTaskTrigger -Daily -At $Heure
$Params = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $NomTache -Action $Action -Trigger $Declencheur `
    -Settings $Params -Description "Sauvegarde quotidienne chiffree MedDoc AI (base + originaux + PDF)" -Force | Out-Null
Write-Host "Tache planifiee '$NomTache' chaque jour a $Heure -> $Dossier"
Write-Host "Verifiez que MEDDOC_ENCRYPTION_KEY / MEDDOC_BACKUP_KEY sont definies dans l'environnement du service."
