-- binary .rbxl / .rbxm -> XML
local fs = require("@lune/fs")
local process = require("@lune/process")
local roblox = require("@lune/roblox")
local source = fs.readFile(process.args[1])
if string.match(process.args[1], "rbxm$") then
	local holder = roblox.Instance.new("Model")
	holder.Name = "Imported"
	for _, item in roblox.deserializeModel(source) do item.Parent = holder end
	fs.writeFile(process.args[2], roblox.serializeModel({ holder }, true))
else
	fs.writeFile(process.args[2], roblox.serializePlace(roblox.deserializePlace(source), true))
end
