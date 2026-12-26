// Shared file storage (GitHub repo) for the MCP tools and the admin panel.
export const FOLDERS = {
  maps: /\.(rbxl|rbxlx|rbxm|rbxmx|glb|gltf|fbx|obj|stl)$/i,
  models: /\.(rbxm|rbxmx|glb|gltf|fbx|obj|stl)$/i,
  images: /\.(png|jpe?g|webp)$/i,
  audio: /\.(mp3|ogg|wav|m4a)$/i,
  animations: /\.(rbxm|rbxmx)$/i,
};

function check(folder, name) {
  if (!Object.hasOwn(FOLDERS, folder) || !/^[\p{L}\p{N}_\- .]+$/u.test(name) || !FOLDERS[folder].test(name))
    throw new Error("bad folder or file name");
}

async function api(path, init = {}) {
  const res = await fetch(`https://api.github.com/repos/${process.env.GITHUB_REPO}/contents/${path}`, {
    ...init,
    headers: { authorization: `Bearer ${process.env.GITHUB_TOKEN}`, accept: "application/vnd.github+json", "user-agent": "rbx-render-mcp" },
  });
  if (!res.ok && res.status !== 404) throw new Error(`GitHub ${res.status}`);
  return res;
}

export async function listFiles(folder) {
  if (!Object.hasOwn(FOLDERS, folder)) throw new Error("bad folder");
  const res = await api(folder);
  return res.ok ? (await res.json()).filter((f) => FOLDERS[folder].test(f.name)) : [];
}

const branch = () => process.env.GITHUB_BRANCH || "main";

export async function saveFile(folder, name, bytes) {
  check(folder, name);
  const path = `${folder}/${encodeURIComponent(name)}`;
  const old = (await listFiles(folder)).find((f) => f.name === name);
  const res = await api(path, {
    method: "PUT",
    body: JSON.stringify({ message: `add ${name} [skip netlify]`, content: bytes.toString("base64"), sha: old?.sha, branch: branch() }),
  });
  if (!res.ok) throw new Error("Repo not found or token cannot write");
}

export async function deleteFile(folder, name) {
  check(folder, name);
  const old = (await listFiles(folder)).find((f) => f.name === name);
  if (!old) throw new Error("file not found");
  await api(`${folder}/${encodeURIComponent(name)}`, {
    method: "DELETE",
    body: JSON.stringify({ message: `delete ${name} [skip netlify]`, sha: old.sha, branch: branch() }),
  });
}

export async function saveFromUrl(folder, name, url) {
  check(folder, name);
  if (!/^https:\/\//i.test(url)) throw new Error("only https links");
  const res = await fetch(url);
  if (!res.ok) throw new Error(`download failed: ${res.status}`);
  if ((res.headers.get("content-type") || "").includes("text/html")) throw new Error("this link is a web page, not a direct file link");
  const chunks = [];
  let size = 0;
  for await (const chunk of res.body) {
    size += chunk.length;
    if (size > 20e6) throw new Error("file is over 20 MB");
    chunks.push(chunk);
  }
  await saveFile(folder, name, Buffer.concat(chunks));
}
