# Roblox render MCP
Netlify hosts the MCP server, GitHub Actions renders the mp4. Nothing runs on your phone.

## Setup
1. Create a GitHub repo and upload everything from this zip, keeping the folders
   (including `.github/workflows/render.yml`).
2. GitHub > Settings > Developer settings > Fine-grained tokens. Give it only this repo:
   Contents: Read and write, Actions: Read and write.
3. Netlify > Add new project > Import from GitHub > this repo.
4. Netlify environment variables:
   - `GITHUB_REPO` = `yourname/yourrepo`
   - `GITHUB_TOKEN` = the token
   - `MCP_SECRET` = a long random string (30+ letters and digits)
   Then redeploy.
5. claude.ai > Settings > Connectors > Add custom connector:
   `https://YOURSITE.netlify.app/mcp/YOUR_SECRET`
6. Put your `.rbxlx` into `maps/` in the repo.

Keep the URL private: anyone who has it can use your server.

## Admin panel
`https://YOURSITE.netlify.app/admin/YOUR_SECRET`: upload (up to 4.5 MB), list and delete
photos, models and maps from your phone.
Claude can also add files from a direct https link (up to 20 MB) and delete them.

## Ask Claude
"List my maps, look at the objects, make a 5 second 360p test flyover at sunset."

## Features
- Server Scripts in Workspace and ServerScriptService run before rendering.
- Lighting time of day and brightness, PointLight, SpotLight, lightning strikes.
- R6 and R15: spawn new ones or animate rigs in the map (idle, walk, run, wave, jump).
- Your own models in `models/`: glb, gltf, fbx, obj, stl, with their animations (glb/fbx).
- MeshPart: put `models/meshes/<assetId>.obj` (or glb/fbx) to replace the box.

- Maps in `maps/`: rbxl, rbxlx, rbxm, rbxmx, glb, gltf, fbx, obj, stl.
- Roblox models (rbxm, rbxmx) can also go in `models/`.
- 2D: png/jpg/webp in `images/` (on screen or in the world), captions, flat camera.

- Subtitles, music and sounds (`audio/`), joining several renders with transitions.
- Roblox meshes, textures, decals and animations by ID (needs the key below).
- Your own KeyframeSequence animations in `animations/` (rbxm/rbxmx).

## Roblox assets (optional)
Create an Open Cloud API key in Roblox Creator Dashboard with the `legacy-asset:manage`
permission. Add it in GitHub > repo Settings > Secrets and variables > Actions as
`ROBLOX_API_KEY`. Never paste it into a chat. You can only download assets your account may access.

## Limits
- Scripts run in a small imitation of Roblox: no physics, players, events or LocalScripts.
  Tweens jump to the end. A failing script is reported in `status`.
- Mesh formats 1-5 are read; newer ones and unions stay boxes.
- Assets created only by scripts at runtime are not downloaded.
- Animation playback is approximate. CurveAnimation is not supported.
- Terrain, material textures, clothing and UI are not imported.
- SurfaceLight acts like a spotlight.
- Rendering is on CPU. Keep clips short.
- GitHub limits files added via the web page to 25 MB.
- Public repo: your map and videos are visible to everyone. Private repo: limited free minutes.
