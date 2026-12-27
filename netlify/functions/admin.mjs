// Admin panel: upload, list and delete files.
import { listFiles, saveFile, deleteFile, FOLDERS } from "../lib/files.mjs";

const PAGE = `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Админка</title>
<style>body{font:16px system-ui;max-width:480px;margin:24px auto;padding:0 16px}select,input,button{font:inherit;padding:8px}
input[type=file]{width:100%;margin:12px 0}li{display:flex;justify-content:space-between;gap:8px;padding:8px 0;border-bottom:1px solid #ddd}ul{padding:0}span{overflow-wrap:anywhere}</style>
<h2>Файлы</h2>
<select id="d"><option value="images">Фото</option><option value="models">Модели</option><option value="maps">Карты</option><option value="audio">Звук</option><option value="animations">Анимации</option></select>
<input type="file" id="f"><p id="s"></p><ul id="l"></ul>
<script>
const $ = (id) => document.getElementById(id);
const url = (q) => location.pathname + "?" + new URLSearchParams(q);
async function load() {
  const res = await fetch(url({ folder: $("d").value }));
  if (!res.ok) return ($("s").textContent = await res.text());
  $("l").replaceChildren(...(await res.json()).map((name) => {
    const li = document.createElement("li"), t = document.createElement("span"), b = document.createElement("button");
    t.textContent = name; b.textContent = "Удалить";
    b.onclick = async () => {
      if (!confirm("Удалить " + name + "?")) return;
      const r = await fetch(url({ folder: $("d").value, name }), { method: "DELETE" });
      $("s").textContent = r.ok ? "Удалено" : await r.text();
      load();
    };
    li.append(t, b);
    return li;
  }));
}
$("d").onchange = load;
$("f").onchange = async () => {
  const file = $("f").files[0];
  if (!file) return;
  if (file.size > 4.5e6) return ($("s").textContent = "Больше 4.5 МБ: залей прямо в GitHub или дай Claude ссылку");
  $("s").textContent = "Загружаю…";
  const res = await fetch(url({ folder: $("d").value, name: file.name.replace(/[^\\p{L}\\p{N}_\\- .]/gu, "_") }), { method: "POST", body: file });
  $("s").textContent = res.ok ? "Готово" : await res.text();
  $("f").value = "";
  load();
};
load();
</script>`;

export default async (req, context) => {
  const secret = process.env.MCP_SECRET;
  if (!secret || context.params.secret !== secret) return new Response("Not found", { status: 404 });
  const q = new URL(req.url).searchParams;
  const folder = q.get("folder"), name = q.get("name");
  try {
    if (req.method === "GET" && !folder) return new Response(PAGE, { headers: { "content-type": "text/html; charset=utf-8" } });
    if (req.method === "GET") return Response.json((await listFiles(folder)).map((f) => f.name));
    if (req.method === "DELETE") await deleteFile(folder, name || "");
    else if (req.method === "POST") {
      const bytes = Buffer.from(await req.arrayBuffer());
      if (!bytes.length || bytes.length > 4.5e6) return new Response("bad file size", { status: 413 });
      await saveFile(folder, name || "", bytes);
    } else return new Response(null, { status: 405 });
    return new Response("ok");
  } catch (e) {
    return new Response(e.message, { status: 400 });
  }
};

export const config = { path: "/admin/:secret" };
