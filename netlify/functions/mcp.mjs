// Stateless MCP server (Streamable HTTP). Rendering happens in GitHub Actions.
import { XMLParser } from "fast-xml-parser";
import { saveFromUrl, deleteFile } from "../lib/files.mjs";

const env = (k) => process.env[k];
const gh = async (path, init = {}) => {
  const res = await fetch(`https://api.github.com/repos/${env("GITHUB_REPO")}${path}`, {
    ...init,
    headers: {
      authorization: `Bearer ${env("GITHUB_TOKEN")}`,
      accept: "application/vnd.github+json",
      "user-agent": "rbx-render-mcp",
      ...init.headers,
    },
  });
  if (!res.ok && res.status !== 404) throw new Error(`GitHub ${res.status}: ${(await res.text()).slice(0, 200)}`);
  return res;
};

const vec = { type: "array", items: { type: "number" }, minItems: 3, maxItems: 3 };
const TOOLS = [
  { name: "list_maps", description: "List maps in maps/: rbxl, rbxlx, rbxm, rbxmx, glb, gltf, fbx, obj, stl.", inputSchema: { type: "object", properties: {} } },
  { name: "list_models", description: "List models in models/: Roblox rbxm/rbxmx and glb, gltf, fbx, obj, stl.", inputSchema: { type: "object", properties: {} } },
  { name: "list_images", description: "List 2D pictures (png, jpg, webp) in images/.", inputSchema: { type: "object", properties: {} } },
  {
    name: "add_file",
    description: "Download a direct https link into maps, models or images. Cannot take chat attachments: for those give the user the /admin page.",
    inputSchema: { type: "object", required: ["folder", "name", "url"], properties: { folder: { enum: ["maps", "models", "images", "audio", "animations"] }, name: { type: "string", description: "with extension" }, url: { type: "string" } } },
  },
  {
    name: "delete_file",
    description: "Delete a file. Only when the user asks for it.",
    inputSchema: { type: "object", required: ["folder", "name"], properties: { folder: { enum: ["maps", "models", "images", "audio", "animations"] }, name: { type: "string" } } },
  },
  {
    name: "list_objects",
    description: "Only for .rbxlx/.rbxmx. Show models in a map with part count, center and size in studs. Call before planning camera and lights.",
    inputSchema: {
      type: "object", required: ["map"],
      properties: { map: { type: "string" }, search: { type: "string" }, depth: { type: "integer", default: 2 } },
    },
  },
  {
    name: "render",
    description: "Start an mp4 render. Coordinates are Roblox studs (Y up). Test with short duration and height 360 first. Max 60 s.",
    inputSchema: {
      type: "object",
      properties: {
        map: { type: "string", description: "From list_maps. Roblox or 3D file. Omit for a 2D-only or model-only scene." },
        map_scale: { type: "number" },
        ortho: { type: "number", description: "Flat 2D-style camera, view height in studs" },
        images: { type: "array", description: "2D pictures from list_images. {file, screen:[x,y] 0-1 from top left, size (part of screen height)} or {file, pos, height}; start, end, rotate (deg), opacity 0-1, path:[{t,screen|pos,size|height,rotate,opacity}] to animate", items: { type: "object" } },
        texts: { type: "array", description: "Captions: {text, screen:[x,y], size, color, start, end, path}", items: { type: "object" } },
        subtitles: { type: "array", description: "[{start,end,text}] seconds", items: { type: "object" } },
        subtitle_style: { type: "object", description: "size (part of height, 0.06), color [r,g,b], position top|middle|bottom, box bool" },
        audio: { type: "array", description: "[{file (from list_audio), start, end, volume, loop, fade_in, fade_out}]", items: { type: "object" } },
        duration: { type: "number" }, fps: { type: "integer" }, height: { type: "integer" },
        vertical: { type: "boolean" }, samples: { type: "integer" }, fade: { type: "number" },
        camera: {
          type: "array",
          description: "Keyframes, smoothly interpolated. cut=true makes a hard cut to that key. Omit for an orbit.",
          items: {
            type: "object", required: ["t"],
            properties: { t: { type: "number" }, pos: vec, look: vec, fov: { type: "number" }, cut: { type: "boolean" } },
          },
        },
        lighting: {
          type: "object",
          description: "sun_elevation, sun_azimuth (degrees), sun_strength, sun_color [r,g,b], sky [r,g,b], ambient, neon, lights: [{pos,color,power,radius}], strikes: [{t,pos}] (lightning bolts). Defaults come from the place file.",
        },
        moves: {
          type: "array",
          description: "Animate parts whose path contains name. keys: [{t, offset:[x,y,z], rotY}]",
          items: { type: "object", required: ["name", "keys"], properties: { name: { type: "string" }, keys: { type: "array", items: { type: "object" } } } },
        },
        hide: { type: "array", items: { type: "string" } },
        run_scripts: { type: "boolean", description: "Run server Scripts to build the map (default true)" },
        characters: {
          type: "array",
          description: "R6/R15. New: {spawn:'R6'|'R15', pos, colors:{skin,shirt,pants}}. Existing rig: {name}. Both: anim idle|walk|run|wave|jump, a Roblox animation id, or a file from list_animations, path:[{t,pos}]",
          items: { type: "object" },
        },
        models: {
          type: "array",
          description: "Files from list_models: {file, pos, rotY, height (studs) or scale, path:[{t,pos}]}. Built-in animations loop.",
          items: { type: "object", required: ["file"] },
        },
      },
    },
  },
  {
    name: "montage",
    description: "Join finished renders (job_ids, in order) into one mp4 with transitions, music and subtitles.",
    inputSchema: {
      type: "object", required: ["clips"],
      properties: {
        clips: { type: "array", items: { type: "string" }, minItems: 1, maxItems: 20 },
        transition: { type: "string", description: "cut, fade, fadeblack, fadewhite, dissolve, wipeleft, wiperight, slideleft, slideright, circleopen, circleclose, pixelize, zoomin" },
        transition_duration: { type: "number" },
        audio: { type: "array", items: { type: "object" } },
        subtitles: { type: "array", items: { type: "object" } },
        subtitle_style: { type: "object" },
      },
    },
  },
  { name: "list_audio", description: "List music and sounds in audio/.", inputSchema: { type: "object", properties: {} } },
  { name: "list_animations", description: "List KeyframeSequence files (rbxm/rbxmx) in animations/.", inputSchema: { type: "object", properties: {} } },
  {
    name: "status",
    description: "Check a render. Returns the mp4 link when done. Do not poll repeatedly: ask again only when the user asks.",
    inputSchema: { type: "object", required: ["job_id"], properties: { job_id: { type: "string" } } },
  },
];

const PART = /^(Part|WedgePart|CornerWedgePart|MeshPart|UnionOperation|SpawnLocation|Seat|VehicleSeat|TrussPart)$/;
const arr = (x) => (x === undefined ? [] : Array.isArray(x) ? x : [x]);

export function summarize(xml, { search = "", depth = 2 } = {}) {
  const doc = new XMLParser({ ignoreAttributes: false, processEntities: false }).parse(xml);
  const groups = new Map();
  const walk = (item, path) => {
    const p = item.Properties || {};
    const name = String(arr(p.string).find((s) => s["@_name"] === "Name")?.["#text"] ?? item["@_class"]);
    const full = [...path, name];
    if (PART.test(item["@_class"])) {
      const cf = arr(p.CoordinateFrame).find((c) => c["@_name"] === "CFrame");
      if (cf) {
        const key = full.slice(0, depth).join("/");
        const g = groups.get(key) || { parts: 0, lo: [1e9, 1e9, 1e9], hi: [-1e9, -1e9, -1e9] };
        const size = arr(p.Vector3).find((v) => v["@_name"].toLowerCase() === "size");
        g.parts++;
        ["X", "Y", "Z"].forEach((a, i) => {
          const half = Number(size?.[a] ?? 1) / 2;
          g.lo[i] = Math.min(g.lo[i], Number(cf[a]) - half);
          g.hi[i] = Math.max(g.hi[i], Number(cf[a]) + half);
        });
        groups.set(key, g);
      }
    }
    arr(item.Item).forEach((c) => walk(c, full));
  };
  arr(doc.roblox?.Item).forEach((i) => walk(i, []));
  const rows = [...groups]
    .filter(([k]) => k.toLowerCase().includes(search.toLowerCase()))
    .sort((a, b) => b[1].parts - a[1].parts)
    .slice(0, 60)
    .map(([k, g]) => {
      const c = g.lo.map((v, i) => Math.round((v + g.hi[i]) / 2));
      const s = g.lo.map((v, i) => Math.round(g.hi[i] - v));
      return `${k} | ${g.parts} parts | center ${c} | size ${s}`;
    });
  return rows.join("\n") || "No parts found (script-generated maps are not supported).";
}

const MAPS = /\.(rbxl|rbxlx|rbxm|rbxmx|glb|gltf|fbx|obj|stl)$/i;
const safeMap = (m, types = MAPS) => {
  if (!/^[\w\- .]+$/.test(m) || !types.test(m)) throw new Error("bad or unsupported file name");
  return m;
};
const list = async (dir, types) => {
  const res = await gh(`/contents/${dir}`);
  const files = res.ok ? (await res.json()).filter((f) => types.test(f.name)) : [];
  return files.map((f) => `${f.name} (${Math.round(f.size / 1024)} KB)`).join("\n") || `${dir}/ is empty`;
};

async function call(name, a) {
  if (name === "list_maps") return list("maps", MAPS);
  if (name === "list_models") return list("models", MAPS);
  if (name === "list_audio") return list("audio", /\.(mp3|ogg|wav|m4a)$/i);
  if (name === "list_animations") return list("animations", /\.(rbxm|rbxmx)$/i);
  if (name === "list_images") return list("images", /\.(png|jpe?g|webp)$/i);
  if (name === "add_file") {
    await saveFromUrl(a.folder, a.name, a.url);
    return `Saved ${a.folder}/${a.name}`;
  }
  if (name === "delete_file") {
    await deleteFile(a.folder, a.name);
    return `Deleted ${a.folder}/${a.name}`;
  }
  if (name === "list_objects") {
    const res = await gh(`/contents/maps/${encodeURIComponent(safeMap(a.map, /\.(rbxlx|rbxmx)$/i))}`, { headers: { accept: "application/vnd.github.raw+json" } });
    if (!res.ok) throw new Error("Map not found");
    return summarize(await res.text(), a);
  }
  if (name === "render" || name === "montage") {
    if (a.map) safeMap(a.map);
    if (name === "montage" && !(a.clips?.length && a.clips.every((c) => /^r[a-z0-9]+$/.test(c)))) throw new Error("clips must be job_ids of finished renders");
    if (name === "render") delete a.clips;
    const id = `r${Date.now().toString(36)}`;
    const { map, ...scene } = a;
    const res = await gh("/actions/workflows/render.yml/dispatches", {
      method: "POST",
      body: JSON.stringify({ ref: env("GITHUB_BRANCH") || "main", inputs: { job_id: id, map: map || "none", scene: JSON.stringify(scene) } }),
    });
    if (!res.ok) throw new Error("Workflow render.yml not found, or the token cannot reach the repo");
    return `Started. job_id: ${id}. Rendering takes minutes; check with status later.`;
  }
  if (name === "status") {
    if (!/^r[a-z0-9]+$/.test(a.job_id)) throw new Error("Bad job_id");
    const release = await gh(`/releases/tags/${a.job_id}`);
    if (release.ok) {
      const r = await release.json();
      return `Done: ${r.assets[0]?.browser_download_url}\nScripts: ${r.body}`;
    }
    const runs = (await (await gh("/actions/runs?per_page=30&event=workflow_dispatch")).json()).workflow_runs || [];
    const run = runs.find((r) => r.display_title === `render ${a.job_id}`);
    if (!run) return "Queued, not visible yet.";
    if (run.status !== "completed") return `${run.status}. Log: ${run.html_url}`;
    return `Finished with ${run.conclusion} but no video. Log: ${run.html_url}`;
  }
  throw new Error("Unknown tool");
}

export default async (req, context) => {
  if (!env("MCP_SECRET") || context.params.secret !== env("MCP_SECRET")) return new Response("Not found", { status: 404 });
  if (req.method !== "POST") return new Response(null, { status: 405 });
  let msg;
  try { msg = await req.json(); } catch { return new Response("Bad JSON", { status: 400 }); }
  if (msg.id === undefined) return new Response(null, { status: 202 });

  const reply = (body) => Response.json({ jsonrpc: "2.0", id: msg.id, ...body });
  switch (msg.method) {
    case "initialize":
      return reply({ result: { protocolVersion: msg.params?.protocolVersion || "2025-06-18", capabilities: { tools: {} }, serverInfo: { name: "rbx-render", version: "1.0.0" } } });
    case "ping":
      return reply({ result: {} });
    case "tools/list":
      return reply({ result: { tools: TOOLS } });
    case "tools/call":
      try {
        return reply({ result: { content: [{ type: "text", text: await call(msg.params.name, msg.params.arguments || {}) }] } });
      } catch (e) {
        return reply({ result: { isError: true, content: [{ type: "text", text: e.message }] } });
      }
    default:
      return reply({ error: { code: -32601, message: "Method not found" } });
  }
};

export const config = { path: "/mcp/:secret" };
