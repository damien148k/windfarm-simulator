# Étape 3 : calcule toutes les images des éoliennes.
. "$PSScriptRoot\outils\_env.ps1"
Write-Host "Calcul de toutes les images. Cela peut durer plusieurs heures."
Write-Host "Vous pouvez fermer cette fenêtre pour interrompre : en relançant, le calcul reprend où il s'était arrêté."
Lancer-Blender "scene_blender.py" @("config.json", "rendu")
$code = $LASTEXITCODE
Pause-Fin
exit $code
