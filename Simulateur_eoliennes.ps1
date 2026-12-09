# Lance le simulateur d'éoliennes 360 : il s'ouvre dans le navigateur.
. "$PSScriptRoot\outils\_env.ps1"
$Host.UI.RawUI.WindowTitle = "Simulateur d'éoliennes 360 (laisser cette fenêtre ouverte)"
Write-Host "Ouverture du simulateur dans le navigateur..."
Write-Host "Laissez cette fenêtre ouverte pendant l'utilisation. Fermez-la pour quitter."
& $env:BLENDER -b --factory-startup --python (Join-Path $Racine "outils\interface.py")
Pause-Fin
