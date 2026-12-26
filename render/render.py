"""Roblox .rbxlx + scene JSON -> mp4. Runs on GitHub Actions with the bpy module."""
import json, math, os, subprocess, sys, tempfile
import xml.etree.ElementTree as ET
import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import assets
import extras
import post
from extras import replace_mesh

PART_CLASSES = {"Part", "WedgePart", "CornerWedgePart", "MeshPart", "UnionOperation",
                "SpawnLocation", "Seat", "VehicleSeat", "TrussPart"}
# Roblox is Y-up, Blender is Z-up
CONV = Matrix(((1, 0, 0, 0), (0, 0, -1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))
NEON, METAL, GLASS = 288, {1040, 1088, 1072}, 1568


def rb(p):
    return Vector((p[0], -p[2], p[1]))


def read_prop(e):
    tag, name = e.tag, e.get("name")
    if tag == "CoordinateFrame":
        c = {x.tag: float(x.text) for x in e}
        return name, [c[k] for k in ("X Y Z R00 R01 R02 R10 R11 R12 R20 R21 R22".split())]
    if tag == "Vector3":
        return ("Size" if name == "size" else name), [float(e.find(a).text) for a in "XYZ"]
    if tag == "Color3uint8":
        n = int(e.text)
        return "Color", [((n >> s) & 255) / 255 for s in (16, 8, 0)]
    if tag == "Color3" and len(e):
        return name, [float(e.find(a).text) for a in "RGB"]
    if tag in ("float", "double", "int", "int64"):
        return name, float(e.text)
    if tag == "token":
        return name, int(e.text)
    if tag == "bool":
        return name, e.text == "true"
    if tag in ("string", "ProtectedString"):
        return name, e.text or ""
    if tag == "Content" and len(e):
        return name, e[0].text or ""
    return name, None


def parse(path):
    if path.lower().endswith((".rbxl", ".rbxm")):
        out = os.path.join(tempfile.mkdtemp(), "c.rbxlx")
        subprocess.run([os.environ.get("LUNE", "lune"), "run",
                        os.path.join(os.path.dirname(os.path.abspath(__file__)), "convert.luau"), path, out],
                       check=True, timeout=120)
        path = out

    def walk(item):
        cls, props = item.get("class"), {}
        for e in item.find("Properties") if item.find("Properties") is not None else []:
            k, v = read_prop(e)
            if v is not None:
                props[k] = v
        name = props.pop("Name", cls)
        return dict(cls=cls, name=name, props=props, children=[walk(c) for c in item.findall("Item")])

    return [walk(i) for i in ET.parse(path).getroot().findall("Item")]


def run_scripts(tree):
    def has_script(n):
        return n["cls"] == "Script" or any(map(has_script, n["children"]))

    if not any(map(has_script, tree)):
        return tree, []
    d = tempfile.mkdtemp()
    src, dst = os.path.join(d, "in.json"), os.path.join(d, "out.json")
    with open(src, "w") as f:
        json.dump(tree, f)
    try:
        subprocess.run([os.environ.get("LUNE", "lune"), "run",
                        os.path.join(os.path.dirname(os.path.abspath(__file__)), "runtime.luau"), src, dst],
                       check=True, timeout=90)
        with open(dst) as f:
            out = json.load(f)
        return out["tree"], out["log"]
    except (subprocess.SubprocessError, OSError) as e:
        return tree, [f"scripts not applied: {type(e).__name__}"]


def flatten(tree):
    """Split the tree into parts, lights and the Lighting service settings."""
    parts, lights, env = [], [], {}
    hidden = {"ServerStorage", "ReplicatedStorage", "StarterPack", "StarterGui", "StarterPlayer"}

    def walk(n, prefix, parent):
        nonlocal env
        cls, p = n["cls"], n["props"]
        full = f"{prefix}/{n['name']}" if prefix else n["name"]
        part = None
        if cls == "Lighting":
            env = p
        if cls in PART_CLASSES and "CFrame" in p:
            part = dict(path=full, name=n["name"], cls=cls, cf=p["CFrame"],
                        size=p.get("Size", [4, 1.2, 2]),
                        color=tuple(round(x * 255) for x in p.get("Color", [0.64, 0.64, 0.65])),
                        alpha=1 - p.get("Transparency", 0), material=int(p.get("Material", 256)),
                        shape=int(p.get("shape", 1)), mesh=p.get("MeshId", p.get("MeshID", "")),
                        texture=p.get("TextureID", p.get("TextureId", "")), decals=[])
            parts.append(part)
        if cls in ("Decal", "Texture") and parent:
            parent["decals"].append(p)
        if cls in ("SpecialMesh", "FileMesh") and parent:
            parent["mesh"] = p.get("MeshId", parent["mesh"])
            parent["texture"] = p.get("TextureId", parent["texture"])
        if cls in ("PointLight", "SpotLight", "SurfaceLight") and parent and p.get("Enabled", True):
            lights.append((cls, p, parent))
        for c in n["children"]:
            walk(c, full, part)

    for top in tree:
        if top["cls"] not in hidden:
            walk(top, "", None)
    return parts, lights, env


def mesh_data(cls, shape, size):
    """Vertices in Roblox local space, already scaled by size."""
    sx, sy, sz = (s / 2 for s in size)
    if cls == "Part" and shape in (0, 2):
        import bmesh
        bm = bmesh.new()
        if shape == 0:
            bmesh.ops.create_icosphere(bm, subdivisions=3, radius=min(sx, sy, sz))
        else:  # cylinder axis is X in Roblox
            r = min(sy, sz)
            bmesh.ops.create_cone(bm, cap_ends=True, segments=24, radius1=r, radius2=r,
                                  depth=sx * 2, matrix=Matrix.Rotation(math.pi / 2, 4, "Y"))
        bm.verts.index_update()
        v = [tuple(x.co) for x in bm.verts]
        f = [[x.index for x in face.verts] for face in bm.faces]
        bm.free()
        return v, f
    v = [(-sx, -sy, -sz), (sx, -sy, -sz), (sx, -sy, sz), (-sx, -sy, sz),
         (-sx, sy, -sz), (sx, sy, -sz), (sx, sy, sz), (-sx, sy, sz)]
    if cls == "WedgePart":  # slope faces front (-Z) and up, tall side at +Z
        v = [v[0], v[1], v[2], v[3], v[7], v[6]]
        return v, [[0, 1, 2, 3], [3, 2, 5, 4], [0, 4, 5, 1], [0, 3, 4], [1, 5, 2]]
    return v, [[0, 1, 2, 3], [4, 7, 6, 5], [0, 4, 5, 1], [1, 5, 6, 2], [2, 6, 7, 3], [3, 7, 4, 0]]


def linear(c):
    return tuple((x / 255) ** 2.2 for x in c)


def cf_matrix(c):
    x, y, z, a, b, cc, d, e, f, g, h, i = c
    return CONV @ Matrix(((a, b, cc, x), (d, e, f, y), (g, h, i, z), (0, 0, 0, 1)))


def material(cache, color, alpha, mat, glow):
    key = (color, round(alpha, 2), mat)
    if key not in cache:
        m = bpy.data.materials.new("m")
        m.use_nodes = True
        b = m.node_tree.nodes["Principled BSDF"]
        rgb = (*linear(color), 1)
        b.inputs["Base Color"].default_value = rgb
        b.inputs["Roughness"].default_value = 0.3 if mat in METAL else 0.7
        b.inputs["Metallic"].default_value = 0.8 if mat in METAL else 0
        b.inputs["Alpha"].default_value = min(alpha, 0.4) if mat == GLASS else alpha
        if mat == NEON:
            b.inputs["Emission Color"].default_value = rgb
            b.inputs["Emission Strength"].default_value = glow
        cache[key] = m
    return cache[key]


def lerp(a, b, t):
    if isinstance(a, (list, tuple)):
        return [lerp(x, y, t) for x, y in zip(a, b)]
    return a + (b - a) * t


def sample(keys, t, field, default):
    """Smooth keyframe lookup. A key with cut=true is a hard cut."""
    ks = sorted((k for k in keys if field in k), key=lambda k: k["t"])
    if not ks:
        return default
    if t <= ks[0]["t"]:
        return ks[0][field]
    for a, b in zip(ks, ks[1:]):
        if a["t"] <= t < b["t"]:
            if b.get("cut"):
                return a[field]
            u = (t - a["t"]) / (b["t"] - a["t"])
            return lerp(a[field], b[field], u * u * (3 - 2 * u))
    return ks[-1][field]


ROBLOX = (".rbxl", ".rbxlx", ".rbxm", ".rbxmx")


def roblox_model(c):
    """Parts of a Roblox model file, bottom centre moved to c.pos and turned by c.rotY."""
    parts, lights, _ = flatten(parse(os.path.join("models", os.path.basename(c["file"]))))
    if not parts:
        return parts, lights
    stem = os.path.splitext(c["file"])[0]
    mid = [sum(p["cf"][i] for p in parts) / len(parts) for i in (0, 1, 2)]
    mid[1] = min(p["cf"][1] - p["size"][1] / 2 for p in parts)
    k = c.get("scale", 1)
    turn = Matrix.Rotation(math.radians(c.get("rotY", 0)), 3, "Y")
    for p in parts:
        cf = p["cf"]
        pos = turn @ (Vector([cf[i] - mid[i] for i in range(3)]) * k) + Vector(c.get("pos", [0, 0, 0]))
        rot = turn @ Matrix((cf[3:6], cf[6:9], cf[9:12]))
        p["cf"] = [*pos, *rot[0], *rot[1], *rot[2]]
        p["size"] = [x * k for x in p["size"]]
        p["path"] = f"{stem}/{p['path']}"
    return parts, lights


def build(parts, file_lights, env, scene_cfg):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    light = dict(from_file(env), **scene_cfg.get("lighting", {}))
    cache, objects = {}, []
    hide = [h.lower() for h in scene_cfg.get("hide", [])]
    for p in parts:
        if p["alpha"] <= 0.02 or any(h in p["path"].lower() for h in hide):
            continue
        verts, faces = mesh_data(p["cls"], p["shape"], p["size"])
        me = bpy.data.meshes.new(p["path"][-60:])
        me.from_pydata(verts, [], faces)
        me.materials.append(material(cache, p["color"], p["alpha"], p["material"],
                                     light.get("neon", 3)))
        m = cf_matrix(p["cf"])
        ob = bpy.data.objects.new(me.name, me)
        ob.matrix_world = m
        sc.collection.objects.link(ob)
        replace_mesh(ob, p)
        extras.add_textures(ob, p)
        objects.append((p["path"].lower(), ob, m.copy()))

    for i, (cls, q, part) in enumerate(file_lights):
        if any(h in part["path"].lower() for h in hide):
            continue
        d = bpy.data.lights.new(f"f{i}", "POINT" if cls == "PointLight" else "SPOT")
        rng = q.get("Range", 16)
        d.energy = q.get("Brightness", 1) * rng * rng * 3
        d.color = [x ** 2.2 for x in q.get("Color", [1, 1, 1])]
        o = bpy.data.objects.new(d.name, d)
        o.matrix_world = cf_matrix(part["cf"])
        if cls != "PointLight":
            d.spot_size = math.radians(min(q.get("Angle", 90), 170))
            face = [(1, 0, 0), (0, 1, 0), (0, 0, 1), (-1, 0, 0), (0, -1, 0), (0, 0, -1)][int(q.get("Face", 5))]
            world_dir = (o.matrix_world.to_3x3() @ Vector(face)).normalized()
            o.matrix_world = Matrix.LocRotScale(o.matrix_world.translation,
                                                world_dir.to_track_quat("-Z", "Y"), None)
        sc.collection.objects.link(o)

    world = bpy.data.worlds.new("w")
    sc.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes["Background"]
    bg.inputs["Color"].default_value = (*linear(light.get("sky", [140, 180, 230])), 1)
    bg.inputs["Strength"].default_value = light.get("ambient", 0.7)

    sun = bpy.data.lights.new("sun", "SUN")
    sun.energy = light.get("sun_strength", 3)
    sun.color = linear(light.get("sun_color", [255, 238, 215]))
    so = bpy.data.objects.new("sun", sun)
    el, az = math.radians(light.get("sun_elevation", 40)), math.radians(light.get("sun_azimuth", 30))
    direction = Vector((math.cos(el) * math.sin(az), math.cos(el) * math.cos(az), math.sin(el)))
    so.rotation_euler = direction.to_track_quat("Z", "Y").to_euler()
    sc.collection.objects.link(so)

    for i, l in enumerate(light.get("lights", [])):
        d = bpy.data.lights.new(f"l{i}", "POINT")
        d.energy = l.get("power", 2000)
        d.color = linear(l.get("color", [255, 200, 140]))
        d.shadow_soft_size = l.get("radius", 1)
        o = bpy.data.objects.new(f"l{i}", d)
        o.location = rb(l["pos"])
        sc.collection.objects.link(o)
    return sc, objects


def from_file(env):
    """Defaults taken from the place's Lighting service."""
    if not env:
        return {}
    out = {}
    clock = env.get("ClockTime")
    if clock is None and env.get("TimeOfDay"):
        h, m, sec = map(float, env["TimeOfDay"].split(":"))
        clock = h + m / 60 + sec / 3600
    if clock is not None:
        day = math.sin((clock - 6) / 12 * math.pi)
        out["sun_elevation"] = max(day * 70, 25 if day <= 0 else 4)
        out["sun_azimuth"] = (clock - 12) * 15
        if day <= 0:
            out.update(sun_strength=0.3, sun_color=[150, 180, 255], sky=[15, 22, 45], ambient=0.5)
        elif day < 0.35:
            out.update(sun_color=[255, 160, 90], sky=[235, 150, 120])
    if "Brightness" in env and "sun_strength" not in out:
        out["sun_strength"] = env["Brightness"] * 1.5
    return out


def main(map_path, scene_path, out_path):
    with open(scene_path) as f:
        cfg = json.load(f)
    if cfg.get("clips"):
        open("scripts.log", "w").write("montage")
        return post.montage(cfg, out_path)
    log, tree, world_map = [], [], None
    ext = os.path.splitext(map_path)[1].lower() if os.path.isfile(map_path) else ""
    if ext in ROBLOX:
        tree = parse(map_path)
        if cfg.get("run_scripts", True):
            tree, log = run_scripts(tree)
    elif ext:  # a non-Roblox 3D map
        world_map = os.path.abspath(map_path)
    with open("scripts.log", "w") as f:
        f.write("\n".join(log)[:3000] or "no server scripts")
    parts, file_lights, env = flatten(tree)
    others = []
    for c in cfg.get("models", []):
        if c["file"].lower().endswith(ROBLOX):
            more, lamps = roblox_model(c)
            parts += more
            file_lights += lamps
        else:
            others.append(c)
    if world_map:
        others.append({"file": world_map, "map": True, "scale": cfg.get("map_scale", 1)})
    if not any((parts, others, cfg.get("characters"), cfg.get("images"), cfg.get("texts"))):
        sys.exit("Nothing to render. " + "; ".join(log))
    cfg = dict(cfg, models=others)
    sc, objects = build(parts, file_lights, env, cfg)
    fps = int(cfg.get("fps", 24))
    sc.render.fps = fps
    rigs = extras.setup_characters(cfg, parts, sc, objects)
    models = extras.setup_models(cfg, sc)
    strikes = extras.setup_strikes(cfg.get("lighting", {}).get("strikes", []), sc)

    cam = bpy.data.cameras.new("cam")
    cam.sensor_fit = "VERTICAL"
    cam.clip_end = 100000
    cam.clip_start = 0.1
    sc.view_settings.view_transform = "Standard"  # keeps Roblox and image colors true
    co = bpy.data.objects.new("cam", cam)
    sc.collection.objects.link(co)
    sc.camera = co

    keys = cfg.get("camera") or []
    if not keys:  # default: one orbit around the whole map
        pts = [p["cf"][:3] for p in parts] or [(0, 0, 0)]
        lo = [min(x[i] for x in pts) for i in range(3)]
        hi = [max(x[i] for x in pts) for i in range(3)]
        mid = [(a + b) / 2 for a, b in zip(lo, hi)]
        r = max(hi[0] - lo[0], hi[2] - lo[2], 40)
        keys = [dict(t=i, pos=[mid[0] + r * math.sin(i * math.pi / 4), mid[1] + r * 0.5,
                               mid[2] + r * math.cos(i * math.pi / 4)], look=mid) for i in range(9)]

    overlays = extras.setup_2d(cfg, sc, co)
    duration = float(cfg.get("duration") or max(k["t"] for k in keys) or 5)
    duration = min(duration, 60)
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = int(cfg.get("samples", 16))
    sc.cycles.use_denoising = True
    sc.render.use_persistent_data = True
    height = int(cfg.get("height", 540))
    width = int(height * (9 / 16 if cfg.get("vertical") else 16 / 9)) // 2 * 2
    sc.render.resolution_x, sc.render.resolution_y = width, height // 2 * 2
    sc.render.image_settings.file_format = "PNG"

    frames = tempfile.mkdtemp()
    total = max(1, round(duration * fps))
    moves = cfg.get("moves", [])
    groups = []
    for mv in moves:
        hit = [(ob, m) for path, ob, m in objects if mv["name"].lower() in path]
        if hit:
            center = sum((m.translation for _, m in hit), Vector()) / len(hit)
            groups.append((mv["keys"], hit, center))

    for i in range(total):
        t = i / fps
        pos = rb(sample(keys, t, "pos", [50, 40, 50]))
        look = rb(sample(keys, t, "look", [0, 0, 0]))
        co.location = pos
        co.rotation_euler = (look - pos).to_track_quat("-Z", "Y").to_euler()
        cam.angle_y = math.radians(sample(keys, t, "fov", 70))
        for mkeys, hit, center in groups:
            off = rb(sample(mkeys, t, "offset", [0, 0, 0]))
            rot = Matrix.Rotation(math.radians(sample(mkeys, t, "rotY", 0)), 4, "Z")
            tr = Matrix.Translation(center + off) @ rot @ Matrix.Translation(-center)
            for ob, m in hit:
                ob.matrix_world = tr @ m
        if cfg.get("ortho"):
            cam.type, cam.ortho_scale = "ORTHO", float(cfg["ortho"])
        extras.animate_2d(t, overlays, cam, sample)
        extras.animate(t, i, sc, rigs, models, strikes, sample)
        sc.render.filepath = os.path.join(frames, f"{i:05d}.png")
        bpy.ops.render.render(write_still=True)
        print(f"FRAME {i + 1}/{total}", flush=True)

    fade = min(float(cfg.get("fade", 0.5)), total / fps / 4)
    vf = []
    if fade > 0:
        vf = ["-vf", f"fade=t=in:d={fade},fade=t=out:st={max(0, total / fps - fade)}:d={fade}"]
    silent = os.path.join(frames, "video.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(fps), "-i", os.path.join(frames, "%05d.png"),
                    *vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", silent], check=True)
    post.finish(silent, cfg, out_path)


if __name__ == "__main__":
    main(*sys.argv[1:4])
