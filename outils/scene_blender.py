# -*- coding: utf-8 -*-
"""
Étape 2 et 3 : construit la scène Blender (caméra 360 qui suit la trace GPS,
éoliennes animées, relief IGN qui masque ce qui est derrière les collines,
soleil à la bonne position) puis calcule les images.

  blender -b --factory-startup --python outils/scene_blender.py -- config.json apercu 42.5
      -> une seule image à 42,5 s de la vidéo, avec les repères, superposée à la vidéo
  blender -b --factory-startup --python outils/scene_blender.py -- config.json rendu
      -> toutes les images (PNG transparents) dans travail/rendu/
  blender -b --factory-startup --python outils/scene_blender.py -- config.json scene
      -> enregistre seulement travail/scene.blend pour l'ouvrir et vérifier
"""
import bpy, bmesh, json, math, os, sys, random, subprocess
import numpy as np
from mathutils import Vector, Euler

for _flux in (sys.stdout, sys.stderr):
    try:
        _flux.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


BLANC_EOLIENNE = (0.80, 0.81, 0.80, 1.0)   # gris clair type RAL 7035


def args_script():
    a = sys.argv
    return a[a.index("--") + 1:] if "--" in a else []


def chemin_abs(cfg, p):
    return p if (not p or os.path.isabs(p)) else os.path.normpath(os.path.join(cfg["_dossier"], p))


# ----------------------------------------------------------------------------
# Scène vide et réglages de rendu
# ----------------------------------------------------------------------------
def vider_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def activer_gpu():
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
    except KeyError:
        return "CPU"
    for type_ in ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
        try:
            prefs.compute_device_type = type_
            prefs.get_devices()
            gpus = [d for d in prefs.devices if d.type == type_]
            if gpus:
                for d in prefs.devices:
                    d.use = (d.type == type_)
                bpy.context.scene.cycles.device = "GPU"
                return type_
        except Exception:
            pass
    return "CPU"


def regler_rendu(cfg, sc):
    r = cfg.get("rendu", {})
    sc.render.engine = "CYCLES"
    dev = activer_gpu()
    print("Calcul sur : %s" % dev)
    cy = sc.cycles
    cy.samples = int(r.get("echantillons", 32))
    cy.use_denoising = True
    cy.max_bounces = 4
    cy.diffuse_bounces = 2
    cy.glossy_bounces = 2
    cy.transparent_max_bounces = 4
    try:
        cy.use_adaptive_sampling = True
    except AttributeError:
        pass
    sc.render.resolution_x = int(r.get("largeur", 5376))
    sc.render.resolution_y = int(r.get("hauteur", 2688))
    sc.render.resolution_percentage = int(r.get("pourcentage", 100))
    sc.render.film_transparent = True
    sc.render.use_persistent_data = True
    sc.render.use_motion_blur = bool(r.get("flou_de_mouvement", True))
    sc.render.motion_blur_shutter = float(r.get("obturateur", 0.5))
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGBA"
    sc.render.image_settings.compression = 15
    sc.view_settings.view_transform = "Standard"
    sc.view_settings.exposure = float(r.get("exposition", 0.0))
    fps = float(cfg.get("fps", 29.97))
    if abs(fps - 29.97) < 0.01:
        sc.render.fps, sc.render.fps_base = 30000, 1001
    elif abs(fps - 23.976) < 0.01:
        sc.render.fps, sc.render.fps_base = 24000, 1001
    elif abs(fps - 59.94) < 0.01:
        sc.render.fps, sc.render.fps_base = 60000, 1001
    else:
        sc.render.fps, sc.render.fps_base = int(round(fps)), 1.0


# ----------------------------------------------------------------------------
# Matériaux
# ----------------------------------------------------------------------------
def ajouter_brume(mat, cfg):
    """Perspective atmosphérique : plus l'objet est loin, plus il se fond dans l'air."""
    vis = float(cfg.get("visibilite_km", 20)) * 1000.0
    force = float(cfg.get("intensite_brume", 0.75))
    coul = cfg.get("couleur_brume", [0.78, 0.82, 0.88])
    nt = mat.node_tree
    sortie = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
    if sortie is None or not sortie.inputs["Surface"].links:
        return
    src = sortie.inputs["Surface"].links[0].from_socket
    if src.node.type == "HOLDOUT":
        return
    camd = nt.nodes.new("ShaderNodeCameraData")
    m1 = nt.nodes.new("ShaderNodeMath"); m1.operation = "DIVIDE"; m1.inputs[1].default_value = -vis
    m2 = nt.nodes.new("ShaderNodeMath"); m2.operation = "EXPONENT"
    m3 = nt.nodes.new("ShaderNodeMath"); m3.operation = "SUBTRACT"; m3.inputs[0].default_value = 1.0
    m4 = nt.nodes.new("ShaderNodeMath"); m4.operation = "MULTIPLY"; m4.inputs[1].default_value = force
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (coul[0], coul[1], coul[2], 1)
    em.inputs["Strength"].default_value = float(cfg.get("luminosite_brume", 1.0))
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(camd.outputs["View Distance"], m1.inputs[0])
    nt.links.new(m1.outputs[0], m2.inputs[0])
    nt.links.new(m2.outputs[0], m3.inputs[1])
    nt.links.new(m3.outputs[0], m4.inputs[0])
    nt.links.new(m4.outputs[0], mix.inputs[0])
    nt.links.new(src, mix.inputs[1])
    nt.links.new(em.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], sortie.inputs["Surface"])


def materiau_peinture(cfg):
    m = bpy.data.materials.new("Peinture_eolienne")
    m.use_nodes = True
    p = m.node_tree.nodes.get("Principled BSDF")
    p.inputs["Base Color"].default_value = tuple(cfg.get("couleur_eolienne", BLANC_EOLIENNE))
    p.inputs["Roughness"].default_value = 0.42
    ajouter_brume(m, cfg)
    return m


def materiau_masque():
    m = bpy.data.materials.new("Masque_relief")
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    h = nt.nodes.new("ShaderNodeHoldout")
    nt.links.new(h.outputs[0], out.inputs["Surface"])
    return m


def materiau_repere():
    m = bpy.data.materials.new("Repere")
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    e = nt.nodes.new("ShaderNodeEmission")
    e.inputs["Color"].default_value = (1, 0.05, 0.02, 1)
    e.inputs["Strength"].default_value = 3
    nt.links.new(e.outputs[0], out.inputs["Surface"])
    return m


# ----------------------------------------------------------------------------
# Éolienne générée à partir des dimensions (si pas de modèle 3D)
# ----------------------------------------------------------------------------
def mesh_depuis_bmesh(nom, bm, mat):
    me = bpy.data.meshes.new(nom)
    bm.to_mesh(me); bm.free()
    for poly in me.polygons:
        poly.use_smooth = True
    me.materials.append(mat)
    return me


def mesh_mat(H, mat):
    bm = bmesh.new()
    rb = max(2.0, H * 0.022); rh = max(1.4, H * 0.013)
    bmesh.ops.create_cone(bm, cap_ends=True, segments=32, radius1=rb, radius2=rh, depth=H,
                          matrix=__import__("mathutils").Matrix.Translation((0, 0, H / 2)))
    return mesh_depuis_bmesh("Mat", bm, mat)


def mesh_nacelle(D, mat):
    L = max(8.0, D * 0.11); l = L * 0.33; h = L * 0.36
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co.x *= l; v.co.y *= L; v.co.z *= h
        v.co.y -= L * 0.25; v.co.z += h * 0.15
    bmesh.ops.bevel(bm, geom=bm.edges[:], offset=h * 0.12, segments=3, affect="EDGES")
    return mesh_depuis_bmesh("Nacelle", bm, mat), L


def mesh_moyeu(D, mat):
    r = max(1.5, D * 0.022)
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=12, radius=r)
    for v in bm.verts:
        if v.co.y > 0:
            v.co.y *= 1.8   # « nez » profilé vers l'avant (+Y)
    return mesh_depuis_bmesh("Moyeu", bm, mat), r


def mesh_pale(D, mat):
    """Pale le long de +Z, profil aplati, corde maximale à 20 % de la longueur, vrillée."""
    Rr = D / 2.0
    r0 = max(1.5, D * 0.022)
    bm = bmesh.new()
    n_sec, n_prof = 16, 12
    anneaux = []
    for i in range(n_sec + 1):
        s = i / n_sec
        z = r0 + s * (Rr - r0)
        if s < 0.2:
            corde = Rr * (0.035 + (0.08 - 0.035) * (s / 0.2))
        else:
            corde = Rr * (0.08 - 0.065 * ((s - 0.2) / 0.8) ** 0.8)
        ep = corde * (0.9 - 0.7 * min(1, s / 0.25)) if s < 0.25 else corde * 0.2
        vrille = math.radians(14 * (1 - s))
        anneau = []
        for k in range(n_prof):
            a = 2 * math.pi * k / n_prof
            x = 0.5 * corde * math.cos(a) - corde * 0.15
            y = 0.5 * ep * math.sin(a)
            xr = x * math.cos(vrille) - y * math.sin(vrille)
            yr = x * math.sin(vrille) + y * math.cos(vrille)
            anneau.append(bm.verts.new((xr, yr, z)))
        anneaux.append(anneau)
    for i in range(n_sec):
        for k in range(n_prof):
            k2 = (k + 1) % n_prof
            bm.faces.new((anneaux[i][k], anneaux[i][k2], anneaux[i + 1][k2], anneaux[i + 1][k]))
    bm.faces.new(list(reversed(anneaux[0])))
    bm.faces.new(anneaux[-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    return mesh_depuis_bmesh("Pale", bm, mat)


def lier(obj, col):
    col.objects.link(obj)
    return obj


def vide(nom, col, parent=None, loc=(0, 0, 0)):
    o = bpy.data.objects.new(nom, None)
    o.empty_display_size = 5
    o.location = loc
    if parent:
        o.parent = parent
    return lier(o, col)


def driver_rotation(obj, axe, fps, tr_min, phase, sens=-1):
    """Rotation continue avec une expression simple (évaluée sans Python, donc fiable en rendu)."""
    idx = "XYZ".index(axe.upper())
    fc = obj.driver_add("rotation_euler", idx)
    drv = fc.driver
    drv.type = "SCRIPTED"
    w = sens * tr_min / 60.0 * 2 * math.pi / fps
    drv.expression = "frame*%.9f+%.6f" % (w, phase)


def creer_eolienne_generee(e, col, mat, fps, cfg):
    H, D = e["hauteur_moyeu"], e["diametre_rotor"]
    racine = vide("Eolienne_%s" % e["nom"], col, loc=(e["x"], e["y"], e["z_affiche"]))
    lier(bpy.data.objects.new("%s_mat" % e["nom"], mesh_mat(H, mat)), col).parent = racine
    me_nac, L = mesh_nacelle(D, mat)
    nac = lier(bpy.data.objects.new("%s_nacelle" % e["nom"], me_nac), col)
    nac.parent = racine; nac.location = (0, 0, H)
    pivot = vide("%s_inclinaison" % e["nom"], col, parent=nac, loc=(0, L * 0.30, 0))
    pivot.rotation_euler = (math.radians(cfg.get("inclinaison_rotor_deg", 5)), 0, 0)
    rotor = vide("%s_rotor" % e["nom"], col, parent=pivot)
    me_moy, r_moy = mesh_moyeu(D, mat)
    lier(bpy.data.objects.new("%s_moyeu" % e["nom"], me_moy), col).parent = rotor
    me_pale = mesh_pale(D, mat)
    for k in range(3):
        p = lier(bpy.data.objects.new("%s_pale%d" % (e["nom"], k + 1), me_pale), col)
        p.parent = rotor
        p.location = (0, r_moy * 0.3, 0)
        p.rotation_euler = (0, math.radians(120 * k), 0)
    return racine, rotor


# ----------------------------------------------------------------------------
# Éolienne à partir d'un modèle 3D fourni
# ----------------------------------------------------------------------------
_modeles = {}


def importer_brut(chemin):
    """Importe le fichier et renvoie la liste des objets maillage (cachés au rendu)."""
    avant = set(bpy.data.objects)
    ext = os.path.splitext(chemin)[1].lower()
    if ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=chemin)
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=chemin)
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=chemin)
    elif ext == ".stl":
        bpy.ops.wm.stl_import(filepath=chemin)
    elif ext == ".blend":
        with bpy.data.libraries.load(chemin) as (src, dst):
            dst.objects = src.objects
        for o in dst.objects:
            if o is not None:
                bpy.context.scene.collection.objects.link(o)
    else:
        raise SystemExit("Format de modèle non pris en charge : %s (utiliser .obj, .glb, .fbx ou .blend)" % ext)
    objs = [o for o in bpy.data.objects if o not in avant]
    bpy.context.view_layer.update()
    return objs


def pieces_detachees(nv, faces):
    """Regroupe les sommets en morceaux connexes (union-find)."""
    import numpy as np
    parent = np.arange(nv)

    def racine(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for f in faces:
        r0 = racine(f[0])
        for v in f[1:]:
            r = racine(v)
            if r != r0:
                parent[r] = r0
    return np.array([racine(i) for i in range(nv)])


def preparer_modele(chemin, e, cfg):
    """Lit le modèle 3D, le met à l'échelle de l'éolienne (diamètre du rotor et hauteur du moyeu),
    sépare automatiquement la partie qui tourne (pales + moyeu) du reste (mât + nacelle).
    Renvoie (maillage_fixe, maillage_rotor, hauteur_moyeu) en mètres, axe du rotor = +Y."""
    import numpy as np
    from mathutils import Matrix
    D, H = float(e["diametre_rotor"]), float(e["hauteur_moyeu"])
    cle = (chemin, round(D, 2), round(H, 2))
    if cle in _modeles:
        return _modeles[cle]
    mc = cfg.get("modele_3d") or {}
    noms_rotor = mc.get("objets_rotor") or []
    if isinstance(noms_rotor, str):
        noms_rotor = [noms_rotor]
    objs = importer_brut(chemin)
    V, F, R_obj = [], [], []
    for o in objs:
        if o.type != "MESH" or not len(o.data.vertices):
            continue
        me = o.data
        co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        M = np.array(o.matrix_world)
        co = co @ M[:3, :3].T + M[:3, 3]
        base = sum(len(v) for v in V)
        V.append(co)
        F.extend([tuple(base + i for i in p.vertices) for p in me.polygons])
        est_r = any(n.lower() in o.name.lower() for n in noms_rotor)
        R_obj.append(np.full(len(co), est_r))
    for o in objs:
        bpy.data.objects.remove(o, do_unlink=True)
    V = np.vstack(V); R_obj = np.concatenate(R_obj)
    nv = len(V)
    zmin = V[:, 2].min()
    bas = V[V[:, 2] < zmin + 0.01 * (V[:, 2].max() - zmin)]
    pied = np.array([bas[:, 0].mean(), bas[:, 1].mean(), zmin])

    comp = pieces_detachees(nv, F)
    ids, inv = np.unique(comp, return_inverse=True)
    taille = np.array([np.ptp(V[inv == k], axis=0).max() for k in range(len(ids))])
    haut = V[:, 2].max() - zmin

    if noms_rotor and R_obj.any():
        rot = R_obj.copy()
        pales_idx = [k for k in range(len(ids)) if rot[inv == k].all() and taille[k] > 0.15 * haut]
    else:
        # Les pales : morceaux longs (plus de 15 % de la hauteur) qui ne touchent pas le sol
        pales_idx = [k for k in range(len(ids))
                     if taille[k] > 0.15 * haut and V[inv == k][:, 2].min() > zmin + 0.2 * haut]
        rot = None
    if len(pales_idx) < 2:
        raise SystemExit("Impossible de reconnaître les pales dans %s. Indiquer les noms des objets qui "
                         "tournent dans config.json (modele_3d.objets_rotor)." % chemin)
    pales = np.isin(inv, pales_idx)
    centres = np.array([V[inv == k].mean(axis=0) for k in pales_idx])
    centre = centres.mean(axis=0)
    _, _, vt = np.linalg.svd(V[pales] - V[pales].mean(axis=0), full_matrices=False)
    axe = vt[2] / np.linalg.norm(vt[2])
    if np.dot(axe[:2], centre[:2] - pied[:2]) < 0:
        axe = -axe
    if abs(axe[2]) > 0.3:
        raise SystemExit("L'axe du rotor détecté n'est pas horizontal : modèle couché ? (axe %s)" % axe)
    rel = V - centre
    proj = rel @ axe
    radial = np.linalg.norm(rel - np.outer(proj, axe), axis=1)
    R_mod = radial[pales].max()
    if rot is None:
        p_arriere = proj[pales].min() - 0.01 * R_mod
        rot = pales.copy()
        for k in range(len(ids)):
            m = inv == k
            if k in pales_idx:
                continue
            if proj[m].min() >= p_arriere and radial[m].max() < 0.15 * R_mod:
                rot[m] = True      # moyeu / cône devant la nacelle
    ech = D / (2 * R_mod)
    if str(mc.get("echelle", "auto")) != "auto":
        ech = float(mc["echelle"])
    h_mod = centre[2] - zmin
    delta = H / ech - h_mod           # allongement du mât, en unités du modèle
    z_coupe = h_mod - 0.1 * R_mod     # au-dessous : mât seul
    print("  Modèle %s : %d pales, rotor %.1f m de diamètre, moyeu d'origine à %.1f m -> mât %s de %.1f m" % (
        os.path.basename(chemin), len(pales_idx), D, h_mod * ech,
        "allongé" if delta >= 0 else "raccourci", abs(delta * ech)))
    if z_coupe + delta <= 0:
        raise SystemExit("Hauteur de moyeu trop faible pour ce modèle.")

    # Repère local : origine au pied du mât, axe du rotor vers +Y
    ang = math.atan2(axe[0], axe[1])
    Rz = np.array(Matrix.Rotation(ang, 3, "Z"))
    loc = (V - pied)
    z = loc[:, 2]
    loc[:, 2] = np.where(z < z_coupe, z * (z_coupe + delta) / z_coupe, z + delta)
    loc = (loc @ Rz.T) * ech
    hub = np.array([centre[0] - pied[0], centre[1] - pied[1], h_mod + delta]) @ Rz.T * ech

    mat = materiau_peinture(cfg) if not bpy.data.materials.get("Peinture_eolienne") else bpy.data.materials["Peinture_eolienne"]

    def construire(masque, nom, origine):
        idx = np.nonzero(masque)[0]
        remap = -np.ones(nv, dtype=int); remap[idx] = np.arange(len(idx))
        faces = [tuple(remap[v] for v in f) for f in F if all(masque[v] for v in f)]
        me = bpy.data.meshes.new(nom)
        me.from_pydata((loc[idx] - origine).tolist(), [], faces)
        me.validate()
        for p in me.polygons:
            p.use_smooth = False
        me.materials.append(mat)
        return me
    me_fixe = construire(~rot, "V_fixe", np.zeros(3))
    me_rot = construire(rot, "V_rotor", hub)
    res = (me_fixe, me_rot, hub)
    _modeles[cle] = res
    return res


def creer_eolienne_modele(e, col, chemin, cfg):
    me_fixe, me_rot, hub = preparer_modele(chemin, e, cfg)
    racine = vide("Eolienne_%s" % e["nom"], col, loc=(e["x"], e["y"], e["z_affiche"]))
    lier(bpy.data.objects.new("%s_fixe" % e["nom"], me_fixe), col).parent = racine
    pivot = vide("%s_moyeu" % e["nom"], col, parent=racine, loc=tuple(hub))
    rotor = lier(bpy.data.objects.new("%s_rotor" % e["nom"], me_rot), col)
    rotor.parent = pivot
    return racine, rotor


# ----------------------------------------------------------------------------
# Relief (masque) et repères
# ----------------------------------------------------------------------------
def creer_relief(g, col, mat, abaissement, centre):
    me = bpy.data.meshes.new("Relief")
    nx, ny, pas = g["nx"], g["ny"], g["pas"]
    verts = []
    for j in range(ny):
        for i in range(nx):
            x, y = g["x0"] + i * pas, g["y0"] + j * pas
            d = math.hypot(x - centre[0], y - centre[1])
            verts.append((x, y, g["z"][j * nx + i] - abaissement - d * d * 0.87 / (2 * 6371008.8)))
    faces = [(j * nx + i, j * nx + i + 1, (j + 1) * nx + i + 1, (j + 1) * nx + i)
             for j in range(ny - 1) for i in range(nx - 1)]
    me.from_pydata(verts, [], faces)
    me.materials.append(mat)
    o = bpy.data.objects.new("Relief_masque", me)
    return lier(o, col)


def creer_reperes(reps, col, mat):
    for r in reps:
        h = float(r.get("hauteur_m", 30))
        bm = bmesh.new()
        import mathutils
        bmesh.ops.create_cone(bm, cap_ends=True, segments=12, radius1=1.5, radius2=1.5, depth=h,
                              matrix=mathutils.Matrix.Translation((0, 0, h / 2)))
        bmesh.ops.create_uvsphere(bm, u_segments=12, v_segments=8, radius=4,
                                  matrix=mathutils.Matrix.Translation((0, 0, h)))
        me = mesh_depuis_bmesh("Repere_" + r.get("nom", ""), bm, mat)
        o = lier(bpy.data.objects.new("Repere_" + r.get("nom", ""), me), col)
        o.location = (r["x"], r["y"], r["z"])


# ----------------------------------------------------------------------------
# Lumière
# ----------------------------------------------------------------------------
def creer_eclairage(sc, soleil, cfg):
    ecl = cfg.get("eclairage", {})
    ensoleille = ecl.get("ensoleille", True) and soleil["hauteur"] > 0
    w = bpy.data.worlds.new("Ciel")
    w.use_nodes = True
    bg = w.node_tree.nodes.get("Background")
    if ensoleille:
        bg.inputs["Color"].default_value = (0.55, 0.65, 0.85, 1)
        bg.inputs["Strength"].default_value = float(ecl.get("force_ciel", 0.9))
    else:
        bg.inputs["Color"].default_value = (0.85, 0.87, 0.9, 1)
        bg.inputs["Strength"].default_value = float(ecl.get("force_ciel_couvert", 1.3))
    sc.world = w
    if ensoleille:
        ld = bpy.data.lights.new("Soleil", type="SUN")
        ld.energy = float(ecl.get("force_soleil", 3.5))
        ld.angle = math.radians(0.53)
        ld.color = (1.0, 0.96, 0.9)
        o = bpy.data.objects.new("Soleil", ld)
        sc.collection.objects.link(o)
        az, el = math.radians(soleil["azimut"]), math.radians(soleil["hauteur"])
        vers_soleil = Vector((math.sin(az) * math.cos(el), math.cos(az) * math.cos(el), math.sin(el)))
        o.rotation_mode = "QUATERNION"
        o.rotation_quaternion = (-vers_soleil).to_track_quat("-Z", "Y")


# ----------------------------------------------------------------------------
# Caméra 360
# ----------------------------------------------------------------------------
class Trajet:
    def __init__(self, scene):
        self.d = scene["trajet"]
        self.t0, self.pas = self.d[0][0], scene["pas_trajet_s"]

    def pose(self, t):
        f = (t - self.t0) / self.pas
        f = min(max(f, 0), len(self.d) - 1.0001)
        i = int(f); u = f - i
        a, b = self.d[i], self.d[i + 1]
        return [a[k] + u * (b[k] - a[k]) for k in range(1, 5)]   # x, y, z, cap


def creer_camera(sc):
    cd = bpy.data.cameras.new("Camera360")
    cd.type = "PANO"
    try:
        cd.panorama_type = "EQUIRECTANGULAR"           # Blender 4.x / 5.x
    except AttributeError:
        cd.cycles.panorama_type = "EQUIRECTANGULAR"    # Blender 3.x
    cd.clip_start = 0.5
    cd.clip_end = 60000
    cam = bpy.data.objects.new("Camera360", cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam.rotation_mode = "XYZ"
    return cam


def poser_camera(cam, trajet, t, cfg, frame=None):
    x, y, z, cap = trajet.pose(t - float(cfg.get("decalage_gps_s", 0.0)))
    cap += float(cfg.get("decalage_cap_deg", 0.0))
    cam.location = (x, y, z)
    # Caméra horizontale (vidéo exportée avec « mise à niveau de l'horizon »),
    # centre de l'image dans la direction du cap.
    cam.rotation_euler = (math.radians(90 + float(cfg.get("tangage_deg", 0.0))),
                          math.radians(float(cfg.get("roulis_deg", 0.0))),
                          math.radians(-cap))
    if frame is not None:
        cam.keyframe_insert("location", frame=frame)
        cam.keyframe_insert("rotation_euler", frame=frame)
    return cap


# ----------------------------------------------------------------------------
# Programme principal
# ----------------------------------------------------------------------------
def construire(cfg, scene, mode):
    vider_scene()
    sc = bpy.context.scene
    regler_rendu(cfg, sc)
    fps = sc.render.fps / sc.render.fps_base

    col_e = bpy.data.collections.new("Eoliennes"); sc.collection.children.link(col_e)
    mat = materiau_peinture(cfg)
    vent = float(cfg.get("vent_provenance_deg", 225))
    tr_min = float(cfg.get("rotation_tr_min", 12))
    alea = random.Random(1)
    mc = cfg.get("modele_3d") or {}
    for e in scene["eoliennes"]:
        modele = e.get("modele") or mc.get("fichier")
        if modele:
            racine, rotor = creer_eolienne_modele(e, col_e, chemin_abs(cfg, modele), cfg)
            axe, sens = "Y", int(mc.get("sens_rotation", -1))
        else:
            racine, rotor = creer_eolienne_generee(e, col_e, mat, fps, cfg)
            axe, sens = "Y", -1
        racine.rotation_euler = (0, 0, math.radians(-vent))   # rotor face au vent
        if rotor is not None:
            driver_rotation(rotor, axe, fps, tr_min * alea.uniform(0.9, 1.1), alea.uniform(0, 2 * math.pi), sens)

    if scene.get("relief") and cfg.get("relief", {}).get("masquer_par_relief", True):
        col_r = bpy.data.collections.new("Relief"); sc.collection.children.link(col_r)
        creer_relief(scene["relief"], col_r, materiau_masque(),
                     float(cfg.get("relief", {}).get("abaissement_m", 2.0)),
                     scene.get("centre_courbure", [0, 0]))

    if mode == "apercu" or cfg.get("afficher_reperes_dans_film", False):
        if scene.get("reperes"):
            col_p = bpy.data.collections.new("Reperes"); sc.collection.children.link(col_p)
            creer_reperes(scene["reperes"], col_p, materiau_repere())

    creer_eclairage(sc, scene["soleil"], cfg)
    cam = creer_camera(sc)
    return sc, cam, fps


def cadre_eoliennes(cam, scene, marge_deg=2.5):
    """Zone de l'image 360 (coordonnées 0-1, origine en bas à gauche) qui contient les éoliennes :
    on ne calcule que cette zone, le reste de l'image reste transparent."""
    inv = cam.matrix_world.inverted()
    azs, els = [], []
    for e in scene["eoliennes"]:
        R = e["diametre_rotor"] / 2.0
        base = Vector((e["x"], e["y"], e["z_affiche"]))
        moyeu = base + Vector((0, 0, e["hauteur_moyeu"]))
        for p, rayon in ((base, 5.0), (moyeu, R * 1.08)):
            q = inv @ p
            dist = max(q.length, 1.0)
            az = math.degrees(math.atan2(q.x, -q.z))
            el = math.degrees(math.atan2(q.y, math.hypot(q.x, q.z)))
            ang = math.degrees(math.asin(min(1.0, rayon / dist)))
            if ang > 60:
                return (0.0, 1.0, 0.0, 1.0)
            da = ang / max(0.2, math.cos(math.radians(el)))
            azs += [az - da, az + da]
            els += [el - ang, el + ang]
    if not azs:
        return (0.0, 1.0, 0.0, 1.0)
    # Passage par l'arrière de l'image (±180°) : on calcule toute la largeur
    if max(azs) - min(azs) > 180 or max(azs) > 179 or min(azs) < -179:
        x0, x1 = 0.0, 1.0
    else:
        x0 = max(0.0, 0.5 + (min(azs) - marge_deg) / 360.0)
        x1 = min(1.0, 0.5 + (max(azs) + marge_deg) / 360.0)
    y0 = max(0.0, 0.5 + (min(els) - marge_deg) / 180.0)
    y1 = min(1.0, 0.5 + (max(els) + marge_deg) / 180.0)
    return (x0, x1, y0, y1)


def duree_rendu(cfg, trajet):
    debut = float(cfg.get("debut_s", 0) or 0)
    fin = cfg.get("fin_s")
    if fin is None:
        fin = trajet.d[-1][0] + float(cfg.get("decalage_gps_s", 0.0))
    return debut, float(fin)


def ffmpeg():
    return os.environ.get("FFMPEG", "ffmpeg")


def main():
    a = args_script()
    chemin_cfg = a[0]
    mode = a[1] if len(a) > 1 else "scene"
    with open(chemin_cfg, encoding="utf-8") as f:
        cfg = json.load(f)
    cfg["_dossier"] = os.path.dirname(os.path.abspath(chemin_cfg))
    travail = chemin_abs(cfg, cfg.get("dossier_travail", "travail"))
    with open(os.path.join(travail, "scene.json"), encoding="utf-8") as f:
        scene = json.load(f)
    trajet = Trajet(scene)
    sc, cam, fps = construire(cfg, scene, mode)

    if mode == "apercu":
        t = float(a[2]) if len(a) > 2 else float(cfg.get("debut_s", 0) or 0) + 5
        f = int(round(t * fps)) + 1
        sc.frame_set(f)
        cap = poser_camera(cam, trajet, t, cfg)
        sc.render.use_motion_blur = False
        sc.render.resolution_percentage = int(cfg.get("rendu", {}).get("pourcentage_apercu", 50))
        sc.cycles.samples = 16
        img = os.path.join(travail, "apercu_eoliennes.png")
        sc.render.filepath = img
        print("Aperçu à %.2f s (cap caméra %.1f°)..." % (t, cap % 360))
        bpy.ops.render.render(write_still=True)
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(travail, "scene.blend"))
        video = chemin_abs(cfg, cfg.get("video"))
        sortie = os.path.join(travail, "apercu_%06.2fs.jpg" % t)
        if video and os.path.exists(video):
            try:
                sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
                import ciel
                mc = cfg.get("masque_ciel", {}) or {}
                entrees = [ffmpeg(), "-y", "-loglevel", "error", "-ss", "%.3f" % t, "-i", video, "-i", img]
                if mc.get("actif", True):
                    W, H = ciel.taille_video(ffmpeg(), video)
                    rgb = ciel.lire_bande_video(ffmpeg(), video, t, W, H)
                    m = ciel.masque_ciel_precis(rgb, H, mc)
                    pgm = os.path.join(travail, "apercu_masque.pgm")
                    ciel.ecrire_pgm(pgm, m)
                    # image de contrôle : ce qui est considéré comme « devant » est teinté en rouge
                    ctrl = rgb.copy()
                    ctrl[m < 128] = (ctrl[m < 128] * 0.4 + np.array([200, 0, 0]) * 0.6).astype(np.uint8)
                    ppm = os.path.join(travail, "apercu_masque_controle.ppm")
                    with open(ppm, "wb") as fh:
                        fh.write(b"P6\n%d %d\n255\n" % (ctrl.shape[1], ctrl.shape[0])); fh.write(ctrl.tobytes())
                    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", ppm,
                                    os.path.join(travail, "apercu_masque_controle.jpg")], check=False)
                    cmd = entrees + ["-i", pgm, "-filter_complex", ciel.filtre_bande(W, H)]
                else:
                    cmd = entrees + ["-filter_complex", ciel.FILTRE_SANS_MASQUE.format(fin="")]
                subprocess.run(cmd + ["-frames:v", "1", "-q:v", "3", sortie], check=True)
                print("\nOK : aperçu superposé à la vidéo -> %s" % sortie)
            except Exception as ex:
                print("\nffmpeg indisponible ou erreur (%s). L'image des éoliennes seule est ici : %s" % (ex, img))
        else:
            print("\nVidéo introuvable (%s) : image des éoliennes seule -> %s" % (video, img))
        return

    debut, fin = duree_rendu(cfg, trajet)
    n = int(math.floor((fin - debut) * fps))
    print("Animation de la caméra : %d images (%.1f s -> %.1f s)" % (n, debut, fin))
    for f in range(1, n + 1):
        poser_camera(cam, trajet, debut + (f - 1) / fps, cfg, frame=f)
    sc.frame_start, sc.frame_end = 1, n
    dossier = os.path.join(travail, "rendu_%gs_%gs" % (debut, fin))
    os.makedirs(dossier, exist_ok=True)
    sc.render.filepath = os.path.join(dossier, "img_#####")
    sc.render.use_overwrite = False      # reprise possible après interruption
    sc.render.use_placeholder = True
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(travail, "scene.blend"))
    if mode == "rendu":
        def fait(f):
            ch = os.path.join(dossier, "img_%05d.png" % f)
            return os.path.exists(ch) and os.path.getsize(ch) > 0
        a_faire = [f for f in range(1, n + 1) if not fait(f)]
        print("Rendu : %d images restantes sur %d" % (len(a_faire), n))
        import time
        sc.render.use_border = True
        sc.render.use_crop_to_border = False
        t0 = time.time()
        for k, f in enumerate(a_faire):
            sc.frame_set(f)
            cadre = cadre_eoliennes(cam, scene)
            sc.render.border_min_x, sc.render.border_max_x, sc.render.border_min_y, sc.render.border_max_y = cadre
            sc.render.filepath = os.path.join(dossier, "img_%05d.png" % f)
            bpy.ops.render.render(write_still=True)
            dt = (time.time() - t0) / (k + 1)
            reste = dt * (len(a_faire) - k - 1)
            print("Image %d/%d (%d sur %d à faire) : %.1f s par image, fin estimée dans %d h %02d min" % (
                f, n, k + 1, len(a_faire), dt, reste // 3600, (reste % 3600) // 60))
        print("\nOK : images dans %s\nÉtape suivante : 4_assembler.ps1" % dossier)
    else:
        print("\nOK : scène enregistrée dans %s" % os.path.join(travail, "scene.blend"))


main()
