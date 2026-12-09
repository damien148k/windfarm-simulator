# Étape 4 : superpose les éoliennes à la vidéo et produit le film 360.
. "$PSScriptRoot\outils\_env.ps1"
Lancer-Blender "assembler.py" @("config.json")
$code = $LASTEXITCODE
Pause-Fin
exit $code
