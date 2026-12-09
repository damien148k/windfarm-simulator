# -*- coding: utf-8 -*-
"""
Simulateur d'éoliennes en vidéo 360 : interface dans le navigateur.

Lancement : Simulateur_eoliennes.ps1 (ouvre http://localhost:8360 dans le navigateur).
Le serveur tourne sur ce PC uniquement (adresse 127.0.0.1) et pilote Blender et ffmpeg.
Chaque projet est un dossier dans « projets » : on y dépose la vidéo 360 exportée,
le fichier de télémétrie et le modèle 3D ; tout le reste se règle ici.
"""
import json, os, re, shutil, subprocess, sys, threading, time, webbrowser, urllib.parse, csv, io
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

for _flux in (sys.stdout, sys.stderr):
    try:
        _flux.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

OUTILS = os.path.dirname(os.path.abspath(__file__))
RACINE = os.path.dirname(OUTILS)
PROJETS = os.path.join(RACINE, "projets")
sys.path.insert(0, OUTILS)

DEFAUT = {
    "video": "", "telemetrie": "", "eoliennes": "eoliennes.csv",
    "film_final": "film_eoliennes_360.mp4", "dossier_travail": "travail",
    "fps": 29.97, "debut_s": None, "fin_s": None,
    "hauteur_camera_m": 1.8, "decalage_cap_deg": 0, "decalage_gps_s": 0,
    "tangage_deg": 0, "roulis_deg": 0, "lissage_position_s": 1.0, "lissage_cap_s": 2.0,
    "vent_provenance_deg": 225, "rotation_tr_min": 12,
    "modele_3d": {"fichier": "", "objets_rotor": [], "echelle": "auto",
                  "rotation_modele_deg": "auto", "sens_rotation": -1},
    "relief": {"utiliser_ign": True, "masquer_par_relief": True, "pas_m": 30, "marge_m": 1000,
               "abaissement_m": 2},
    "eclairage": {"ensoleille": False, "date_heure_utc": "", "force_ciel_couvert": 0.8},
    "visibilite_km": 20,
    "rendu": {"largeur": 5376, "hauteur": 2688, "pourcentage": 100, "pourcentage_apercu": 50,
              "echantillons": 32, "flou_de_mouvement": True, "exposition": 0.0},
    "masque_ciel": {"actif": True, "tolerance_couleur": 0.10, "tolerance_texture": 0.035},
    "reperes": [],
}
COLONNES_EOL = ["nom", "lat", "lon", "hauteur_moyeu_m", "diametre_rotor_m"]


# ----------------------------------------------------------------------------
# Outils
# ----------------------------------------------------------------------------
def ffmpeg_exe():
    return os.environ.get("FFMPEG") or shutil.which("ffmpeg") or "ffmpeg"


def blender_cmd(script, *args):
    """Commande pour lancer un script avec Blender (ou Python seul pour les essais)."""
    mode = os.environ.get("SIMU_PYTHON")
    if mode:
        return [mode, os.path.join(OUTILS, script), "--"] + list(args)
    try:
        import bpy
        exe = bpy.app.binary_path
    except Exception:
        exe = os.environ.get("BLENDER", "blender")
    return [exe, "-b", "--factory-startup", "--python-exit-code", "1",
            "--python", os.path.join(OUTILS, script), "--"] + list(args)


def fusion(base, modif):
    for k, v in modif.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            fusion(base[k], v)
        else:
            base[k] = v
    return base


def nom_sur(nom):
    nom = re.sub(r"[^\w\- ]+", "", nom, flags=re.UNICODE).strip()
    return nom[:60]


def dossier_projet(nom):
    d = os.path.realpath(os.path.join(PROJETS, nom_sur(nom)))
    if not d.startswith(os.path.realpath(PROJETS) + os.sep) or not os.path.isdir(d):
        raise KeyError(nom)
    return d


def lire_config(d):
    cfg = json.loads(json.dumps(DEFAUT))
    p = os.path.join(d, "config.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            fusion(cfg, json.load(f))
    return cfg


def ecrire_config(d, cfg):
    with open(os.path.join(d, "config.json"), "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)


def lire_eoliennes(d):
    p = os.path.join(d, "eoliennes.csv")
    if not os.path.exists(p):
        return []
    import preparer
    try:
        return [{"nom": e["nom"], "lat": e["lat"], "lon": e["lon"], "hauteur_moyeu_m": e["hauteur_moyeu"],
                 "diametre_rotor_m": e["diametre_rotor"]} for e in preparer.lire_eoliennes(p)]
    except BaseException:
        return []


def ecrire_eoliennes(d, eol):
    with open(os.path.join(d, "eoliennes.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(COLONNES_EOL)
        for e in eol:
            w.writerow([str(e.get(c, "")).strip() for c in COLONNES_EOL])


def fichiers(d):
    res = {"videos": [], "telemetries": [], "modeles": [], "bruts_360": []}
    for racine, dirs, noms in os.walk(d):
        dirs[:] = [x for x in dirs if x not in ("travail",)]
        for n in noms:
            rel = os.path.relpath(os.path.join(racine, n), d).replace("\\", "/")
            l = n.lower()
            if l.startswith("film_eoliennes"):
                continue
            if l.endswith((".mp4", ".mov")):
                res["videos"].append(rel)
            elif l.endswith(".360"):
                res["bruts_360"].append(rel)
            elif l.endswith((".csv", ".gpx")) and l != "eoliennes.csv":
                res["telemetries"].append(rel)
            elif l.endswith((".obj", ".glb", ".gltf", ".fbx", ".blend", ".stl")):
                res["modeles"].append(rel)
    for k in res:
        res[k].sort()
    return res


def infos_video(chemin):
    """Taille, cadence et durée lues par ffmpeg."""
    try:
        r = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", chemin], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=60)
        t = r.stderr.decode("utf-8", "replace")
    except Exception as ex:
        return {"erreur": str(ex)}
    info = {}
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", t)
    if m:
        info["duree"] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    m = re.search(r"Video:.*?(\d{3,5})x(\d{3,5}).*?([\d.]+) fps", t)
    if m:
        info["largeur"], info["hauteur"], info["fps"] = int(m.group(1)), int(m.group(2)), float(m.group(3))
    info["spherique"] = "spherical" in t.lower() or "equirect" in t.lower()
    return info


# ----------------------------------------------------------------------------
# Tâches longues (une à la fois)
# ----------------------------------------------------------------------------
class Tache:
    def __init__(self):
        self.verrou = threading.Lock()
        self.projet = None
        self.etape = None
        self.lignes = []
        self.en_cours = False
        self.progression = 0.0
        self.message = ""
        self.erreur = None
        self.proc = None
        self.arret = False
        self.fin = None

    def journal(self, txt):
        for l in str(txt).splitlines():
            l = l.rstrip()
            if (not l or "DeprecationWarning" in l or "use_nodes" in l or l.startswith("Fra:")
                    or "Broken pipe" in l or l.startswith(("[vost#", "[out#"))):
                continue
            self.lignes.append(l)
        self.lignes = self.lignes[-400:]

    def executer(self, cmd, debut=0.0, part=1.0):
        self.journal("> " + " ".join(os.path.basename(c) if i == 0 else c for i, c in enumerate(cmd[:1])))
        env = dict(os.environ, PYTHONIOENCODING="utf-8", FFMPEG=ffmpeg_exe())
        kw = {}
        if os.name == "nt":
            kw["creationflags"] = 0x08000000      # pas de fenêtre noire
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, **kw)
        for brut in iter(self.proc.stdout.readline, b""):
            l = brut.decode("utf-8", "replace")
            self.journal(l)
            m = re.search(r"\((\d+) sur (\d+) à faire\).*?fin estimée dans (\d+) h (\d+) min", l)
            if m:
                self.progression = debut + part * int(m.group(1)) / max(1, int(m.group(2)))
                self.message = "Calcul des éoliennes : %s / %s images, encore environ %s h %s min" % (
                    m.group(1), m.group(2), m.group(3), m.group(4))
            m = re.search(r"masques : (\d+) / (\d+), fin estimée dans (\d+) min", l)
            if m:
                self.progression = debut + part * int(m.group(1)) / max(1, int(m.group(2)))
                self.message = "Assemblage du film : %s / %s images, encore environ %s min" % (
                    m.group(1), m.group(2), m.group(3))
        code = self.proc.wait()
        self.proc = None
        if self.arret:
            raise RuntimeError("Arrêté à la demande.")
        if code != 0:
            raise RuntimeError("L'étape a échoué (code %d). Voir le journal." % code)

    def lancer(self, projet, etape, fonction):
        with self.verrou:
            if self.en_cours:
                return False
            self.projet, self.etape, self.lignes = projet, etape, []
            self.en_cours, self.progression, self.erreur, self.arret, self.fin = True, 0.0, None, False, None
            self.message = "En cours…"
        def corps():
            try:
                fonction(self)
                self.progression, self.message = 1.0, "Terminé."
            except Exception as ex:
                self.erreur = str(ex)
                self.journal("ERREUR : %s" % ex)
                self.message = "Erreur : %s" % ex
            finally:
                self.en_cours = False
                self.fin = time.time()
        threading.Thread(target=corps, daemon=True).start()
        return True

    def arreter(self):
        self.arret = True
        if self.proc:
            try:
                self.proc.kill()
            except Exception:
                pass


TACHE = Tache()


def etape_preparer(d):
    def f(t):
        cfg = lire_config(d)
        if not cfg.get("video") or not cfg.get("telemetrie"):
            raise RuntimeError("Choisir la vidéo et le fichier de télémétrie.")
        eol = lire_eoliennes(d)
        if not eol:
            raise RuntimeError("Saisir au moins une éolienne.")
        manque = [e["nom"] for e in eol if not (e["lat"] and e["lon"] and e["hauteur_moyeu_m"] and e["diametre_rotor_m"])]
        if manque:
            raise RuntimeError("Compléter la hauteur de moyeu et le diamètre du rotor de : %s." % ", ".join(manque))
        video = os.path.join(d, cfg["video"])
        t.message = "Lecture de la vidéo…"
        info = infos_video(video)
        if "largeur" in info:
            cfg["rendu"]["largeur"], cfg["rendu"]["hauteur"] = info["largeur"], info["hauteur"]
            cfg["fps"] = round(info["fps"], 3)
            t.journal("Vidéo : %d x %d, %.3f images/s, %.0f s%s" % (
                info["largeur"], info["hauteur"], info["fps"], info.get("duree", 0),
                "" if info.get("spherique") else " (ATTENTION : pas reconnue comme vidéo 360)"))
        ecrire_config(d, cfg)
        t.message = "Lecture du GPS et téléchargement du relief IGN…"
        t.executer(blender_cmd("preparer.py", os.path.join(d, "config.json")), 0.0, 0.5)
        cfg = lire_config(d)
        with open(os.path.join(d, cfg["dossier_travail"], "scene.json"), encoding="utf-8") as fh:
            scene = json.load(fh)
        tr = scene["trajet"]
        if cfg.get("debut_s") is None:
            cfg["debut_s"] = round(tr[0][0] + cfg.get("decalage_gps_s", 0) + 0.5, 1)
        if cfg.get("fin_s") is None:
            fin = tr[-1][0] + cfg.get("decalage_gps_s", 0)
            if "duree" in info:
                fin = min(fin, info["duree"] - 0.5)
            cfg["fin_s"] = round(fin, 1)
        t.message = "Calage automatique de l'orientation…"
        t.progression = 0.6
        import calage
        v = calage.calculer_decalage(cfg, scene, video, ffmpeg_exe(), t.journal)
        if v is not None:
            cfg["decalage_cap_deg"] = v
        else:
            t.journal("Orientation non calée automatiquement : la régler avec le curseur de l'aperçu.")
        ecrire_config(d, cfg)
    return f


def etape_apercu(d, instant):
    def f(t):
        t.message = "Calcul de l'aperçu (environ 15 s)…"
        t.executer(blender_cmd("scene_blender.py", os.path.join(d, "config.json"), "apercu", "%.2f" % instant))
    return f


def etape_film(d):
    def f(t):
        t.message = "Calcul des éoliennes…"
        t.executer(blender_cmd("scene_blender.py", os.path.join(d, "config.json"), "rendu"), 0.0, 0.6)
        t.message = "Assemblage du film…"
        t.executer(blender_cmd("assembler.py", os.path.join(d, "config.json")), 0.6, 0.4)
    return f


# ----------------------------------------------------------------------------
# Serveur web
# ----------------------------------------------------------------------------
def etat_projet(d):
    cfg = lire_config(d)
    trav = os.path.join(d, cfg.get("dossier_travail", "travail"))
    apercus = sorted([n for n in os.listdir(trav) if re.match(r"apercu_\d.*\.jpg$", n)],
                     key=lambda n: os.path.getmtime(os.path.join(trav, n))) if os.path.isdir(trav) else []
    films = sorted([n for n in os.listdir(d) if n.startswith("film_eoliennes") and n.endswith(".mp4")],
                   key=lambda n: os.path.getmtime(os.path.join(d, n)))
    info = infos_video(os.path.join(d, cfg["video"])) if cfg.get("video") and os.path.exists(
        os.path.join(d, cfg["video"])) else {}
    return {
        "config": cfg, "eoliennes": lire_eoliennes(d), "fichiers": fichiers(d), "video_info": info,
        "prepare": os.path.exists(os.path.join(trav, "scene.json")),
        "apercu": apercus[-1] if apercus else None,
        "controle": os.path.exists(os.path.join(trav, "apercu_masque_controle.jpg")),
        "films": films,
    }


def carte(d):
    cfg = lire_config(d)
    pts = []
    if cfg.get("telemetrie") and os.path.exists(os.path.join(d, cfg["telemetrie"])):
        import preparer
        p = os.path.join(d, cfg["telemetrie"])
        try:
            brut = preparer.lire_trace_gpx(p) if p.lower().endswith(".gpx") else preparer.lire_trace_csv(p)
            pas = max(1, len(brut) // 1500)
            pts = [[q["lat"], q["lon"], round(q["t"], 1)] for q in brut[::pas]]
        except BaseException:
            pts = []
    return {"trajet": pts, "eoliennes": lire_eoliennes(d)}


PAGE = os.path.join(OUTILS, "interface.html")


class Gestion(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def envoyer(self, code, corps, type_="application/json; charset=utf-8"):
        if not isinstance(corps, (bytes, bytearray)):
            corps = json.dumps(corps, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", type_)
        self.send_header("Content-Length", str(len(corps)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(corps)

    def corps_json(self):
        n = int(self.headers.get("Content-Length", 0) or 0)
        return json.loads(self.rfile.read(n).decode("utf-8") or "{}") if n else {}

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        parts = [urllib.parse.unquote(x) for x in u.path.strip("/").split("/") if x]
        try:
            if not parts:
                with open(PAGE, "rb") as f:
                    return self.envoyer(200, f.read(), "text/html; charset=utf-8")
            if parts == ["api", "projets"]:
                os.makedirs(PROJETS, exist_ok=True)
                return self.envoyer(200, sorted(n for n in os.listdir(PROJETS)
                                                if os.path.isdir(os.path.join(PROJETS, n))))
            if parts == ["api", "tache"]:
                t = TACHE
                return self.envoyer(200, {"en_cours": t.en_cours, "projet": t.projet, "etape": t.etape,
                                          "progression": t.progression, "message": t.message,
                                          "erreur": t.erreur, "lignes": t.lignes[-60:], "fin": t.fin})
            if len(parts) >= 3 and parts[:2] == ["api", "p"]:
                d = dossier_projet(parts[2])
                if len(parts) == 3:
                    return self.envoyer(200, etat_projet(d))
                if parts[3] == "carte":
                    return self.envoyer(200, carte(d))
                if parts[3] == "image" and len(parts) == 5:
                    cfg = lire_config(d)
                    nom = os.path.basename(parts[4])
                    p = os.path.join(d, cfg.get("dossier_travail", "travail"), nom)
                    if not re.match(r"^apercu_[\w.]+\.jpg$", nom) or not os.path.exists(p):
                        return self.envoyer(404, {"erreur": "introuvable"})
                    with open(p, "rb") as f:
                        return self.envoyer(200, f.read(), "image/jpeg")
            return self.envoyer(404, {"erreur": "inconnu"})
        except KeyError:
            return self.envoyer(404, {"erreur": "projet introuvable"})
        except Exception as ex:
            return self.envoyer(500, {"erreur": str(ex)})

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        parts = [urllib.parse.unquote(x) for x in u.path.strip("/").split("/") if x]
        try:
            data = self.corps_json()
            if parts == ["api", "projets"]:
                nom = nom_sur(data.get("nom", ""))
                if not nom:
                    return self.envoyer(400, {"erreur": "Nom de projet vide."})
                d = os.path.join(PROJETS, nom)
                os.makedirs(d, exist_ok=True)
                if not os.path.exists(os.path.join(d, "config.json")):
                    ecrire_config(d, json.loads(json.dumps(DEFAUT)))
                ouvrir(d)
                return self.envoyer(200, {"nom": nom})
            if parts == ["api", "arreter"]:
                TACHE.arreter()
                return self.envoyer(200, {"ok": True})
            if len(parts) == 4 and parts[:2] == ["api", "p"]:
                d = dossier_projet(parts[2])
                action = parts[3]
                if action == "enregistrer":
                    if TACHE.en_cours and TACHE.projet == parts[2]:
                        return self.envoyer(409, {"erreur": "Un calcul est en cours sur ce projet."})
                    cfg = lire_config(d)
                    fusion(cfg, data.get("config", {}))
                    ecrire_config(d, cfg)
                    if "eoliennes" in data:
                        ecrire_eoliennes(d, data["eoliennes"])
                    return self.envoyer(200, {"ok": True})
                if action == "ouvrir":
                    ouvrir(d if not data.get("film") else os.path.join(d, os.path.basename(data["film"])))
                    return self.envoyer(200, {"ok": True})
                if action == "lancer":
                    e = data.get("etape")
                    if e == "preparer":
                        f = etape_preparer(d)
                    elif e == "apercu":
                        f = etape_apercu(d, float(data.get("instant", 0)))
                    elif e == "film":
                        f = etape_film(d)
                    else:
                        return self.envoyer(400, {"erreur": "étape inconnue"})
                    if not TACHE.lancer(parts[2], e, f):
                        return self.envoyer(409, {"erreur": "Un calcul est déjà en cours."})
                    return self.envoyer(200, {"ok": True})
            return self.envoyer(404, {"erreur": "inconnu"})
        except KeyError:
            return self.envoyer(404, {"erreur": "projet introuvable"})
        except Exception as ex:
            return self.envoyer(500, {"erreur": str(ex)})


def ouvrir(chemin):
    try:
        if os.name == "nt":
            os.startfile(chemin)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", chemin])
        else:
            subprocess.Popen(["xdg-open", chemin], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


def main():
    os.makedirs(PROJETS, exist_ok=True)
    port = int(os.environ.get("SIMU_PORT", 8360))
    for essai in range(20):
        try:
            serveur = ThreadingHTTPServer(("127.0.0.1", port + essai), Gestion)
            break
        except OSError:
            continue
    else:
        raise SystemExit("Aucun port libre.")
    adresse = "http://localhost:%d/" % serveur.server_address[1]
    print("\nSimulateur prêt : %s\n(fermer cette fenêtre pour quitter)\n" % adresse, flush=True)
    if not os.environ.get("SIMU_SANS_NAVIGATEUR"):
        threading.Timer(1.0, lambda: webbrowser.open(adresse)).start()
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        pass


main()
