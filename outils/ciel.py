# -*- coding: utf-8 -*-
"""Détection du ciel dans une image équirectangulaire (numpy seul, fonctionne dans Blender).
Renvoie un masque 0-255 : 255 = ciel (l'éolienne y est visible), 0 = premier plan (arbre, maison...)."""
import numpy as np


def _flou_boite(a, r):
    if r <= 0:
        return a
    k = 2 * r + 1
    p = np.pad(a, ((r, r), (r, r)), mode="edge").astype(np.float32)
    c = p.cumsum(0); c = np.vstack([np.zeros((1, c.shape[1]), np.float32), c])
    p = (c[k:] - c[:-k]) / k
    c = p.cumsum(1); c = np.hstack([np.zeros((c.shape[0], 1), np.float32), c])
    return (c[:, k:] - c[:, :-k]) / k


def masque_ciel(rgb, reglages=None):
    """rgb : tableau HxWx3 uint8 (image réduite, par ex. 1344x672)."""
    r = reglages or {}
    tol = float(r.get("tolerance_couleur", 0.10))
    tol_grad = float(r.get("tolerance_texture", 0.035))
    h, w, _ = rgb.shape
    img = rgb.astype(np.float32) / 255.0
    gris = img.mean(axis=2)
    # Couleur de référence du ciel : le haut de l'image (rangées 2 à 12 %), d'abord globale,
    # puis par bandes de colonnes quand la bande ressemble bien au ciel global.
    haut = img[int(h * 0.02):int(h * 0.12)]
    glob = np.median(haut.reshape(-1, 3), axis=0)
    ref = np.tile(glob, (w, 1)).astype(np.float32)
    bande = max(8, w // 64)
    for x0 in range(0, w, bande):
        loc = np.median(haut[:, x0:x0 + bande].reshape(-1, 3), axis=0)
        if np.abs(loc - glob).max() < 0.08:
            ref[x0:x0 + bande] = loc
    lum_ref = ref.mean(axis=1)[None, :]
    lum = gris
    teinte = img / np.maximum(lum[..., None], 1e-3)
    teinte_ref = ref / np.maximum(lum_ref[..., None], 1e-3)
    d_teinte = np.abs(teinte - teinte_ref).max(axis=2)
    rel = lum / np.maximum(lum_ref, 1e-3)
    gx = np.abs(np.diff(gris, axis=1, append=gris[:, -1:]))
    gy = np.abs(np.diff(gris, axis=0, append=gris[-1:, :]))
    grad = np.maximum(gx, gy)
    # Ciel : même teinte que le haut du ciel, à peine plus sombre (brume vers l'horizon), lisse.
    semblable = (d_teinte < tol * 1.2) & (rel > 0.62) & (rel < 1.25) & (grad < tol_grad)
    # Le ciel doit être relié au haut de l'image : on descend chaque colonne jusqu'au premier
    # obstacle franc (4 pixels non-ciel de suite ; les fines branches laissent passer).
    non = ~semblable
    solide = non[:-3] & non[1:-2] & non[2:-1] & non[3:]
    solide = np.vstack([solide, np.ones((3, w), bool)])
    premier = np.argmax(solide, axis=0)
    lignes = np.arange(h)[:, None]
    dessus = lignes < premier[None, :]
    # Pas de ciel sous l'horizon + 3 % (la route, le toit de la voiture...)
    dessus &= lignes < int(h * 0.53)
    m = (dessus & semblable).astype(np.float32)
    m = _flou_boite(m, 1)
    return (np.clip(m, 0, 1) * 255).astype(np.uint8)


LARGEUR_MASQUE, HAUTEUR_MASQUE = 1344, 672


def ecrire_pgm(chemin, m):
    h, w = m.shape
    with open(chemin, "wb") as f:
        f.write(b"P5\n%d %d\n255\n" % (w, h))
        f.write(np.ascontiguousarray(m, dtype=np.uint8).tobytes())


def lire_image_video(ffmpeg, video, t, w=LARGEUR_MASQUE, h=HAUTEUR_MASQUE):
    import subprocess
    cmd = [ffmpeg, "-v", "error", "-ss", "%.3f" % t, "-i", video, "-frames:v", "1",
           "-vf", "scale=%d:%d" % (w, h), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    data = subprocess.run(cmd, check=True, stdout=subprocess.PIPE).stdout
    return np.frombuffer(data[:w * h * 3], np.uint8).reshape(h, w, 3)


# Filtre ffmpeg : [0] vidéo, [1] éoliennes RGBA, [2] masque gris -> vidéo avec éoliennes masquées
FILTRE_AVEC_MASQUE = (
    "[0:v]split[v][r0];[1:v][r0]scale2ref[t][r1];[2:v][r1]scale2ref[m][r2];[r2]nullsink;"
    "[m]format=gray[mg];[t]format=rgba,split[c][t2];[t2]alphaextract[a];"
    "[a][mg]blend=all_mode=multiply[am];[c][am]alphamerge[e];[v][e]overlay=format=auto{fin}")
FILTRE_SANS_MASQUE = "[1:v][0:v]scale2ref[e][v];[v][e]overlay=format=auto{fin}"


# ---------------------------------------------------------------------------
# Version précise : bande horizontale de l'image en pleine résolution
# ---------------------------------------------------------------------------
BANDE_HAUT, BANDE_BAS = 0.15, 0.56     # fractions de la hauteur de l'image 360


def _reference_ciel(img_haut, w):
    glob = np.median(img_haut.reshape(-1, 3), axis=0)
    ref = np.tile(glob, (w, 1)).astype(np.float32)
    bande = max(8, w // 64)
    for x0 in range(0, w, bande):
        loc = np.median(img_haut[:, x0:x0 + bande].reshape(-1, 3), axis=0)
        if np.abs(loc - glob).max() < 0.08:
            ref[x0:x0 + bande] = loc
    return ref


def _ressemble(img, ref, tol):
    lum = img.mean(axis=2)
    lum_ref = ref.mean(axis=1)[None, :]
    teinte = img / np.maximum(lum[..., None], 1e-3)
    teinte_ref = ref / np.maximum(lum_ref[..., None], 1e-3)
    d_teinte = np.abs(teinte - teinte_ref).max(axis=2)
    rel = lum / np.maximum(lum_ref, 1e-3)
    return (d_teinte < tol * 1.2) & (rel > 0.62) & (rel < 1.25), lum


def _remplir_segments(sem, atteint, axe):
    """Tout segment continu de ciel (le long d'une ligne ou d'une colonne) qui touche une zone
    déjà atteinte devient atteint."""
    if axe == 0:
        return _remplir_segments(sem.T, atteint.T, 1).T
    h, w = sem.shape
    debut = sem.copy()
    debut[:, 1:] &= ~sem[:, :-1]
    etiq = np.cumsum(debut.ravel()).reshape(h, w)
    etiq[~sem] = 0
    touche = np.zeros(etiq.max() + 1, bool)
    touche[etiq[atteint & sem]] = True
    touche[0] = False
    return touche[etiq]


def masque_ciel_precis(bande_rgb, hauteur_image, reglages=None):
    """bande_rgb : rangées [BANDE_HAUT, BANDE_BAS] de l'image, pleine résolution (uint8).
    1) repérage grossier (image /4) de la ligne d'obstacles, colonne par colonne ;
    2) contour affiné pixel par pixel d'après la couleur du ciel, en pleine résolution."""
    r = reglages or {}
    tol = float(r.get("tolerance_couleur", 0.10))
    tol_grad = float(r.get("tolerance_texture", 0.035))
    k = 4
    H, W, _ = bande_rgb.shape
    Hc, Wc = H // k, W // k
    img = bande_rgb.astype(np.float32) * (1.0 / 255.0)
    petit = img[:Hc * k, :Wc * k].reshape(Hc, k, Wc, k, 3).mean(axis=(1, 3))
    haut = petit[:max(4, Hc // 10)]
    ref_c = _reference_ciel(haut, Wc)
    sem_c, lum_c = _ressemble(petit, ref_c, tol)
    gx = np.abs(np.diff(lum_c, axis=1, append=lum_c[:, -1:]))
    gy = np.abs(np.diff(lum_c, axis=0, append=lum_c[-1:, :]))
    sem_c &= np.maximum(gx, gy) < tol_grad * 1.5
    # Ciel « relié » : on part du haut de la bande et on se propage à travers les zones de ciel
    # (horizontalement et verticalement), ce qui contourne les couronnes d'arbres.
    atteint = np.zeros_like(sem_c)
    atteint[:max(2, Hc // 20)] = sem_c[:max(2, Hc // 20)]
    # Ciel enfermé (sous une couronne d'arbre, entre deux troncs) : accepté s'il est clair
    # comme le ciel et nettement au-dessus de l'horizon (un mur reste plus sombre ou plus bas) ;
    # il sert alors de point de départ, comme le haut de l'image.
    rel_c = lum_c / np.maximum(ref_c.mean(axis=1)[None, :], 1e-3)
    hor_c = int(hauteur_image * (0.53 - BANDE_HAUT)) // k
    lig_c = np.arange(Hc)[:, None]
    atteint |= sem_c & (rel_c >= float(r.get("clarte_ciel_enferme", 0.78))) & (lig_c < hor_c - 3)
    for _ in range(40):
        avant = atteint.sum()
        atteint = _remplir_segments(sem_c, atteint, axe=1)
        atteint = _remplir_segments(sem_c, atteint, axe=0)
        if atteint.sum() == avant:
            break
    # marge d'un pixel réduit autour du ciel trouvé : c'est la couleur fine qui tranche ensuite
    dil = atteint.copy()
    dil[1:] |= atteint[:-1]; dil[:-1] |= atteint[1:]
    dil[:, 1:] |= atteint[:, :-1]; dil[:, :-1] |= atteint[:, 1:]
    grand = np.repeat(np.repeat(dil, k, axis=0), k, axis=1)
    grand = np.pad(grand, ((0, H - grand.shape[0]), (0, W - grand.shape[1])), mode="edge")
    lignes = np.arange(H)[:, None]
    horizon = int(hauteur_image * (0.53 - BANDE_HAUT))
    dessus = grand & (lignes < horizon)
    ref = np.repeat(ref_c, k, axis=0)
    ref = np.vstack([ref, np.repeat(ref[-1:], W - ref.shape[0], axis=0)])
    sem, _ = _ressemble(img, ref, tol)
    m = (dessus & sem).astype(np.float32)
    m = _flou_boite(m, 1)
    return (np.clip(m, 0, 1) * 255).astype(np.uint8)


def taille_video(ffmpeg, video, defaut=(5376, 2688)):
    """Largeur et hauteur de la vidéo (lues par ffmpeg)."""
    import subprocess, re
    try:
        r = subprocess.run([ffmpeg, "-hide_banner", "-i", video], stderr=subprocess.PIPE, stdout=subprocess.PIPE)
        m = re.search(rb"Video:.*?(\d{3,5})x(\d{3,5})", r.stderr)
        if m:
            return int(m.group(1)), int(m.group(2))
    except Exception:
        pass
    return defaut


def bande(W, H):
    # bornes paires : ffmpeg ne découpe pas une hauteur impaire en YUV 4:2:0
    y0, y1 = int(H * BANDE_HAUT) // 2 * 2, int(H * BANDE_BAS) // 2 * 2
    return y0, y1


def filtre_bande(W, H, fin=""):
    """[0] vidéo, [1] éoliennes RGBA, [2] masque gris de la bande -> vidéo avec éoliennes masquées."""
    y0, _ = bande(W, H)
    return ("[1:v][0:v]scale2ref[t][v];[2:v]pad=%d:%d:0:%d:black,format=gray[mg];"
            "[t]format=rgba,split[c][t2];[t2]alphaextract[a];[a][mg]blend=all_mode=multiply[am];"
            "[c][am]alphamerge[e];[v][e]overlay=format=auto%s" % (W, H, y0, fin))


def lire_bande_video(ffmpeg, video, t, W, H):
    import subprocess
    y0, y1 = bande(W, H)
    cmd = [ffmpeg, "-v", "error", "-ss", "%.3f" % t, "-i", video, "-frames:v", "1",
           "-vf", "crop=%d:%d:0:%d" % (W, y1 - y0, y0), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    data = subprocess.run(cmd, check=True, stdout=subprocess.PIPE).stdout
    return np.frombuffer(data[:W * (y1 - y0) * 3], np.uint8).reshape(y1 - y0, W, 3)
