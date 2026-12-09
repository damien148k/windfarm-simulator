# Fonctions communes aux scripts PowerShell du simulateur.
# Ce fichier n'est pas lancé directement : les autres scripts le chargent.

$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

# Dossier du simulateur (celui qui contient config.json)
$Racine = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Racine

function Pause-Fin {
    Write-Host ""
    Read-Host "Appuyez sur Entrée pour fermer cette fenêtre" | Out-Null
}

function Trouver-Blender {
    if ($env:BLENDER -and (Test-Path -LiteralPath $env:BLENDER)) { return $env:BLENDER }
    $cmd = Get-Command blender.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { return $cmd.Source }
    $bases = @("$env:ProgramFiles\Blender Foundation", "$env:LOCALAPPDATA\Programs\Blender Foundation")
    foreach ($base in $bases) {
        if (-not (Test-Path -LiteralPath $base)) { continue }
        # Version la plus récente en premier (Blender 5.2 avant Blender 4.10)
        $dossiers = Get-ChildItem -LiteralPath $base -Directory | Sort-Object -Descending {
            $v = [regex]::Match($_.Name, '\d+(\.\d+)+').Value
            if ($v) { [version]$v } else { [version]"0.0" }
        }
        foreach ($d in $dossiers) {
            $exe = Join-Path $d.FullName "blender.exe"
            if (Test-Path -LiteralPath $exe) { return $exe }
        }
    }
    return $null
}

function Trouver-Ffmpeg {
    if ($env:FFMPEG -and (Test-Path -LiteralPath $env:FFMPEG)) { return $env:FFMPEG }
    $cmd = Get-Command ffmpeg.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { return $cmd.Source }
    foreach ($exe in @((Join-Path $Racine "ffmpeg.exe"), (Join-Path $PSScriptRoot "ffmpeg.exe"))) {
        if (Test-Path -LiteralPath $exe) { return $exe }
    }
    # Installé par winget mais fenêtre ouverte avant l'installation : PATH pas encore à jour
    $winget = Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Packages"
    if (Test-Path -LiteralPath $winget) {
        $trouve = Get-ChildItem -LiteralPath $winget -Recurse -Filter ffmpeg.exe -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($trouve) { return $trouve.FullName }
    }
    return $null
}

$env:BLENDER = Trouver-Blender
if (-not $env:BLENDER) {
    Write-Host ""
    Write-Host "ERREUR : Blender est introuvable." -ForegroundColor Red
    Write-Host "Installez Blender (installeur .msi) depuis https://www.blender.org/download/lts/"
    Write-Host "puis relancez ce script."
    Pause-Fin
    exit 1
}

$ff = Trouver-Ffmpeg
if ($ff) {
    $env:FFMPEG = $ff
} else {
    Write-Host ""
    Write-Host "ATTENTION : ffmpeg est introuvable. Installez-le avec la commande :" -ForegroundColor Yellow
    Write-Host "    winget install Gyan.FFmpeg"
    Write-Host "ou copiez ffmpeg.exe dans le dossier du simulateur, puis relancez ce script."
    Write-Host ""
}

# Lance un script Python du dossier « outils » avec le Python de Blender.
# Les arguments sont passés en tableau : « -- » arrive ainsi intact à Blender.
# Le code de sortie se lit ensuite dans $LASTEXITCODE.
function Lancer-Blender {
    param([string]$Script, [string[]]$Arguments = @())
    $tous = @("-b", "--factory-startup", "--python-exit-code", "1",
              "--python", (Join-Path $PSScriptRoot $Script), "--") + $Arguments
    & $env:BLENDER @tous
}
