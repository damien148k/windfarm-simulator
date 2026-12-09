# Simulateur d'éoliennes en vidéo 360

Incruste des éoliennes virtuelles, pales en mouvement, dans une vidéo 360
tournée en voiture ou à vélo avec une GoPro Max. Le film obtenu se regarde dans
VLC (PC ou Mac), GoPro Player, sur YouTube en 360 ou dans un casque VR (Meta Quest).

> Outil de concertation : il aide à se représenter un projet, mais ne remplace
> ni le photomontage réglementaire ni l'étude d'impact.

## Principe

1. La trace GPS de la GoPro donne la position de la caméra à chaque instant.
2. Blender recrée ce trajet avec une caméra 360 virtuelle, place les éoliennes
   à leurs coordonnées (altitude du sol prise sur le relief IGN), fait tourner
   les pales et calcule une image transparente pour chaque image de la vidéo.
3. Les éoliennes sont cachées par les collines (relief IGN) et par le premier
   plan : elles ne sont dessinées que là où la vidéo montre du ciel, donc les
   arbres, maisons et poteaux passent devant.
4. ffmpeg superpose ces images à la vidéo d'origine et garde le format 360.

## Ce qu'il faut

- Un PC Windows avec une carte NVIDIA RTX (testé avec une RTX 3080 Ti).
- [Blender 5.2 LTS](https://www.blender.org/download/lts/), installeur `.msi`
  (pas la version du Microsoft Store).
- ffmpeg : dans l'« Invite de commandes », taper `winget install Gyan.FFmpeg`.
- Pour préparer les vidéos : GoPro Player et Telemetry Extractor.
- Une connexion Internet (relief IGN et fond de carte).

Rien d'autre à installer : tout tourne avec le Python fourni par Blender.

## Utilisation

1. Télécharger ce dépôt (bouton vert **Code**, puis **Download ZIP**).
   **Avant de le décompresser** : clic droit sur le ZIP, **Propriétés**, cocher
   **Débloquer**, puis **OK**. Décompresser ensuite, par exemple dans Documents.
2. Faire un clic droit sur `Simulateur_eoliennes.ps1`, puis
   **Exécuter avec PowerShell** (sous Windows 11, cliquer d'abord sur
   « Afficher plus d'options »). Une fenêtre s'ouvre (la laisser ouverte),
   puis le simulateur s'affiche dans le navigateur.
3. Suivre les étapes à l'écran : nouveau projet, éoliennes, préparation,
   aperçu, film.

Le guide pas à pas est dans [MODE_EMPLOI.txt](MODE_EMPLOI.txt). L'ancienne
méthode avec les scripts `1_preparer.ps1` à `4_assembler.ps1` et `config.json`
est décrite dans [LISEZMOI.txt](LISEZMOI.txt).

### Si le script PowerShell ne se lance pas

- **Un double-clic ouvre le Bloc-notes** : c'est normal sous Windows. Utiliser
  le clic droit, **Exécuter avec PowerShell**.
- **La fenêtre s'ouvre et se ferme aussitôt, ou un message parle de
  « stratégie d'exécution »** : ouvrir PowerShell (menu Démarrer, taper
  PowerShell) et taper une seule fois :

  ```powershell
  Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
  ```

  puis répondre **O** (oui). Cela n'autorise que les scripts de votre compte.
- **Message « n'est pas signé numériquement » ou fichier « bloqué »** : les
  fichiers viennent d'Internet. Dans PowerShell, aller dans le dossier du
  simulateur et taper :

  ```powershell
  Get-ChildItem -Recurse | Unblock-File
  ```

- Si votre PC est géré par un service informatique qui interdit les scripts,
  ces réglages peuvent être refusés : il faut alors leur demander.

## Contenu

| Fichier | Rôle |
|---|---|
| `Simulateur_eoliennes.ps1` | Lance le simulateur (interface dans le navigateur) |
| `outils/interface.py`, `outils/interface.html` | Interface : projets, carte, aperçu, film |
| `outils/preparer.py` | Lit la télémétrie GoPro, télécharge le relief IGN, calcule le soleil |
| `outils/calage.py` | Trouve l'orientation de la caméra à partir du mouvement dans l'image |
| `outils/scene_blender.py` | Scène Blender : caméra 360, éoliennes, rendu |
| `outils/ciel.py` | Détecte le ciel pour faire passer le premier plan devant les éoliennes |
| `outils/assembler.py` | Superpose les éoliennes à la vidéo avec ffmpeg |
| `1_preparer.ps1` à `4_assembler.ps1`, `config.json` | Méthode manuelle, sans interface |
| `outils/_env.ps1` | Trouve Blender et ffmpeg (utilisé par les autres scripts) |
| `eoliennes.csv` | Exemple de liste d'éoliennes (coordonnées fictives) |

## Données non publiées

Les vidéos, la télémétrie, les modèles 3D, les projets (`projets/`) et les
fichiers de calcul (`travail/`) restent sur votre PC : le fichier `.gitignore`
les exclut du dépôt. Les modèles 3D de fabricants ne sont pas fournis : utilisez
votre propre fichier `.obj`, ou laissez le simulateur dessiner une éolienne
générique aux dimensions indiquées.

## Sources

Relief et fond de carte : IGN, Géoplateforme (data.geopf.fr). Carte : Leaflet.

## Licence

MIT : voir [LICENSE](LICENSE).
