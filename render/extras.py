"""Characters (R6/R15), imported models and lightning strikes."""
import glob, math, os, random, re
import assets
import bpy
from mathutils import Matrix, Vector

CONV = Matrix(((1, 0, 0, 0), (0, 0, -1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))
MODEL_DIR = "models"


def rb(p):
    return Vector((p[0], -p[2], p[1]))


def import_file(path):
    before = set(bpy.data.objects)
    ext = path.rsplit(".", 1)[-1].lower()
    if ext in ("glb", "gltf"):
        bpy.ops.import_scene.gltf(filepath=path)
    elif ext == "fbx":
        bpy.ops.import_scene.fbx(filepath=path)
    elif ext == "obj":
        bpy.ops.wm.obj_import(filepath=path)
    elif ext == "stl":
        bpy.ops.wm.stl_import(filepath=path)
    else:
        raise ValueError(f"unsupported model format: {ext}")
    bpy.context.view_layer.update()
    return [o for o in bpy.data.objects if o not in before]


def bounds(objs):
    pts = [o.matrix_world @ Vector(c) for o in objs if o.type == "MESH" for c in o.bound_box]
    if not pts:
        return Vector(), Vector((1, 1, 1))
    lo = Vector(min(p[i] for p in pts) for i in range(3))
    hi = Vector(max(p[i] for p in pts) for i in range(3))
    return lo, hi


def replace_mesh(ob, part):
    """Use models/meshes/<assetId>.* instead of a box, stretched to the part size."""
    found = re.search(r"(\d{5,})", part.get("mesh") or "")
    files = glob.glob(f"{MODEL_DIR}/meshes/{found.group(1)}.*") if found else []
    if not files:
        downloaded = assets.local(assets.asset_id(part.get("mesh")))
        if downloaded and downloaded.endswith(".mesh"):
            roblox_mesh(ob, part, downloaded)
        return
    new = import_file(files[0])
    meshes = [o for o in new if o.type == "MESH"]
    if meshes:
        me = meshes[0].data.copy()
        me.transform(CONV.inverted() @ meshes[0].matrix_world)  # to Roblox axes
        lo = Vector(min(v.co[i] for v in me.vertices) for i in range(3))
        hi = Vector(max(v.co[i] for v in me.vertices) for i in range(3))
        fit = [part["size"][i] / max(hi[i] - lo[i], 1e-6) for i in range(3)]
        for v in me.vertices:
            v.co = Vector((v.co[i] - (lo[i] + hi[i]) / 2) * fit[i] for i in range(3))
        me.materials.clear()
        me.materials.append(ob.data.materials[0])
        ob.data = me
    for o in new:
        bpy.data.objects.remove(o)


def roblox_mesh(ob, part, path):
    try:
        verts, uvs, faces = assets.read_mesh(path)
    except Exception as e:  # keep the box
        print("mesh kept as box:", e)
        return
    lo = [min(v[i] for v in verts) for i in range(3)]
    hi = [max(v[i] for v in verts) for i in range(3)]
    fit = [part["size"][i] / max(hi[i] - lo[i], 1e-6) for i in range(3)]
    verts = [[(v[i] - (lo[i] + hi[i]) / 2) * fit[i] for i in range(3)] for v in verts]
    me = bpy.data.meshes.new("rbxmesh")
    me.from_pydata(verts, [], faces)
    layer = me.uv_layers.new()
    for poly in me.polygons:
        for li in poly.loop_indices:
            layer.data[li].uv = uvs[me.loops[li].vertex_index]
    me.materials.append(ob.data.materials[0])
    ob.data = me


def textured(base, path):
    m = base.copy()
    n, link = m.node_tree.nodes, m.node_tree.links.new
    bsdf = n["Principled BSDF"]
    tex = n.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(os.path.abspath(path))
    mix = n.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.inputs[6].default_value = bsdf.inputs["Base Color"].default_value
    link(tex.outputs["Alpha"], mix.inputs[0])
    link(tex.outputs["Color"], mix.inputs[7])
    link(mix.outputs[2], bsdf.inputs["Base Color"])
    return m


def add_textures(ob, part):
    """MeshPart texture, or Decals/Textures laid on their face of a box."""
    own = assets.local(assets.asset_id(part.get("texture")))
    if own and ob.data.uv_layers:
        ob.data.materials[0] = textured(ob.data.materials[0], own)
    if part["cls"] == "WedgePart" or len(ob.data.polygons) != 6:
        return
    normals = [(1, 0, 0), (0, 1, 0), (0, 0, 1), (-1, 0, 0), (0, -1, 0), (0, 0, -1)]
    for d in part.get("decals", []):
        path = assets.local(assets.asset_id(d.get("Texture")))
        if not path:
            continue
        normal = Vector(normals[int(d.get("Face", 5))])
        ob.data.update()
        poly = max(ob.data.polygons, key=lambda p: p.normal.dot(normal))
        up = Vector((0, 1, 0)) if abs(normal.y) < 0.5 else Vector((0, 0, -1))
        right = up.cross(normal)
        layer = ob.data.uv_layers.active or ob.data.uv_layers.new()
        pts = [ob.data.vertices[ob.data.loops[i].vertex_index].co for i in poly.loop_indices]
        xs, ys = [p.dot(right) for p in pts], [p.dot(up) for p in pts]
        for li, x, y in zip(poly.loop_indices, xs, ys):
            layer.data[li].uv = ((x - min(xs)) / (max(xs) - min(xs)), (y - min(ys)) / (max(ys) - min(ys)))
        ob.data.materials.append(textured(ob.data.materials[0], path))
        poly.material_index = len(ob.data.materials) - 1


def flat_material(rgb):
    m = bpy.data.materials.new("c")
    m.use_nodes = True
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (*[(x / 255) ** 2.2 for x in rgb], 1)
    return m


def box(name, size, pos, mat, sc):
    x, y, z = (s / 2 for s in size)
    v = [(a, b, c) for a in (-x, x) for b in (-y, y) for c in (-z, z)]
    f = [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]
    me = bpy.data.meshes.new(name)
    me.from_pydata(v, [], f)
    me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    ob.matrix_world = CONV @ Matrix.Translation(pos)
    sc.collection.objects.link(ob)
    return ob


def spawn_rig(kind, pos, colors, sc):
    skin = flat_material(colors.get("skin", [245, 205, 48]))
    shirt = flat_material(colors.get("shirt", [13, 105, 172]))
    pants = flat_material(colors.get("pants", [75, 151, 75]))
    dark = flat_material([30, 30, 30])
    rows = [("Head", (1.2, 1.2, 1.2), (0, 4.6, 0), skin)]
    if kind == "R6":
        rows.append(("Torso", (2, 2, 1), (0, 3, 0), shirt))
        for side, s in (("Left", -1), ("Right", 1)):
            rows.append((f"{side} Arm", (1, 2, 1), (1.5 * s, 3, 0), skin))
            rows.append((f"{side} Leg", (1, 2, 1), (0.5 * s, 1, 0), pants))
    else:
        rows += [("UpperTorso", (2, 1.6, 1), (0, 3.2, 0), shirt), ("LowerTorso", (2, 0.4, 1), (0, 2.2, 0), pants)]
        for side, s in (("Left", -1), ("Right", 1)):
            rows += [(f"{side}UpperArm", (1, 0.95, 1), (1.5 * s, 3.52, 0), shirt),
                     (f"{side}LowerArm", (0.98, 0.8, 0.98), (1.5 * s, 2.65, 0), skin),
                     (f"{side}Hand", (0.96, 0.3, 0.96), (1.5 * s, 2.1, 0), skin),
                     (f"{side}UpperLeg", (1, 0.95, 1), (0.5 * s, 1.52, 0), pants),
                     (f"{side}LowerLeg", (0.98, 0.8, 0.98), (0.5 * s, 0.65, 0), pants),
                     (f"{side}Foot", (0.96, 0.25, 1.1), (0.5 * s, 0.125, 0), dark)]
    out = {}
    base = Vector(pos)
    for name, size, rel, mat in rows:
        out[name] = (box(name, size, base + Vector(rel), mat, sc), size)
    face = 0.61
    for x in (-0.25, 0.25):
        out[f"Eye{x}"] = (box("eye", (0.14, 0.24, 0.04), base + Vector((x, 4.72, -face)), dark, sc), (0.14, 0.24, 0.04))
    return out, base + Vector((0, 3, 0))


def setup_characters(cfg, parts, sc, objects):
    bpy.context.view_layer.update()
    rigs = []
    for c in cfg.get("characters", []):
        if c.get("spawn"):
            limbs, root = spawn_rig(c["spawn"].upper(), c.get("pos", [0, 0, 0]), c.get("colors", {}), sc)
        else:  # animate a rig already in the map
            key = c["name"].lower()
            limbs, root = {}, None
            for path, ob, m in objects:
                segs = path.split("/")
                if key in segs[:-1]:
                    real = next(p for p in parts if p["path"].lower() == path)
                    limbs[real["name"]] = (ob, real["size"])
                    if real["name"] in ("HumanoidRootPart", "Torso", "UpperTorso"):
                        root = Vector(real["cf"][:3])
            if root is None:
                continue
        rest = {n: ob.matrix_world.copy() for n, (ob, _) in limbs.items()}
        base = limbs.get("HumanoidRootPart") or limbs.get("Torso") or limbs.get("UpperTorso")
        facing = -(base[0].matrix_world.to_3x3() @ Vector((0, 0, 1)))  # Roblox -Z is forward
        name = c.get("anim", "idle")
        frames = [] if name in ("idle", "walk", "run", "wave", "jump") else load_animation(name)
        rigs.append(dict(anim=frames, cfg=c, limbs=limbs, rest=rest, root=rb(root), yaw=math.atan2(-facing.x, facing.y)))
    return rigs


def pose(anim, t, side):
    """Joint angles in degrees: shoulder, elbow, hip, knee. side is -1 left, +1 right."""
    if anim in ("walk", "run"):
        fast = anim == "run"
        ph = math.sin(t * math.tau * (2.2 if fast else 1.3)) * side
        amp = 55 if fast else 30
        return -ph * amp, 70 if fast else 15, ph * amp, -max(0, ph) * (80 if fast else 40)
    if anim == "wave" and side > 0:
        return 150, 25 + 30 * math.sin(t * 10), 0, 0
    if anim == "jump":
        k = abs(math.sin(t * 3))
        return 140 * k, 10, 35 * k, -60 * k
    return 3 * math.sin(t * 2), 6, 0, 0


def load_animation(name):
    """KeyframeSequence from animations/<file> or a downloaded asset id: [(time, {part: cframe})]."""
    import render
    path = assets.local(assets.asset_id(name)) or os.path.join("animations", os.path.basename(name))
    if not os.path.isfile(path):
        print("animation not found:", name)
        return []
    frames = []

    def poses(n, out):
        if n["cls"] == "Pose" and "CFrame" in n["props"] and n["props"].get("Weight", 1) > 0:
            out[n["name"]] = n["props"]["CFrame"]
        for c in n["children"]:
            poses(c, out)

    def walk(n):
        if n["cls"] == "Keyframe":
            out = {}
            poses(n, out)
            frames.append((n["props"].get("Time", 0), out))
        else:
            for c in n["children"]:
                walk(c)

    for node in render.parse(path):
        walk(node)
    return sorted(frames, key=lambda f: f[0])


def pose_matrix(c):
    x, y, z, a, b, cc, d, e, f, g, h, i = c
    return Matrix(((a, b, cc, x), (d, e, f, y), (g, h, i, z), (0, 0, 0, 1)))


def keyframe_pose(frames, t, name):
    """Interpolated pose of one part, looping, in Roblox joint space."""
    keys = [(at, p[name]) for at, p in frames if name in p]
    if not keys:
        return Matrix.Identity(4)
    length = frames[-1][0]
    t = t % length if length > 0 else 0
    before = max((k for k in keys if k[0] <= t), default=keys[0], key=lambda k: k[0])
    after = min((k for k in keys if k[0] > t), default=before, key=lambda k: k[0])
    a, b = pose_matrix(before[1]), pose_matrix(after[1])
    u = (t - before[0]) / (after[0] - before[0]) if after[0] > before[0] else 0
    return Matrix.LocRotScale(a.translation.lerp(b.translation, u), a.to_quaternion().slerp(b.to_quaternion(), u), None)


# R6 joints are rotated compared with their parts
R6_JOINT = {"Right Arm": Matrix.Rotation(math.pi / 2, 4, "Y"), "Right Leg": Matrix.Rotation(math.pi / 2, 4, "Y"),
            "Left Arm": Matrix.Rotation(-math.pi / 2, 4, "Y"), "Left Leg": Matrix.Rotation(-math.pi / 2, 4, "Y"),
            "Torso": Matrix(((-1, 0, 0, 0), (0, 0, 1, 0), (0, 1, 0, 0), (0, 0, 0, 1))),
            "Head": Matrix(((-1, 0, 0, 0), (0, 0, 1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))}

# part, parent, pivot height as a share of part height
CHAIN = [("LowerTorso", None, 0), ("UpperTorso", "LowerTorso", -0.5), ("Torso", None, 0),
         ("Head", "UpperTorso|Torso", -0.5)]
for _side in ("Left", "Right"):
    CHAIN += [(f"{_side} Arm", "Torso", 0.25), (f"{_side} Leg", "Torso", 0.5),
              (f"{_side}UpperArm", "UpperTorso", 0.35), (f"{_side}LowerArm", f"{_side}UpperArm", 0.4),
              (f"{_side}Hand", f"{_side}LowerArm", 0.5), (f"{_side}UpperLeg", "LowerTorso", 0.5),
              (f"{_side}LowerLeg", f"{_side}UpperLeg", 0.45), (f"{_side}Foot", f"{_side}LowerLeg", 0.5)]


def play(r, t, whole):
    limbs, rest = r["limbs"], r["rest"]
    turn = Matrix.Rotation(r["yaw"], 4, "Z") @ CONV  # character space -> world
    delta = {}
    for name, parents, height in CHAIN:
        if name not in limbs:
            continue
        parent = next((delta[p] for p in (parents or "").split("|") if p in delta), Matrix.Identity(4))
        pivot = rest[name] @ Vector((0, limbs[name][1][1] * height, 0))
        pose = keyframe_pose(r["anim"], t, name)
        joint = R6_JOINT.get(name) if "Torso" in limbs else None
        if joint:
            pose = joint @ pose @ joint.inverted()
        local_move = turn @ pose @ turn.inverted()
        delta[name] = parent @ Matrix.Translation(pivot) @ local_move @ Matrix.Translation(-pivot)
    for name, (ob, _) in limbs.items():
        ob.matrix_world = whole @ delta.get(name, Matrix.Identity(4)) @ rest[name]


def animate_rig(r, t, sample):
    c, limbs, rest, root = r["cfg"], r["limbs"], r["rest"], r["root"]
    keys = c.get("path") or []
    pos, yaw = root, r["yaw"]
    if keys:
        start = sample(keys, 0, "pos", None)
        now = rb(sample(keys, t, "pos", start))
        later = rb(sample(keys, t + 0.05, "pos", start))
        before = rb(sample(keys, t - 0.05, "pos", start))
        pos = root + now - rb(start)  # first key is the spawn point
        step = later - before
        if step.xy.length > 1e-3:
            yaw = math.atan2(-step.x, step.y)
        else:
            last = sorted(keys, key=lambda k: k["t"])
            d = rb(last[-1]["pos"]) - rb(last[0]["pos"])
            if d.xy.length > 1e-3:
                yaw = math.atan2(-d.x, d.y)
    anim = c.get("anim", "idle")
    whole = Matrix.Translation(pos) @ Matrix.Rotation(yaw - r["yaw"], 4, "Z") @ Matrix.Translation(-root)
    if anim == "jump":
        whole = Matrix.Translation((0, 0, 2.5 * abs(math.sin(t * 3)))) @ whole
    if r["anim"]:
        return play(r, t, whole)
    axis = Matrix.Rotation(r["yaw"], 3, "Z") @ Vector((1, 0, 0))
    delta = {}

    def joint(name, angle, parent=None):
        if name not in limbs:
            return None
        pivot = rest[name] @ Vector((0, limbs[name][1][1] / 2, 0))
        d = (delta.get(parent, Matrix.Identity(4)) @ Matrix.Translation(pivot)
             @ Matrix.Rotation(math.radians(angle), 4, axis) @ Matrix.Translation(-pivot))
        delta[name] = d
        return name

    for side, s in (("Left", -1), ("Right", 1)):
        sh, el, hip, knee = pose(anim, t, s)
        joint(f"{side} Arm", sh)
        joint(f"{side} Leg", hip)
        joint(f"{side}UpperArm", sh)
        joint(f"{side}LowerArm", el, f"{side}UpperArm")
        joint(f"{side}Hand", 0, f"{side}LowerArm")
        joint(f"{side}UpperLeg", hip)
        joint(f"{side}LowerLeg", knee, f"{side}UpperLeg")
        joint(f"{side}Foot", 0, f"{side}LowerLeg")
    for name, (ob, _) in limbs.items():
        ob.matrix_world = whole @ delta.get(name, Matrix.Identity(4)) @ rest[name]


def setup_models(cfg, sc):
    out = []
    for c in cfg.get("models", []):
        path = c["file"] if c.get("map") else os.path.join(MODEL_DIR, os.path.basename(c["file"]))
        new = import_file(path)
        for o in new:
            if o.type in ("CAMERA", "LIGHT"):
                o.hide_render = True
        holder = bpy.data.objects.new("holder", None)
        sc.collection.objects.link(holder)
        lo, hi = bounds(new)
        scale = c["height"] / max(hi.z - lo.z, 1e-6) if c.get("height") else c.get("scale", 1)
        offset = bpy.data.objects.new("offset", None)  # bottom centre goes to the holder
        sc.collection.objects.link(offset)
        offset.parent = holder
        if not c.get("map"):  # maps keep their own origin
            offset.location = (-(lo.x + hi.x) / 2, -(lo.y + hi.y) / 2, -lo.z)
        for o in new:
            if o.parent not in new:
                o.parent = offset
        holder.scale = (scale,) * 3
        holder.location = rb(c.get("pos", [0, 0, 0]))
        holder.rotation_euler.z = math.radians(c.get("rotY", 0))
        ends = [o.animation_data.action.frame_range[1] for o in new
                if o.animation_data and o.animation_data.action]
        out.append(dict(cfg=c, holder=holder, end=max(ends, default=0)))
    return out


def setup_strikes(strikes, sc):
    out = []
    mat = bpy.data.materials.new("bolt")
    mat.use_nodes = True
    b = mat.node_tree.nodes["Principled BSDF"]
    b.inputs["Emission Color"].default_value = (0.7, 0.8, 1, 1)
    b.inputs["Emission Strength"].default_value = 30
    for i, s in enumerate(strikes):
        rnd = random.Random(i)
        end = rb(s.get("pos", [0, 0, 0]))
        curve = bpy.data.curves.new(f"bolt{i}", "CURVE")
        curve.dimensions = "3D"
        curve.bevel_depth = 0.35
        line = curve.splines.new("POLY")
        line.points.add(14)
        for k in range(15):
            u = k / 14
            j = 0 if k == 0 else 7
            line.points[k].co = (end.x + rnd.uniform(-j, j), end.y + rnd.uniform(-j, j), end.z + 150 * u, 1)
        curve.materials.append(mat)
        bolt = bpy.data.objects.new(curve.name, curve)
        lamp = bpy.data.lights.new(f"flash{i}", "POINT")
        lamp.energy = 200000
        lamp.color = (0.7, 0.8, 1)
        flash = bpy.data.objects.new(lamp.name, lamp)
        flash.location = end + Vector((0, 0, 20))
        for o in (bolt, flash):
            sc.collection.objects.link(o)
        out.append((s.get("t", 0), bolt, flash))
    return out


def animate(t, i, sc, rigs, models, strikes, sample):
    for at, bolt, flash in strikes:
        on = at <= t < at + 0.3 and int((t - at) * 20) % 3 != 2  # flicker
        bolt.hide_render = flash.hide_render = not on
    for m in models:
        keys = m["cfg"].get("path") or []
        if keys:
            m["holder"].location = rb(sample(keys, t, "pos", m["cfg"].get("pos", [0, 0, 0])))
    end = max((m["end"] for m in models), default=0)
    if end:
        sc.frame_set(int(i % end) + 1)  # loops the imported animation
    for r in rigs:
        animate_rig(r, t, sample)


def glow_material(rgb=None, image=None):
    """Unlit material, so 2D content is not shaded by the scene."""
    m = bpy.data.materials.new("flat")
    m.use_nodes = True
    n, link = m.node_tree.nodes, m.node_tree.links.new
    n.remove(n["Principled BSDF"])
    emit = n.new("ShaderNodeEmission")
    out = n["Material Output"]
    if image:
        tex = n.new("ShaderNodeTexImage")
        tex.image = image
        mix, clear = n.new("ShaderNodeMixShader"), n.new("ShaderNodeBsdfTransparent")
        link(tex.outputs["Color"], emit.inputs["Color"])
        fade = n.new("ShaderNodeMath")
        fade.name, fade.operation = "opacity", "MULTIPLY"
        fade.inputs[1].default_value = 1
        link(tex.outputs["Alpha"], fade.inputs[0])
        link(fade.outputs[0], mix.inputs["Fac"])
        link(clear.outputs[0], mix.inputs[1])
        link(emit.outputs[0], mix.inputs[2])
        link(mix.outputs[0], out.inputs["Surface"])
    else:
        emit.inputs["Color"].default_value = (*[(x / 255) ** 2.2 for x in rgb], 1)
        link(emit.outputs[0], out.inputs["Surface"])
    return m


def setup_2d(cfg, sc, cam):
    items = []

    def add(c, ob, layer):
        sc.collection.objects.link(ob)
        ob.visible_shadow = False
        if "pos" in c:  # standing in the 3D world, facing the camera
            turn = ob.constraints.new("COPY_ROTATION")
            turn.target = cam
        else:  # fixed on the screen
            ob.parent = cam
        items.append((c, ob, layer))

    for i, c in enumerate(cfg.get("images", [])):
        img = bpy.data.images.load(os.path.abspath(os.path.join("images", os.path.basename(c["file"]))))
        w = img.size[0] / max(img.size[1], 1) / 2
        me = bpy.data.meshes.new("img")
        me.from_pydata([(-w, -.5, 0), (w, -.5, 0), (w, .5, 0), (-w, .5, 0)], [], [[0, 1, 2, 3]])
        uv = me.uv_layers.new()
        for loop, co in zip(uv.data, [(0, 0), (1, 0), (1, 1), (0, 1)]):
            loop.uv = co
        me.materials.append(glow_material(image=img))
        add(c, bpy.data.objects.new("img", me), i)
    for i, c in enumerate(cfg.get("texts", [])):
        curve = bpy.data.curves.new("text", "FONT")
        curve.body = c["text"]
        curve.align_x, curve.align_y = "CENTER", "CENTER"
        curve.size = 1
        curve.materials.append(glow_material(c.get("color", [255, 255, 255])))
        add(c, bpy.data.objects.new("text", curve), 50 + i)
    return items


def animate_2d(t, items, cam, sample):
    for c, ob, layer in items:
        ob.hide_render = not (c.get("start", 0) <= t <= c.get("end", 1e9))
        keys = c.get("path") or []
        angle = math.radians(sample(keys, t, "rotate", c.get("rotate", 0)))
        fade = ob.data.materials[0].node_tree.nodes.get("opacity")
        if fade:
            fade.inputs[1].default_value = sample(keys, t, "opacity", c.get("opacity", 1))
        if "pos" in c:
            ob.location = rb(sample(keys, t, "pos", c["pos"]))
            ob.scale = (sample(keys, t, "height", c.get("height", 4)),) * 3
            continue  # world pictures face the camera
        ob.rotation_euler.z = angle
        depth = 0.5 - layer * 0.001  # later items draw on top
        if cam.type == "ORTHO":
            view = cam.ortho_scale
        else:
            view = 2 * depth * math.tan(cam.angle_y / 2)
        r = bpy.context.scene.render
        x, y = sample(keys, t, "screen", c.get("screen", [0.5, 0.5]))  # 0,0 is top left
        ob.location = ((x - 0.5) * view * r.resolution_x / r.resolution_y, (0.5 - y) * view, -depth)
        ob.scale = (view * sample(keys, t, "size", c.get("size", 0.08 if "text" in c else 0.4)),) * 3
