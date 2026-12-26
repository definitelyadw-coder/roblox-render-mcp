"""Roblox assets: mesh files, textures and KeyframeSequence animations downloaded into assets/."""
import glob, json, os, re, struct, sys, urllib.request

DIR = "assets"


def asset_id(value):
    m = re.search(r"(?:rbxassetid://|[?&]id=|^)(\d{5,})", str(value or ""))
    return m.group(1) if m else None


def local(i):
    files = glob.glob(f"{DIR}/{i}.*") if i else []
    return files[0] if files else None


def get(url, headers=None):
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}), timeout=60) as r:
        data = r.read(30_000_001)
    if len(data) > 30_000_000:
        raise ValueError("asset too large")
    if data[:2] == b"\x1f\x8b":
        import gzip
        data = gzip.decompress(data)
    return data


def download(i, key, depth=0):
    if local(i):
        return local(i)
    info = json.loads(get(f"https://apis.roblox.com/asset-delivery-api/v1/assetId/{i}", {"x-api-key": key}))
    data = get(info["location"])
    if data.startswith(b"\x89PNG"):
        ext = "png"
    elif data[:3] == b"\xff\xd8\xff":
        ext = "jpg"
    elif data.startswith(b"version "):
        ext = "mesh"
    elif data.startswith(b"<roblox!"):
        ext = "rbxm"
    elif data.startswith(b"<roblox"):
        ext = "rbxmx"
    else:
        return None
    # a Decal is a small model that points at the real image
    inner = re.search(rb"<url>[^<]*?(?:id=|rbxassetid://)(\d{5,})</url>", data) if ext == "rbxmx" else None
    if inner and b'class="Decal"' in data and depth < 2:
        real = download(inner.group(1).decode(), key, depth + 1)
        if not real:
            return None
        with open(real, "rb") as f:
            data, ext = f.read(), real.rsplit(".", 1)[1]
    os.makedirs(DIR, exist_ok=True)
    path = f"{DIR}/{i}.{ext}"
    with open(path, "wb") as f:
        f.write(data)
    return path


def read_mesh(path):
    """Roblox .mesh versions 1-5 -> (verts, uvs, faces). Newer versions raise ValueError."""
    with open(path, "rb") as f:
        data = f.read()
    head = data[:12].decode("ascii", "replace")
    major = int(head[8])
    body = data[data.index(b"\n") + 1:]
    if major == 1:
        nums = re.findall(r"\[([^\]]*)\]", body.decode("ascii", "replace"))
        triples = [tuple(map(float, n.split(","))) for n in nums]
        k = 0.5 if head.startswith("version 1.00") else 1
        verts = [tuple(c * k for c in triples[j]) for j in range(0, len(triples), 3)]
        uvs = [(triples[j + 2][0], 1 - triples[j + 2][1]) for j in range(0, len(triples), 3)]
        return verts, uvs, [(j, j + 1, j + 2) for j in range(0, len(verts), 3)]
    if major not in (2, 3, 4, 5):
        raise ValueError(f"mesh version {major} is not supported")
    size = struct.unpack_from("<H", body, 0)[0]
    lods, bones = [], 0
    if major in (2, 3):
        vsize, fsize = body[2], body[3]
        if major == 2:
            nv, nf = struct.unpack_from("<II", body, 4)
        else:
            _, nlods, nv, nf = struct.unpack_from("<HHII", body, 4)
    else:
        _, nv, nf, nlods, bones = struct.unpack_from("<HIIHH", body, 2)
        vsize, fsize = 40, 12
    at = size
    verts = [struct.unpack_from("<3f", body, at + j * vsize) for j in range(nv)]
    uvs = [struct.unpack_from("<2f", body, at + j * vsize + 24) for j in range(nv)]
    uvs = [(u, 1 - v) for u, v in uvs]
    at += nv * vsize + (nv * 8 if bones else 0)
    faces = [struct.unpack_from("<3I", body, at + j * fsize) for j in range(nf)]
    if major >= 3:
        lods = struct.unpack_from(f"<{nlods}I", body, at + nf * fsize)
    if len(lods) > 1 and 0 < lods[1] < nf:
        faces = faces[:lods[1]]  # keep only the most detailed level
    return verts, uvs, faces


def main(map_path, scene_path):
    """Runs as its own workflow step, so the API key never reaches the script runner."""
    import render
    key = os.environ.get("ROBLOX_API_KEY")
    with open(scene_path) as f:
        cfg = json.load(f)
    wanted = {asset_id(c.get("anim")) for c in cfg.get("characters", [])}
    files = [map_path] + [os.path.join("models", os.path.basename(c["file"])) for c in cfg.get("models", [])]

    def walk(n):
        for k in ("MeshId", "MeshID", "TextureID", "TextureId", "Texture"):
            wanted.add(asset_id(n["props"].get(k)))
        for c in n["children"]:
            walk(c)

    for path in files:
        if os.path.isfile(path) and path.lower().endswith(render.ROBLOX):
            for node in render.parse(path):
                walk(node)
    wanted.discard(None)
    if not wanted:
        return
    if not key:
        print(f"{len(wanted)} Roblox assets skipped: ROBLOX_API_KEY secret is not set")
        return
    for i in sorted(wanted)[:300]:
        try:
            print(i, download(i, key) or "unsupported type")
        except Exception as e:  # one bad asset must not stop the render
            print(i, "failed:", e)


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    main(*sys.argv[1:3])
