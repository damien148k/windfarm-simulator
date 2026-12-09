# Étape 1 : lit le GPS de la GoPro, télécharge le relief IGN, calcule le soleil.
. "$PSScriptRoot\outils\_env.ps1"
Lancer-Blender "preparer.py" @("config.json")
$code = $LASTEXITCODE
Pause-Fin
exit $code
