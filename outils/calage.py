# -*- coding: utf-8 -*-
"""
Calage automatique de l'orientation de la caméra 360, sans repère.

Principe : quand la voiture roule tout droit, le paysage « s'ouvre » depuis la direction
d'avancement (point d'expansion). On mesure, sur plusieurs passages en ligne droite,
où se trouve ce point dans l'image ; le cap GPS donne la direction réelle d'avancement.
L'écart entre les deux est le décalage à appliquer (decalage_cap_deg).

numpy + ffmpeg seulement (fonctionne avec le Python de Blender).
  python calage.py config.json      -> affiche et enregistre decalage_cap_deg
"""
import json, math, os, subprocess, sys
import numpy as np

L_IMG, H_IMG = 2048, 1024           # image réduite utilisée pour la mesure
BANDE = (0.38, 0.51)               # rangées juste au-dessus de l'horizon (le toit de la voiture est dessous)
LARGEUR_BLOC = 16
DECALAGE_MAX = 24                  # pixels (image réduite) entre deux images
ECART_S = 0.25                     # secondes entre les deux images comparées


def lire_gris(ffmpeg, video, t):
    cmd = [ffmpeg, "-v", "error", "-ss", "%.3f" % t, "-i", video, "-frames:v", "1",
           "-vf", "scale=%d:%d" % (L_IMG, H_IMG), "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    data = subprocess.run(cmd, check=True, stdout=subprocess.PIPE).stdout
    if len(data) < L_IMG * H_IMG:
        return None
    img = np.frombuffer(data[:L_IMG * H_IMG], np.uint8).reshape(H_IMG, L_IMG).astype(np.float32)
    return img[int(H_IMG * BANDE[0]):int(H_IMG * BANDE[1])]


def flux_horizontal(a, b):
    """Déplacement horizontal (pixels) de chaque bloc de colonnes entre a et b, et sa fiabilité."""
    ga = np.diff(a, axis=1, append=a[:, :1])
    gb = np.diff(b, axis=1, append=b[:, :1])
    nb = L_IMG // LARGEUR_BLOC
    couts = np.empty((2 * DECALAGE_MAX + 1, nb), np.float32)
    for i, s in enumerate(range(-DECALAGE_MAX, DECALAGE_MAX + 1)):
        d = (ga - np.roll(gb, -s, axis=1)) ** 2
        couts[i] = d.reshape(d.shape[0], nb, LARGEUR_BLOC).sum(axis=(0, 2))
    meilleur = couts.argmin(axis=0)
    # précision sous le pixel (parabole autour du minimum)
    i = np.clip(meilleur, 1, 2 * DECALAGE_MAX - 1)
    c0 = couts[i - 1, np.arange(nb)]; c1 = couts[i, np.arange(nb)]; c2 = couts[i + 1, np.arange(nb)]
    den = c0 - 2 * c1 + c2
    fin = np.where(den > 0, 0.5 * (c0 - c2) / np.maximum(den, 1e-6), 0.0)
    trie = np.sort(couts, axis=0)
    fiab = (trie[1] - trie[0]) / np.maximum(trie[0], 1.0)          # netteté du minimum
    texture = np.abs(ga).reshape(ga.shape[0], nb, LARGEUR_BLOC).mean(axis=(0, 2))
    bord = (meilleur > 0) & (meilleur < 2 * DECALAGE_MAX)
    return (i - DECALAGE_MAX + fin).astype(np.float32), fiab * (texture > 2.0) * bord


def point_expansion(u, poids):
    """Angle (degrés, 0 = centre de l'image, positif à droite) d'où le paysage s'ouvre.
    En ligne droite, le déplacement horizontal suit u = A·sin(angle - angle0) + B
    (B : petite rotation de la voiture). Ajustement robuste par moindres carrés."""
    nb = len(u)
    ang = np.radians((np.arange(nb) + 0.5) / nb * 360.0 - 180.0)
    w = np.minimum(poids, 3.0)
    ok = w > 0
    if ok.sum() < 12:
        return None, 0.0
    X = np.stack([np.sin(ang), np.cos(ang), np.ones(nb)], axis=1)
    for _ in range(6):
        sw = np.sqrt(w * ok)
        coef, *_ = np.linalg.lstsq(X * sw[:, None], u * sw, rcond=None)
        res = u - X @ coef
        s = np.median(np.abs(res[ok])) * 1.5 + 0.3
        ok = ok & (np.abs(res) < 3 * s)
    a, b, c = coef
    amp = math.hypot(a, b)
    t0 = math.degrees(math.atan2(-b, a))
    # qualité : part du mouvement expliquée par le modèle
    var_tot = np.average((u[ok] - np.average(u[ok], weights=w[ok])) ** 2, weights=w[ok])
    var_res = np.average((u[ok] - (X @ coef)[ok]) ** 2, weights=w[ok])
    qualite = max(0.0, 1 - var_res / max(var_tot, 1e-6)) if amp > 0.5 else 0.0
    return t0, qualite


def instants_lignes_droites(scene, decalage_gps, debut, fin, n_max=20):
    tr = np.array(scene["trajet"])
    t, x, y, cap = tr[:, 0], tr[:, 1], tr[:, 2], tr[:, 4]
    pas = scene["pas_trajet_s"]
    k = max(1, int(round(1.0 / pas)))
    candidats = []
    for i in range(k, len(t) - k):
        v = math.hypot(x[i + k] - x[i - k], y[i + k] - y[i - k]) / (2 * k * pas)
        dcap = abs(cap[i + k] - cap[i - k]) / (2 * k * pas)
        tv = t[i] + decalage_gps
        if v > 5.0 and dcap < 1.5 and debut + 1 < tv < fin - 1:
            candidats.append((tv, cap[i]))
    if not candidats:
        return []
    # répartis sur tout le trajet, au moins 3 s d'écart
    choix, dernier = [], -1e9
    for tv, c in candidats:
        if tv - dernier >= 2.0:
            choix.append((tv, c)); dernier = tv
    if len(choix) > n_max:
        idx = np.linspace(0, len(choix) - 1, n_max).round().astype(int)
        choix = [choix[i] for i in idx]
    return choix


def calculer_decalage(cfg, scene, video, ffmpeg="ffmpeg", journal=print):
    dec_gps = float(cfg.get("decalage_gps_s", 0.0))
    debut = float(cfg.get("debut_s", 0) or 0)
    fin = cfg.get("fin_s") or (scene["trajet"][-1][0] + dec_gps)
    instants = instants_lignes_droites(scene, dec_gps, debut, float(fin))
    if not instants:
        journal("Calage : aucune ligne droite assez rapide (plus de 18 km/h) dans le trajet.")
        return None
    mesures = []
    for tv, cap in instants:
        a = lire_gris(ffmpeg, video, tv)
        b = lire_gris(ffmpeg, video, tv + ECART_S)
        if a is None or b is None:
            continue
        u, p = flux_horizontal(a, b)
        t0, qualite = point_expansion(u, p)
        if t0 is None or qualite < 0.25:
            continue
        mesures.append(-t0)
        journal("  à %.1f s : direction d'avancement à %+.1f° du centre de l'image (fiabilité %.0f %%)" % (
            tv, t0, qualite * 100))
    if len(mesures) < 2:
        journal("Calage : mesures insuffisantes.")
        return None
    m = np.array(mesures)
    # médiane circulaire simple (les mesures sont proches les unes des autres)
    ref = m[0]
    m = (m - ref + 180) % 360 - 180 + ref
    med = float(np.median(m))
    garde = m[np.abs(m - med) < 8]
    valeur = float(np.median(garde)) if len(garde) else med
    valeur = (valeur + 180) % 360 - 180
    journal("Calage : décalage d'orientation = %.1f° (%d mesures concordantes sur %d)" % (
        valeur, len(garde), len(m)))
    return round(valeur, 1)


def main():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    chemin = a[0]
    with open(chemin, encoding="utf-8") as f:
        cfg = json.load(f)
    dossier = os.path.dirname(os.path.abspath(chemin))
    abs_ = lambda p: p if os.path.isabs(p) else os.path.normpath(os.path.join(dossier, p))
    with open(os.path.join(abs_(cfg.get("dossier_travail", "travail")), "scene.json"), encoding="utf-8") as f:
        scene = json.load(f)
    v = calculer_decalage(cfg, scene, abs_(cfg["video"]), os.environ.get("FFMPEG", "ffmpeg"))
    if v is not None and "--enregistrer" in a:
        cfg["decalage_cap_deg"] = v
        with open(chemin, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
        print("Enregistré dans %s" % chemin)


if __name__ == "__main__":
    main()
