# -*- coding: utf-8 -*-
"""
Étape 4 : superpose les images des éoliennes à la vidéo d'origine (ffmpeg),
puis marque le fichier comme « vidéo 360 » pour YouTube, VLC, casques VR...

  blender -b --factory-startup --python outils/assembler.py -- config.json
  ou : python outils/assembler.py config.json
"""
import json, os, struct, subprocess, sys, glob
import numpy as np

for _flux in (sys.stdout, sys.stderr):
    try:
        _flux.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


UUID_SPHERIQUE = bytes.fromhex("ffcc8263f8554a938814587a02521fdd")
XML_SPHERIQUE = (
    '<?xml version="1.0"?><rdf:SphericalVideo\n'
    'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"\n'
    'xmlns:GSpherical="http://ns.google.com/videos/1.0/spherical/">'
    '<GSpherical:Spherical>true</GSpherical:Spherical>'
    '<GSpherical:Stitched>true</GSpherical:Stitched>'
    '<GSpherical:StitchingSoftware>Simulation eoliennes 360</GSpherical:StitchingSoftware>'
    '<GSpherical:ProjectionType>equirectangular</GSpherical:ProjectionType>'
    '</rdf:SphericalVideo>').encode("utf-8")


def args_script():
    a = sys.argv
    return a[a.index("--") + 1:] if "--" in a else a[1:]


def boites(f, debut, fin):
    """Liste (type, position, taille, taille_entete) des boîtes MP4 entre debut et fin."""
    pos, res = debut, []
    while pos + 8 <= fin:
        f.seek(pos)
        taille, typ = struct.unpack(">I4s", f.read(8))
        ent = 8
        if taille == 1:
            taille = struct.unpack(">Q", f.read(8))[0]; ent = 16
        elif taille == 0:
            taille = fin - pos
        if taille < ent:
            break
        res.append((typ, pos, taille, ent))
        pos += taille
    return res


def marquer_360(chemin):
    """Ajoute la métadonnée « Spherical Video V1 » de Google dans la piste vidéo.
    Suppose que la boîte moov est à la fin du fichier (cas des fichiers produits ici)."""
    total = os.path.getsize(chemin)
    with open(chemin, "r+b") as f:
        racine = boites(f, 0, total)
        moov = next((b for b in racine if b[0] == b"moov"), None)
        if moov is None or moov[1] + moov[2] != total or moov[3] != 8:
            return False
        f.seek(moov[1]); data = bytearray(f.read(moov[2]))
        # recherche de la piste vidéo dans moov
        pos = 8
        while pos + 8 <= len(data):
            taille, typ = struct.unpack(">I4s", data[pos:pos + 8])
            if taille < 8:
                return False
            if typ == b"trak" and b"vide" in data[pos:pos + taille]:
                if UUID_SPHERIQUE in data[pos:pos + taille]:
                    return True
                boite = struct.pack(">I4s", 8 + 16 + len(XML_SPHERIQUE), b"uuid") + UUID_SPHERIQUE + XML_SPHERIQUE
                data[pos + taille:pos + taille] = boite
                data[pos:pos + 4] = struct.pack(">I", taille + len(boite))
                data[0:4] = struct.pack(">I", len(data))
                f.seek(moov[1]); f.write(data); f.truncate()
                return True
            pos += taille
    return False


def main():
    a = args_script()
    with open(a[0], encoding="utf-8") as fh:
        cfg = json.load(fh)
    dossier = os.path.dirname(os.path.abspath(a[0]))
    abs_ = lambda p: p if os.path.isabs(p) else os.path.normpath(os.path.join(dossier, p))
    travail = abs_(cfg.get("dossier_travail", "travail"))
    video = abs_(cfg["video"])
    fin = cfg.get("fin_s")
    deb = float(cfg.get("debut_s", 0) or 0)
    cands = sorted(glob.glob(os.path.join(travail, "rendu_%gs_*" % deb)), key=os.path.getmtime)
    if fin is not None:
        cands = [c for c in cands if c.endswith("rendu_%gs_%gs" % (deb, float(fin)))] or cands
    rendu = cands[-1] if cands else os.path.join(travail, "rendu")
    images = sorted(g for g in glob.glob(os.path.join(rendu, "img_*.png")) if os.path.getsize(g) > 0)
    if not images:
        raise SystemExit("Aucune image dans %s : lancer d'abord 3_rendu.ps1" % rendu)
    fps = float(cfg.get("fps", 29.97))
    fps_txt = ("30000/1001" if abs(fps - 29.97) < 0.01 else "60000/1001" if abs(fps - 59.94) < 0.01 else "24000/1001" if abs(fps - 23.976) < 0.01 else "%g" % fps)
    debut = float(cfg.get("debut_s", 0) or 0)
    sortie = abs_(cfg.get("film_final", "film_eoliennes_360.mp4"))
    base, ext = os.path.splitext(sortie)
    sortie = "%s_%s%s" % (base, os.path.basename(rendu).replace("rendu_", ""), ext)
    ffmpeg = os.environ.get("FFMPEG", "ffmpeg")
    enc = cfg.get("encodeur", "auto")
    essais = ["hevc_nvenc", "libx265"] if enc == "auto" else [enc]
    mc = cfg.get("masque_ciel", {}) or {}
    avec_masque = mc.get("actif", True)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import ciel
    n = len(images)
    ok = False
    for codec in essais:
        if codec == "hevc_nvenc":
            opts = ["-c:v", "hevc_nvenc", "-preset", "p6", "-rc", "vbr", "-cq", "22", "-b:v", "0"]
        elif codec == "libx265":
            opts = ["-c:v", "libx265", "-crf", "20", "-preset", "medium"]
        else:
            opts = ["-c:v", codec]
        entrees = [ffmpeg, "-y", "-hide_banner", "-loglevel", "warning", "-stats",
                   "-ss", "%.3f" % debut, "-i", video,
                   "-framerate", fps_txt, "-start_number", "1", "-i", os.path.join(rendu, "img_%05d.png")]
        if avec_masque:
            W, H = ciel.taille_video(ffmpeg, video)
            y0, y1 = ciel.bande(W, H)
            entrees += ["-f", "rawvideo", "-pix_fmt", "gray", "-s", "%dx%d" % (W, y1 - y0),
                        "-framerate", fps_txt, "-i", "pipe:0"]
            filtre = ciel.filtre_bande(W, H, fin="[s]")
        else:
            filtre = ciel.FILTRE_SANS_MASQUE.format(fin="[s]")
        cmd = entrees + ["-filter_complex", filtre, "-map", "[s]", "-map", "0:a?", "-frames:v", str(n)] + opts + [
            "-pix_fmt", "yuv420p", "-tag:v", "hvc1", "-c:a", "aac", "-b:a", "192k", "-movflags", "0", sortie]
        print("Assemblage de %d images avec %s%s..." % (n, codec, " et masquage par le ciel" if avec_masque else ""))
        try:
            if not avec_masque:
                subprocess.run(cmd, check=True)
            else:
                lecteur = subprocess.Popen(
                    [ffmpeg, "-v", "error", "-ss", "%.3f" % debut, "-i", video, "-frames:v", str(n),
                     # setpts : sans lui, ffmpeg double la première image après -ss et tous les masques
                     # arrivent avec une image de retard (l'éolienne passe alors devant les troncs).
                     "-vf", "setpts=PTS-STARTPTS,crop=%d:%d:0:%d" % (W, y1 - y0, y0), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                    stdout=subprocess.PIPE, bufsize=10 ** 8)
                ecrivain = subprocess.Popen(cmd, stdin=subprocess.PIPE)
                taille = W * (y1 - y0) * 3
                prec = None
                import time
                t0 = time.time()
                for k in range(n):
                    data = lecteur.stdout.read(taille)
                    if len(data) < taille:
                        m = prec if prec is not None else np.zeros((y1 - y0, W), np.uint8)
                    else:
                        m = ciel.masque_ciel_precis(np.frombuffer(data, np.uint8).reshape(y1 - y0, W, 3), H, mc)
                    prec = m
                    ecrivain.stdin.write(m.tobytes())
                    if k % 50 == 49:
                        reste = (time.time() - t0) / (k + 1) * (n - k - 1)
                        print("  masques : %d / %d, fin estimée dans %d min" % (k + 1, n, reste // 60 + 1), flush=True)
                ecrivain.stdin.close()
                lecteur.stdout.close(); lecteur.wait()
                if ecrivain.wait() != 0:
                    raise RuntimeError("code %d" % ecrivain.returncode)
            ok = True
            break
        except Exception as ex:
            print("  échec avec %s (%s)" % (codec, ex))
    if not ok:
        raise SystemExit("ffmpeg n'a pas pu produire le film.")
    if marquer_360(sortie):
        print("\nOK : %s (marqué comme vidéo 360)" % sortie)
    else:
        print("\nFilm créé : %s\nmais le marquage 360 a échoué : utiliser « Spatial Media Metadata Injector » de Google." % sortie)


if __name__ == "__main__":
    main()
