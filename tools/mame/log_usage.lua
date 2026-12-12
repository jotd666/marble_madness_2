-- Marble Madness II: logs the graphics used on screen (for the Amiga conversion)
-- usage: mame marblmd2 -autoboot_script log_usage.lua
--        then play. On exit, writes used_graphics.txt (append the file to
--        assets/amiga/used_graphics) and palette dumps (every 60 frames,
--        in palettes/: used by palette_clusters.py)
-- same format as the harness -usage option:
--   PF code flip count
--   MO code w h color flip count
local cpu = manager.machine.devices[":maincpu"]
local space = cpu.spaces["program"]
local pf_used = {}
local mo_used = {}
local frame = 0
local function r16(a) return space:read_u16(a) end
local function params()
  local p = {}
  for i = 0x10, 0x1B do
    local v = r16(0x7DBF00 + 2 * i)
    if v == 0 then v = r16(0x7CFFC0 + 2 * i) end
    p[v & 15] = (v >> 7) & 0x1FF
  end
  return p
end
local function log_frame()
  local p = params()
  local pfy, moy, mox = p[15] or 0, p[13] or 0, p[9] or 0
  for col = 0, 42 do
    for r = 0, 31 do
      local row = ((pfy >> 3) + r) & 63
      local t = r16(0x7D8000 + 2 * (col * 64 + row))
      local k = string.format("PF %04x %d", t & 0x3FFF, t >> 15)
      pf_used[k] = (pf_used[k] or 0) + 1
    end
  end
  local seen = {}
  for band = 0, 63 do
    local link = r16(0x7DBF80 + 2 * band) & 0x3FF
    for n = 0, 1023 do
      if seen[link] then break end
      seen[link] = true
      local e = 0x7DA000 + link * 8
      local w0, w1, w2, w3 = r16(e), r16(e + 2), r16(e + 4), r16(e + 6)
      local x = (((w2 >> 7) & 0x1FF) - mox) & 0x1FF
      local h, w = (w3 & 7) + 1, ((w3 >> 4) & 7) + 1
      local y = (-((w3 >> 7) & 0x1FF) - moy - h * 8) & 0x1FF
      if (x < 336 or x > 512 - 64) and (y < 240 or y > 512 - 64) then
        local k = string.format("MO %04x %d %d %d %d", w1 & 0x7FFF, w, h, w2 & 15, w1 >> 15)
        mo_used[k] = (mo_used[k] or 0) + 1
      end
      link = w0 & 0x3FF
    end
  end
end
local function dump_state()
  os.execute("mkdir -p palettes")
  local f = io.open(string.format("palettes/f%06d.bin", frame), "wb")
  f:write(space:read_range(0x7C0000, 0x7FBFFF, 8))
  f:close()
end
emu.register_frame_done(function()
  frame = frame + 1
  local ok, err = pcall(log_frame)
  if not ok then print(err) end
  if frame % 60 == 0 then dump_state() end
end)
stop_notifier = emu.add_machine_stop_notifier(function()
  local f = io.open("used_graphics.txt", "w")
  for k, v in pairs(pf_used) do f:write(k .. " " .. v .. "\n") end
  for k, v in pairs(mo_used) do f:write(k .. " " .. v .. "\n") end
  f:close()
end)
