-- Mini Roblox runtime: runs server Scripts over the parsed place and writes the resulting tree.
local fs = require("@lune/fs")
local serde = require("@lune/serde")
local luau = require("@lune/luau")
local process = require("@lune/process")
local roblox = require("@lune/roblox")
local CFrame, Vector3, Color3 = roblox.CFrame, roblox.Vector3, roblox.Color3

local tree = serde.decode("json", fs.readFile(process.args[1]))
local log = {}

local PARTS = { Part = 1, WedgePart = 1, CornerWedgePart = 1, MeshPart = 1, UnionOperation = 1, SpawnLocation = 1, Seat = 1, VehicleSeat = 1, TrussPart = 1 }
local ISA = { BasePart = PARTS, PVInstance = PARTS, Light = { PointLight = 1, SpotLight = 1, SurfaceLight = 1 }, LuaSourceContainer = { Script = 1, LocalScript = 1, ModuleScript = 1 } }

local signal
signal = setmetatable({}, { __index = function(_, k)
	if k == "Connect" or k == "Once" or k == "ConnectParallel" then
		return function() return { Disconnect = function() end } end
	end
	return function() end
end })
local EVENTS = { Touched = 1, TouchEnded = 1, Changed = 1, ChildAdded = 1, ChildRemoved = 1, DescendantAdded = 1, PlayerAdded = 1, PlayerRemoving = 1, Heartbeat = 1, Stepped = 1, RenderStepped = 1, Died = 1, Completed = 1, Triggered = 1, MouseClick = 1, OnServerEvent = 1, OnClientEvent = 1, Event = 1, AttributeChanged = 1 }

local Instance = {}
local methods = {}
local data = setmetatable({}, { __mode = "k" })

local function setParent(self, parent)
	local d = data[self]
	if d.parent then
		local list = data[d.parent].children
		local i = table.find(list, self)
		if i then table.remove(list, i) end
	end
	d.parent = parent
	if parent then table.insert(data[parent].children, self) end
end

local meta = {}
meta.__index = function(self, k)
	local d = data[self]
	if k == "Parent" then return d.parent end
	if k == "Name" then return d.name end
	if k == "ClassName" then return d.class end
	if methods[k] then return methods[k] end
	local p = d.props
	if k == "Position" and p.CFrame then return p.CFrame.Position end
	if k == "Orientation" and p.CFrame then
		local x, y, z = p.CFrame:ToOrientation()
		return Vector3.new(math.deg(x), math.deg(y), math.deg(z))
	end
	if p[k] ~= nil then return p[k] end
	if EVENTS[k] then return signal end
	return methods.FindFirstChild(self, k)
end
meta.__newindex = function(self, k, v)
	local d = data[self]
	local p = d.props
	if k == "Parent" then setParent(self, v)
	elseif k == "Name" then d.name = v
	elseif k == "Position" then p.CFrame = (p.CFrame or CFrame.new()).Rotation + v
	elseif k == "Orientation" or k == "Rotation" then
		p.CFrame = CFrame.new((p.CFrame or CFrame.new()).Position) * CFrame.fromOrientation(math.rad(v.X), math.rad(v.Y), math.rad(v.Z))
	elseif k == "BrickColor" then p.Color = v.Color
	else p[k] = v end
end

function Instance.new(class, parent)
	local self = {}
	local props = {}
	if PARTS[class] then
		props = { CFrame = CFrame.new(), Size = Vector3.new(4, 1.2, 2), Color = Color3.fromRGB(163, 162, 165), Transparency = 0, Material = roblox.Enum.Material.Plastic }
	elseif ISA.Light[class] then
		props = { Color = Color3.new(1, 1, 1), Brightness = 1, Range = 16, Angle = 90, Enabled = true }
	end
	data[self] = { class = class, name = class, props = props, children = {}, parent = nil }
	setmetatable(self, meta)
	if parent then setParent(self, parent) end
	return self
end

function methods:GetChildren() return table.clone(data[self].children) end
function methods:GetDescendants()
	local out = {}
	local function walk(n)
		for _, c in data[n].children do table.insert(out, c); walk(c) end
	end
	walk(self)
	return out
end
function methods:FindFirstChild(name, deep)
	for _, c in (if deep then methods.GetDescendants(self) else data[self].children) do
		if data[c].name == name then return c end
	end
	return nil
end
function methods:WaitForChild(name) return methods.FindFirstChild(self, name) end
function methods:FindFirstChildOfClass(class)
	for _, c in data[self].children do if data[c].class == class then return c end end
	return nil
end
function methods:IsA(class)
	local c = data[self].class
	return c == class or class == "Instance" or (ISA[class] ~= nil and ISA[class][c] ~= nil)
end
methods.FindFirstChildWhichIsA = function(self, class)
	for _, c in data[self].children do if methods.IsA(c, class) then return c end end
	return nil
end
function methods:Clone()
	local d = data[self]
	local n = Instance.new(d.class)
	data[n].name = d.name
	data[n].props = table.clone(d.props)
	for _, c in d.children do setParent(methods.Clone(c), n) end
	return n
end
function methods:Destroy() setParent(self, nil) end
methods.Remove = methods.Destroy
function methods:ClearAllChildren()
	for _, c in methods.GetChildren(self) do setParent(c, nil) end
end
function methods:GetPivot()
	local p = data[self].props
	if p.CFrame then return p.CFrame end
	if p.PrimaryPart then return data[p.PrimaryPart].props.CFrame end
	local sum, n = Vector3.new(), 0
	for _, c in methods.GetDescendants(self) do
		if PARTS[data[c].class] then sum += data[c].props.CFrame.Position; n += 1 end
	end
	return CFrame.new(if n > 0 then sum / n else sum)
end
function methods:PivotTo(target)
	local move = target * methods.GetPivot(self):Inverse()
	local list = methods.GetDescendants(self)
	table.insert(list, self)
	for _, c in list do
		local p = data[c].props
		if p.CFrame then p.CFrame = move * p.CFrame end
	end
end
methods.SetPrimaryPartCFrame = methods.PivotTo
methods.MoveTo = function(self, pos) methods.PivotTo(self, methods.GetPivot(self).Rotation + pos) end
function methods:SetAttribute(k, v) data[self].props["@" .. k] = v end
function methods:GetAttribute(k) return data[self].props["@" .. k] end
function methods:GetPropertyChangedSignal() return signal end
methods.GetAttributeChangedSignal = methods.GetPropertyChangedSignal
function methods:GetPlayers() return {} end
function methods:IsServer() return true end
function methods:IsClient() return false end
function methods:IsStudio() return false end
function methods:AddItem() end
-- tweens jump straight to their goal
function methods:Create(target, _, goal)
	return { Play = function() for k, v in goal do target[k] = v end end, Cancel = function() end, Completed = signal }
end

local function load(node, parent)
	local inst = Instance.new(node.cls, parent)
	local d = data[inst]
	d.name = node.name
	for k, v in node.props do
		if k == "CFrame" then d.props.CFrame = CFrame.new(table.unpack(v))
		elseif k == "Size" then d.props.Size = Vector3.new(table.unpack(v))
		elseif k == "Color" or k == "Ambient" or k == "OutdoorAmbient" or k == "FogColor" then d.props[k] = Color3.new(table.unpack(v))
		else d.props[k] = v end
	end
	for _, c in node.children do load(c, inst) end
	return inst
end

local game = Instance.new("DataModel")
for _, n in tree do load(n, game) end
local function service(_, name)
	local s = methods.FindFirstChildOfClass(game, name)
	if not s then s = Instance.new(name, game) end
	return s
end
methods.GetService = service

local Random = { new = function(seed)
	math.randomseed(seed or 1)
	return {
		NextNumber = function(_, a, b) a = a or 0; b = b or 1; return a + math.random() * (b - a) end,
		NextInteger = function(_, a, b) return math.random(a, b) end,
	}
end }

local modules = {}
local run
local function envFor(script)
	local waits = 0
	local function wait(t)
		waits += 1
		if waits > 3000 then error("stopped: endless loop", 0) end
		return t or 0.03, 0
	end
	local env = {
		script = script, game = game, workspace = service(game, "Workspace"),
		Instance = Instance, Vector3 = Vector3, CFrame = CFrame, Color3 = Color3, Random = Random,
		Vector2 = roblox.Vector2, UDim = roblox.UDim, UDim2 = roblox.UDim2, BrickColor = roblox.BrickColor,
		Enum = roblox.Enum, NumberRange = roblox.NumberRange, NumberSequence = roblox.NumberSequence,
		NumberSequenceKeypoint = roblox.NumberSequenceKeypoint, ColorSequence = roblox.ColorSequence,
		ColorSequenceKeypoint = roblox.ColorSequenceKeypoint, TweenInfo = { new = function() return {} end },
		wait = wait, task = { wait = wait, spawn = function(f, ...) pcall(f, ...) end, defer = function(f, ...) pcall(f, ...) end, delay = function(_, f, ...) pcall(f, ...) end },
		spawn = function(f) pcall(f) end, delay = function(_, f) pcall(f) end, tick = os.clock, time = os.clock,
		require = function(m) return run(m) end,
		typeof = function(v) return if data[v] then "Instance" else typeof(v) end,
		print = print, warn = print,
	}
	for _, name in { "math", "table", "string", "ipairs", "pairs", "next", "select", "unpack", "type", "tostring", "tonumber", "pcall", "xpcall", "error", "assert", "os", "coroutine", "setmetatable", "getmetatable", "rawget", "rawset", "utf8", "bit32" } do
		env[name] = getfenv()[name]
	end
	env._G = {}
	env.shared = env._G
	return env
end

run = function(script)
	if modules[script] ~= nil then return modules[script] end
	local f = luau.load(data[script].props.Source or "", { environment = envFor(script), debugName = data[script].name, injectGlobals = false })
	local result = f()
	modules[script] = result
	return result
end

for _, root in { "Workspace", "ServerScriptService" } do
	for _, s in methods.GetDescendants(service(game, root)) do
		if data[s].class == "Script" and not data[s].props.Disabled then
			local ok, err = pcall(run, s)
			table.insert(log, data[s].name .. (if ok then ": ok" else ": " .. string.sub(tostring(err), 1, 160)))
		end
	end
end

local function dump(inst)
	local d = data[inst]
	local props = {}
	for k, v in d.props do
		local t = typeof(v)
		if k == "CFrame" then props[k] = { v:GetComponents() }
		elseif k == "Size" then props[k] = { v.X, v.Y, v.Z }
		elseif t == "Color3" then props[k] = { v.R, v.G, v.B }
		elseif t == "number" or t == "string" or t == "boolean" then props[k] = v
		elseif k == "Material" or k == "Shape" or k == "Face" then props[k] = v.Value
		end
	end
	if props.Shape then props.shape, props.Shape = props.Shape, nil end
	local children = {}
	for _, c in d.children do table.insert(children, dump(c)) end
	return { cls = d.class, name = d.name, props = props, children = children }
end

local out = {}
for _, c in data[game].children do table.insert(out, dump(c)) end
fs.writeFile(process.args[2], serde.encode("json", { tree = out, log = log }))
