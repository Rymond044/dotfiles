--##################
--## KEYBINDINGS ###
--##################

-- See https://wiki.hypr.land/Configuring/Keywords/
---@module 'hl'

--##################
--## MY PROGRAMS ###
--##################

-- See https://wiki.hypr.land/Configuring/Keywords/
-- Set programs that you use
local terminal = "kitty"
local fileManager = "nautilus --new-window"
local controlCenter = "~/.config/binc/cc" -- Wi-Fi, BT, звук, питание, система… (папка CC в quickseek)
local session = "qs -p ~/Apps/quickseek ipc call quickseek folder session" -- Lock, Suspend, Restart…
local browser = "chromium" -- флаги в ~/.config/chromium-flags.conf
local bufferman = "qs -p ~/Apps/quickseek ipc call quickseek folder clipboard" -- история clipse в quickseek
local screenshot = "grim /tmp/temp_screenshot.png && eog /tmp/temp_screenshot.png"

-- Во время первой сборки плагинов сессия остаётся работоспособной.
local function plugin_action(name, method, ...)
	local args = { ... }
	return function()
		local plugin = hl.plugin[name]
		if plugin and plugin[method] then
			plugin[method](table.unpack(args))
		else
			hl.exec_cmd("notify-send 'Desktop setup' 'Plugins are not ready yet. Check dotfiles-first-login.service.'")
		end
	end
end

local mainMod = "SUPER" -- Sets "Windows" key as main modifier

-- Example binds, see https://wiki.hypr.land/Configuring/Binds/ for more
hl.bind(mainMod .. " + return", hl.dsp.exec_cmd(terminal))
hl.bind(mainMod .. " + SHIFT + Q", hl.dsp.window.close())
hl.bind(mainMod .. " + M", hl.dsp.exit()):remove()
hl.bind(mainMod .. " + E", hl.dsp.exec_cmd(fileManager))
hl.bind(mainMod .. " + V", hl.dsp.window.float({ action = "toggle" })):remove()
hl.bind(mainMod .. " + SHIFT + V", hl.dsp.window.float({ action = "toggle" }))
hl.bind(mainMod .. " + Space", hl.dsp.global("quickseek:toggle")) -- ~/Apps/quickseek
-- ~/Apps/quickdesk: виджеты поверх окон. Без виджетов демон не висит (quitWhenEmpty) — тогда клавиша
-- запускает его сразу в редакторе, где можно добавить виджет
hl.bind(
	mainMod .. " + W",
	hl.dsp.exec_cmd(
		"qs -p ~/Apps/quickdesk ipc call quickdesk toggle || QUICKDESK_OPEN=edit uwsm app -s b -- qs -p ~/Apps/quickdesk -n"
	)
)
hl.bind(mainMod .. " + ESCAPE", hl.dsp.exec_cmd(session))
hl.bind(mainMod .. " + SHIFT + B", hl.dsp.exec_cmd(browser))
hl.bind(mainMod .. " + F", hl.dsp.window.fullscreen({ mode = "fullscreen", action = "toggle" }))

-- Общий лейаут для всех воркспейсов; reload возвращает dwindle из looknfeel.lua.
hl.bind(mainMod .. " + SHIFT + L", function()
	local layouts = { "dwindle", "master", "scrolling", "monocle" }
	local current = hl.get_config("general.layout")
	local next_layout = layouts[1]
	for i, layout in ipairs(layouts) do
		if layout == current then
			next_layout = layouts[i % #layouts + 1]
			break
		end
	end
	hl.config({ general = { layout = next_layout } })
end, { description = "Cycle window layouts on all workspaces" })

-- bind = CTRL, Space, exec, kando --trigger menu1

-- Фокус / перенос окна стрелками: внутри монитора, у края — на соседний (см. monitornav.lua)
local nav = require("monitornav")
for _, dir in ipairs({ "left", "right", "up", "down" }) do
	hl.bind(mainMod .. " + " .. dir, function()
		nav.focus(dir)
	end)
	hl.bind(mainMod .. " + SHIFT + " .. dir, function()
		nav.move(dir)
	end)
end

-- hl.bind("SUPER + Tab", function() hl.plugin.hyprtasking.toggle("all") end)
hl.bind("SUPER + TAB", plugin_action("hymission", "toggle"))
hl.bind("CTRL + TAB", plugin_action("hymission", "toggle", "onlycurrentworkspace"))

hl.bind("SHIFT + CTRL + M", hl.dsp.pass({ window = "class:vesktop" }))
hl.bind("SHIFT + CTRL + M", hl.dsp.pass({ window = "class:discord" }))

-- Крышка: усыпляет logind (HandleLidSwitch=suspend), блокирует hypridle (before_sleep_cmd).
-- Свой suspend здесь давал второй сон наперегонки с logind и hyprlock в обход общего пути.
hl.bind("switch:off:Lid Switch", hl.dsp.dpms({ action = "on" }))
hl.bind(mainMod .. " + SHIFT + S", hl.dsp.window.move({ workspace = "special:magic" })):remove()

--Screenshots
-- Сделать скриншот всего экрана и сразу открыть в Swappy
-- hl.bind("Print", hl.dsp.exec_cmd(screenshot))
--hl.bind(mainMod .. " + SHIFT + S", hl.dsp.exec_cmd('wayfreeze & PID=$!; sleep 0.1; grim -g "$(slurp)" - | wl-copy'))
hl.bind(mainMod .. " + O", hl.dsp.exec_cmd("~/.config/binc/ocr"))

hl.bind("SUPER + SHIFT + s", plugin_action("hyprcapture", "open"))

hl.bind("Print", plugin_action("hyprcapture", "open_editor", "fullscreen"))

--буфер обмена
hl.bind(mainMod .. " + V", hl.dsp.exec_cmd(bufferman))

--control center
hl.bind(mainMod .. " + SHIFT + A", hl.dsp.exec_cmd(controlCenter))

-- Scroll through existing workspaces with mainMod + scroll
hl.bind(mainMod .. " + mouse_down", hl.dsp.focus({ workspace = "e+1" }))
hl.bind(mainMod .. " + mouse_up", hl.dsp.focus({ workspace = "e-1" }))

-- Move/resize windows with mainMod + LMB/RMB and dragging
hl.bind(mainMod .. " + mouse:272", hl.dsp.window.drag())
hl.bind(mainMod .. " + mouse:273", hl.dsp.window.resize())

-- Laptop multimedia keys for volume and LCD brightness
hl.bind(
	"XF86AudioRaiseVolume",
	hl.dsp.exec_cmd("wpctl set-volume -l 1 @DEFAULT_AUDIO_SINK@ 5%+"),
	{ locked = true, repeating = true }
)
hl.bind(
	"XF86AudioLowerVolume",
	hl.dsp.exec_cmd("wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%-"),
	{ locked = true, repeating = true }
)
hl.bind(
	"XF86AudioMute",
	hl.dsp.exec_cmd("wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle"),
	{ locked = true, repeating = true }
)
hl.bind(
	"XF86AudioMicMute",
	hl.dsp.exec_cmd("wpctl set-mute @DEFAULT_AUDIO_SOURCE@ toggle"),
	{ locked = true, repeating = true }
)
hl.bind("XF86MonBrightnessUp", hl.dsp.exec_cmd("brightnessctl -e4 -n2 set 5%+"), { locked = true, repeating = true })
hl.bind("XF86MonBrightnessDown", hl.dsp.exec_cmd("brightnessctl -e4 -n2 set 5%-"), { locked = true, repeating = true })
hl.bind(mainMod .. " + T", function()
	require("touchpad").toggle()
end, { locked = true })
hl.bind(mainMod .. " + N", hl.dsp.exec_cmd("~/.config/binc/nightlight"))

-- Requires playerctl
hl.bind("XF86AudioNext", hl.dsp.exec_cmd("playerctl next"), { locked = true }):remove()
hl.bind("XF86AudioPause", hl.dsp.exec_cmd("playerctl play-pause"), { locked = true }):remove()
hl.bind("XF86AudioPlay", hl.dsp.exec_cmd("playerctl play-pause"), { locked = true }):remove()
hl.bind("XF86AudioPrev", hl.dsp.exec_cmd("playerctl previous"), { locked = true }):remove()

--переключение треков
hl.bind(mainMod .. " + SHIFT + code:60", hl.dsp.exec_cmd("playerctl next"))
hl.bind(mainMod .. " + SHIFT + code:59", hl.dsp.exec_cmd("playerctl previous"))
hl.bind(mainMod .. " + SHIFT + code:61", hl.dsp.exec_cmd("playerctl play-pause"))
