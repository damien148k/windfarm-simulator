# -*- coding: utf-8 -*-
"""
Étape 1 : préparation des données.
Lit la trace GPS de la GoPro (CSV ou GPX de Telemetry Extractor), la liste des
éoliennes et le fichier config.json, interroge le relief IGN, puis écrit
travail/scene.json utilisé par Blender.

Lancement (Windows) : 1_preparer.ps1
Lancement manuel    : blender -b --factory-startup --python outils/preparer.py -- config.json
             ou     : python outils/preparer.py config.json
Uniquement la bibliothèque standard Python : fonctionne avec le Python fourni par Blender.
"""
import csv, json, math, os, sys, time, datetime, urllib.request, urllib.parse
import xml.etree.ElementTree as ET

for _flux in (sys.stdout, sys.stderr):
    try:
        _flux.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


R_TERRE = 6371008.8


# ----------------------------------------------------------------------------
# Utilitaires
# ----------------------------------------------------------------------------
def args_script():
    a = sys.argv
    return a[a.index("--") + 1:] if "--" in a else a[1:]


def charger_config(chemin):
    with open(chemin, encoding="utf-8") as f:
        cfg = json.load(f)
    cfg["_dossier"] = os.path.dirname(os.path.abspath(chemin))
    return cfg


def chemin_abs(cfg, p):
    if not p:
        return p
    return p if os.path.isabs(p) else os.path.normpath(os.path.join(cfg["_dossier"], p))


def nombre(s):
    if s is None:
        return None
    s = str(s).strip().replace(" ", "").replace(" ", "")
    if s == "":
        return None
    try:
        return float(s.replace(",", "."))
    except ValueError:
        return None


def lire_csv(chemin):
    with open(chemin, encoding="utf-8-sig", newline="") as f:
        texte = f.read()
    premiere = texte.splitlines()[0] if texte else ""
    sep = max([";", ",", "\t"], key=lambda c: premiere.count(c))
    lignes = list(csv.reader(texte.splitlines(), delimiter=sep))
    entetes = [h.strip() for h in lignes[0]]
    return entetes, [l for l in lignes[1:] if any(c.strip() for c in l)]


def trouver_colonne(entetes, *mots, exclure=()):
    for mot in mots:
        for i, h in enumerate(entetes):
            hl = h.lower()
            if mot in hl and not any(e in hl for e in exclure):
                return i
    return None


def parse_date(s):
    s = s.strip().replace("Z", "+00:00")
    for fmt in (None, "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
        try:
            d = datetime.datetime.fromisoformat(s) if fmt is None else datetime.datetime.strptime(s, fmt)
            if d.tzinfo is None:
                d = d.replace(tzinfo=datetime.timezone.utc)
            return d
        except ValueError:
            pass
    return None


# ----------------------------------------------------------------------------
# Lecture de la trace GPS
# ----------------------------------------------------------------------------
def lire_trace_csv(chemin):
    ent, lignes = lire_csv(chemin)
    i_lat = trouver_colonne(ent, "lat")
    i_lon = trouver_colonne(ent, "long", "lon")
    i_alt = trouver_colonne(ent, "alt")
    i_cts = trouver_colonne(ent, "cts", "video-time", "video time", "videotime")
    facteur_t = 1.0 if (i_cts is not None and "(s)" in ent[i_cts].lower().replace(" ", "")) else 1000.0
    i_date = trouver_colonne(ent, "date", "utc", "time", exclure=("cts", "video"))
    i_fix = trouver_colonne(ent, "fix")
    i_dop = trouver_colonne(ent, "precision", "dop")
    if i_lat is None or i_lon is None:
        raise SystemExit("Colonnes latitude/longitude introuvables dans %s (en-têtes : %s)" % (chemin, ent))
    if i_cts is None and i_date is None:
        raise SystemExit("Ni colonne 'cts' (millisecondes) ni colonne date dans %s" % chemin)
    pts, t0 = [], None
    for l in lignes:
        lat, lon = nombre(l[i_lat]), nombre(l[i_lon])
        if lat is None or lon is None or (abs(lat) < 1e-6 and abs(lon) < 1e-6):
            continue
        if i_fix is not None and nombre(l[i_fix]) is not None and nombre(l[i_fix]) < 2:
            continue
        if i_dop is not None and nombre(l[i_dop]) is not None and nombre(l[i_dop]) > 500:
            continue  # GoPro : précision = DOP x 100 ; > 5 = mauvais
        date = parse_date(l[i_date]) if i_date is not None else None
        if i_cts is not None:
            t = nombre(l[i_cts]) / facteur_t
        else:
            if date is None:
                continue
            t0 = t0 or date
            t = (date - t0).total_seconds()
        pts.append({"t": t, "lat": lat, "lon": lon,
                    "alt": nombre(l[i_alt]) if i_alt is not None else None,
                    "date": date.isoformat() if date else None})
    return pts


def lire_trace_gpx(chemin):
    racine = ET.parse(chemin).getroot()
    pts, t0 = [], None
    for el in racine.iter():
        if not el.tag.endswith("trkpt"):
            continue
        lat, lon = float(el.get("lat")), float(el.get("lon"))
        alt, date = None, None
        for c in el:
            if c.tag.endswith("ele"):
                alt = nombre(c.text)
            elif c.tag.endswith("time"):
                date = parse_date(c.text)
        if date is None:
            continue
        t0 = t0 or date
        pts.append({"t": (date - t0).total_seconds(), "lat": lat, "lon": lon, "alt": alt,
                    "date": date.isoformat()})
    return pts


# ----------------------------------------------------------------------------
# Géométrie
# ----------------------------------------------------------------------------
class Projection:
    """Plan tangent local (x = est, y = nord, en mètres) centré sur lat0/lon0."""
    def __init__(self, lat0, lon0):
        self.lat0, self.lon0 = lat0, lon0
        self.kx = math.radians(1) * R_TERRE * math.cos(math.radians(lat0))
        self.ky = math.radians(1) * R_TERRE

    def xy(self, lat, lon):
        return ((lon - self.lon0) * self.kx, (lat - self.lat0) * self.ky)

    def latlon(self, x, y):
        return (self.lat0 + y / self.ky, self.lon0 + x / self.kx)


def courbure(dist):
    # Abaissement apparent dû à la rotondité de la Terre (avec réfraction k = 0,13)
    return dist * dist * (1 - 0.13) / (2 * R_TERRE)


def reechantillonner(pts, pas):
    """Interpolation linéaire à pas constant (secondes)."""
    out, j = [], 0
    t = pts[0]["t"]
    while t <= pts[-1]["t"] + 1e-9:
        while j < len(pts) - 2 and pts[j + 1]["t"] < t:
            j += 1
        a, b = pts[j], pts[j + 1]
        dt = b["t"] - a["t"]
        u = 0 if dt <= 0 else min(1, max(0, (t - a["t"]) / dt))
        p = {"t": t}
        for k in ("x", "y", "alt"):
            if a.get(k) is None or b.get(k) is None:
                p[k] = a.get(k)
            else:
                p[k] = a[k] + u * (b[k] - a[k])
        out.append(p)
        t += pas
    return out


def lisser(valeurs, demi_fenetre):
    n, out = len(valeurs), []
    for i in range(n):
        a, b = max(0, i - demi_fenetre), min(n, i + demi_fenetre + 1)
        seg = [v for v in valeurs[a:b] if v is not None]
        out.append(sum(seg) / len(seg) if seg else None)
    return out


def calculer_caps(ech, pas, cfg):
    """Cap (degrés, 0 = nord, sens horaire) du déplacement, lissé et déroulé."""
    demi = max(1, int(round(cfg.get("lissage_cap_s", 2.0) / pas / 2)))
    vmin = cfg.get("vitesse_min_cap_ms", 1.5)
    caps = []
    for i in range(len(ech)):
        a, b = max(0, i - demi), min(len(ech) - 1, i + demi)
        dx, dy = ech[b]["x"] - ech[a]["x"], ech[b]["y"] - ech[a]["y"]
        dt = (b - a) * pas
        v = math.hypot(dx, dy) / dt if dt > 0 else 0
        caps.append(math.degrees(math.atan2(dx, dy)) if v >= vmin else None)
    # Arrêts : on garde le dernier cap connu (ou le premier connu au début)
    connu = next((c for c in caps if c is not None), 0.0)
    prec = connu
    for i, c in enumerate(caps):
        if c is None:
            caps[i] = prec
        else:
            prec = c
    # Déroulement (évite un tour complet en passant de 359° à 0°)
    for i in range(1, len(caps)):
        d = (caps[i] - caps[i - 1] + 180) % 360 - 180
        caps[i] = caps[i - 1] + d
    return lisser(caps, demi)


# ----------------------------------------------------------------------------
# Relief IGN
# ----------------------------------------------------------------------------
URL_IGN = "https://data.geopf.fr/altimetrie/1.0/calcul/alti/rest/elevation.json"


def altitudes_ign(latlons, ressource="ign_rge_alti_wld", par_requete=100):
    res = []
    for k in range(0, len(latlons), par_requete):
        lot = latlons[k:k + par_requete]
        q = urllib.parse.urlencode({
            "lon": "|".join("%.7f" % p[1] for p in lot),
            "lat": "|".join("%.7f" % p[0] for p in lot),
            "resource": ressource, "zonly": "true"})
        for essai in range(5):
            try:
                with urllib.request.urlopen(URL_IGN + "?" + q, timeout=60) as r:
                    data = json.loads(r.read().decode("utf-8"))
                break
            except Exception as e:
                if essai == 4:
                    raise
                time.sleep(2 + 3 * essai)
        el = data["elevations"]
        for z in el:
            z = z["z"] if isinstance(z, dict) else z
            res.append(None if z is None or z < -1000 else float(z))
        time.sleep(0.22)  # limite IGN : 5 requêtes / seconde
        if (k // par_requete) % 20 == 0:
            print("  relief IGN : %d / %d points" % (min(k + par_requete, len(latlons)), len(latlons)))
    return res


def grille_relief(cfg, proj, xmin, xmax, ymin, ymax, cache):
    rel = cfg.get("relief", {})
    pas = float(rel.get("pas_m", 30))
    while ((xmax - xmin) / pas + 1) * ((ymax - ymin) / pas + 1) > 60000:
        pas *= 1.25     # zone très étendue : maille plus large pour limiter le téléchargement
    nx = int(math.ceil((xmax - xmin) / pas)) + 1
    ny = int(math.ceil((ymax - ymin) / pas)) + 1
    cle = [round(xmin, 1), round(ymin, 1), pas, nx, ny, round(proj.lat0, 7), round(proj.lon0, 7)]
    if os.path.exists(cache):
        with open(cache, encoding="utf-8") as f:
            c = json.load(f)
        if c.get("cle") == cle:
            print("Relief : réutilisation du cache %s" % cache)
            return c["grille"]
    print("Relief : téléchargement IGN de %d x %d = %d points (pas %g m)..." % (nx, ny, nx * ny, pas))
    pts = [proj.latlon(xmin + i * pas, ymin + j * pas) for j in range(ny) for i in range(nx)]
    z = altitudes_ign(pts, rel.get("ressource", "ign_rge_alti_wld"))
    valides = [v for v in z if v is not None]
    defaut = sorted(valides)[len(valides) // 2] if valides else 0.0
    z = [defaut if v is None else v for v in z]
    grille = {"x0": xmin, "y0": ymin, "pas": pas, "nx": nx, "ny": ny, "z": z}
    with open(cache, "w", encoding="utf-8") as f:
        json.dump({"cle": cle, "grille": grille}, f)
    return grille


def z_grille(g, x, y):
    fx = min(max((x - g["x0"]) / g["pas"], 0), g["nx"] - 1.0001)
    fy = min(max((y - g["y0"]) / g["pas"], 0), g["ny"] - 1.0001)
    i, j = int(fx), int(fy)
    u, v = fx - i, fy - j
    z = g["z"]; n = g["nx"]
    return ((1 - u) * (1 - v) * z[j * n + i] + u * (1 - v) * z[j * n + i + 1]
            + (1 - u) * v * z[(j + 1) * n + i] + u * v * z[(j + 1) * n + i + 1])


# ----------------------------------------------------------------------------
# Soleil (algorithme NOAA simplifié, précision ~0,5°)
# ----------------------------------------------------------------------------
def position_soleil(date_utc, lat, lon):
    jd = date_utc.timestamp() / 86400.0 + 2440587.5
    n = jd - 2451545.0
    L = (280.460 + 0.9856474 * n) % 360
    g = math.radians((357.528 + 0.9856003 * n) % 360)
    lam = math.radians(L + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g))
    eps = math.radians(23.439 - 0.0000004 * n)
    ra = math.atan2(math.cos(eps) * math.sin(lam), math.cos(lam))
    dec = math.asin(math.sin(eps) * math.sin(lam))
    gmst = (18.697374558 + 24.06570982441908 * n) % 24
    ha = math.radians(gmst * 15 + lon) - ra
    la = math.radians(lat)
    elev = math.asin(math.sin(la) * math.sin(dec) + math.cos(la) * math.cos(dec) * math.cos(ha))
    az = math.atan2(-math.sin(ha), math.tan(dec) * math.cos(la) - math.sin(la) * math.cos(ha))
    return (math.degrees(az) % 360, math.degrees(elev))


# ----------------------------------------------------------------------------
# Éoliennes et repères
# ----------------------------------------------------------------------------
def lire_eoliennes(chemin):
    ent, lignes = lire_csv(chemin)
    i_nom = trouver_colonne(ent, "nom", "name", "id")
    i_lat = trouver_colonne(ent, "lat")
    i_lon = trouver_colonne(ent, "lon")
    i_h = trouver_colonne(ent, "moyeu", "hub", "mat", "mât")
    i_d = trouver_colonne(ent, "diam", "rotor")
    i_z = trouver_colonne(ent, "altitude", "sol", "ngf")
    i_m = trouver_colonne(ent, "modele", "modèle", "model")
    if None in (i_lat, i_lon, i_h, i_d):
        raise SystemExit("eoliennes.csv : il faut les colonnes lat, lon, hauteur_moyeu_m, diametre_rotor_m "
                         "(en-têtes lus : %s)" % ent)
    eol = []
    for k, l in enumerate(lignes):
        g = lambda i: l[i] if i is not None and i < len(l) else None
        eol.append({"nom": (g(i_nom) or "E%d" % (k + 1)).strip(),
                    "lat": nombre(g(i_lat)), "lon": nombre(g(i_lon)),
                    "hauteur_moyeu": nombre(g(i_h)), "diametre_rotor": nombre(g(i_d)),
                    "altitude_sol": nombre(g(i_z)), "modele": (g(i_m) or "").strip() or None})
    return eol


# ----------------------------------------------------------------------------
# Programme principal
# ----------------------------------------------------------------------------
def main():
    a = args_script()
    cfg = charger_config(a[0] if a else os.path.join(os.path.dirname(__file__), "..", "config.json"))
    travail = chemin_abs(cfg, cfg.get("dossier_travail", "travail"))
    os.makedirs(travail, exist_ok=True)

    tel = chemin_abs(cfg, cfg["telemetrie"])
    print("Lecture de la trace GPS : %s" % tel)
    pts = lire_trace_gpx(tel) if tel.lower().endswith(".gpx") else lire_trace_csv(tel)
    pts.sort(key=lambda p: p["t"])
    if len(pts) < 10:
        raise SystemExit("Trace GPS trop courte ou sans position valide (%d points)." % len(pts))
    print("  %d points GPS valides, de %.1f s à %.1f s" % (len(pts), pts[0]["t"], pts[-1]["t"]))

    eol = lire_eoliennes(chemin_abs(cfg, cfg["eoliennes"]))
    print("%d éoliennes lues" % len(eol))
    reperes = cfg.get("reperes", []) or []

    lat0 = sum(e["lat"] for e in eol) / len(eol)
    lon0 = sum(e["lon"] for e in eol) / len(eol)
    proj = Projection(lat0, lon0)
    for p in pts:
        p["x"], p["y"] = proj.xy(p["lat"], p["lon"])

    # Rejet des sauts GPS aberrants (> 70 m/s)
    propres = [pts[0]]
    for p in pts[1:]:
        q = propres[-1]
        dt = p["t"] - q["t"]
        if dt <= 0:
            continue
        if math.hypot(p["x"] - q["x"], p["y"] - q["y"]) / dt > 70:
            continue
        propres.append(p)
    pts = propres

    pas = 0.1
    ech = reechantillonner(pts, pas)
    demi = max(1, int(round(cfg.get("lissage_position_s", 1.0) / pas / 2)))
    xs, ys = lisser([p["x"] for p in ech], demi), lisser([p["y"] for p in ech], demi)
    for p, x, y in zip(ech, xs, ys):
        p["x"], p["y"] = x, y
    caps = calculer_caps(ech, pas, cfg)

    # Repères (clocher, château d'eau...) pour caler l'orientation
    gardes = []
    for r in reperes:
        r["x"], r["y"] = proj.xy(r["lat"], r["lon"])
        if math.hypot(r["x"], r["y"]) > 20000:
            print("  Repère « %s » ignoré : à plus de 20 km des éoliennes (coordonnées à vérifier)." % r.get("nom"))
        else:
            gardes.append(r)
    reperes = gardes
    d_traj = min(math.hypot(p["x"], p["y"]) for p in ech)
    if d_traj > 30000:
        raise SystemExit("Le trajet GPS passe à %.0f km des éoliennes : vérifier les coordonnées "
                         "(lat/lon inversées ? mauvais fichier ?)." % (d_traj / 1000))
    for e in eol:
        e["x"], e["y"] = proj.xy(e["lat"], e["lon"])

    # Relief
    rel = cfg.get("relief", {})
    grille = None
    if rel.get("utiliser_ign", True):
        tous_x = [p["x"] for p in ech] + [e["x"] for e in eol] + [r["x"] for r in reperes]
        tous_y = [p["y"] for p in ech] + [e["y"] for e in eol] + [r["y"] for r in reperes]
        m = float(rel.get("marge_m", 1000))
        try:
            grille = grille_relief(cfg, proj, min(tous_x) - m, max(tous_x) + m,
                                   min(tous_y) - m, max(tous_y) + m,
                                   os.path.join(travail, "cache_relief.json"))
        except Exception as ex:
            print("\n!!! Relief IGN indisponible (%s)." % ex)
            print("!!! On continue avec l'altitude GPS : moins précis, pas de masquage par les collines.\n")
            grille = None

    h_cam = float(cfg.get("hauteur_camera_m", 1.8))
    if grille:
        for p in ech:
            p["z"] = z_grille(grille, p["x"], p["y"]) + h_cam
        for e in eol:
            e["z"] = z_grille(grille, e["x"], e["y"]) if e["altitude_sol"] is None else e["altitude_sol"]
        for r in reperes:
            r["z"] = z_grille(grille, r["x"], r["y"]) if r.get("altitude_sol") is None else r["altitude_sol"]
    else:
        geo = float(cfg.get("correction_altitude_gps_m", 0.0))
        alts = lisser([p["alt"] for p in ech], int(10 / pas))
        if any(a is None for a in alts):
            raise SystemExit("Pas d'altitude GPS et pas de relief IGN : impossible de placer la caméra en hauteur.")
        for p, a in zip(ech, alts):
            p["z"] = a - geo
        sol_med = sorted(p["z"] - h_cam for p in ech)[len(ech) // 2]
        for e in eol:
            if e["altitude_sol"] is None:
                print("  %s : altitude du sol inconnue, on prend %.0f m (médiane du trajet)" % (e["nom"], sol_med))
            e["z"] = e["altitude_sol"] if e["altitude_sol"] is not None else sol_med
        for r in reperes:
            r["z"] = r.get("altitude_sol") or sol_med

    # Correction de rotondité de la Terre (l'objet lointain « s'enfonce »)
    xm = sum(p["x"] for p in ech) / len(ech); ym = sum(p["y"] for p in ech) / len(ech)
    for e in eol:
        e["z_affiche"] = e["z"] - courbure(math.hypot(e["x"] - xm, e["y"] - ym))

    # Soleil
    ecl = cfg.get("eclairage", {})
    date = None
    if ecl.get("date_heure_utc"):
        date = parse_date(ecl["date_heure_utc"])
    else:
        dates = [p["date"] for p in pts if p.get("date")]
        if dates:
            date = parse_date(dates[len(dates) // 2])
    if date is None:
        date = datetime.datetime.now(datetime.timezone.utc).replace(hour=12, minute=0)
        print("  Date de tournage inconnue : soleil calculé pour aujourd'hui 12 h UTC "
              "(renseigner eclairage.date_heure_utc dans config.json)")
    az, el = position_soleil(date, lat0, lon0)
    print("Soleil le %s : azimut %.0f°, hauteur %.0f°" % (date.strftime("%d/%m/%Y %H:%M UTC"), az, el))

    # Distances éoliennes / trajet (contrôle)
    print("\nÉolienne     dist. mini au trajet   altitude sol   bout de pale")
    for e in eol:
        d = min(math.hypot(e["x"] - p["x"], e["y"] - p["y"]) for p in ech[::10])
        print("  %-10s %8.0f m            %7.1f m      %6.1f m" % (
            e["nom"], d, e["z"], e["hauteur_moyeu"] + e["diametre_rotor"] / 2))

    scene = {
        "origine": {"lat": lat0, "lon": lon0},
        "pas_trajet_s": pas,
        "trajet": [[round(p["t"], 3), round(p["x"], 2), round(p["y"], 2), round(p["z"], 2), round(c, 2)]
                   for p, c in zip(ech, caps)],
        "eoliennes": eol, "reperes": reperes, "relief": grille,
        "centre_courbure": [xm, ym],
        "soleil": {"azimut": az, "hauteur": el, "date": date.isoformat()},
    }
    sortie = os.path.join(travail, "scene.json")
    with open(sortie, "w", encoding="utf-8") as f:
        json.dump(scene, f)
    print("\nOK : %s écrit (%d positions caméra, %.0f s de trajet)." % (sortie, len(ech), ech[-1]["t"] - ech[0]["t"]))


if __name__ == "__main__":
    main()
