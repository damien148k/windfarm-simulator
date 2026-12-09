# Étape 2 : calcule une seule image pour vérifier le calage.
. "$PSScriptRoot\outils\_env.ps1"
$t = Read-Host "À quel instant de la vidéo (en secondes) voulez-vous l'aperçu ?"
$t = $t.Trim().Replace(",", ".")
Lancer-Blender "scene_blender.py" @("config.json", "apercu", $t)
$code = $LASTEXITCODE
Write-Host ""
Write-Host "L'image est dans le dossier « travail » (apercu_....jpg)."
Pause-Fin
exit $code
