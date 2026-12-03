---@module 'hl'

--################
--## AUTOSTART ###
--################

-- Сессия запускается через uwsm: окружение — в ~/.config/uwsm/env*, uwsm сам передаёт его
-- в systemd/D-Bus. Демоны запускаем через `uwsm app -s b --`: каждый в своём юните в
-- background.slice (видно в `systemctl --user status`, логи в journalctl).
local function daemon(cmd)
	hl.exec_cmd("uwsm app -s b -- " .. cmd)
end

hl.on("hyprland.start", function()
	hl.exec_cmd("~/.config/binc/lock") -- первым: сессия стартует заблокированной (autologin)
	hl.exec_cmd("~/.config/binc/portals-restart") -- иначе порталы могут остаться от «пустого» окружения
	os.execute("~/.config/binc/glass sync") -- до waybar/swaync: их стили импортируют ~/.cache/glass/*
	daemon("hypridle")
	daemon("awww-daemon") -- сам восстанавливает последние обои
	-- Один экземпляр: ручной запуск и D-Bus-активация используют один штатный юнит.
	hl.exec_cmd("systemctl --user start swaync.service")
	daemon("hyprsunset") -- ночной режим, только вручную (Super+N)
	-- polkit: один агент на сессию, обслуживает и KDE-приложения (btrfs-assistant). Бинарник не в PATH,
	-- поэтому через юнит пакета (start, не enable).
	hl.exec_cmd("systemctl --user start hyprpolkitagent.service")
	daemon("clipse -listen")
	daemon("qs -p ~/Apps/quickseek -n") -- quickseek (Super+Alt+Space), окно создаётся только при открытии
	daemon("qs -p ~/Apps/quickdesk -n") -- quickdesk: виджеты под окнами (Super+W — поверх); занятые мониторы — lua/quickdesk.lua
	hl.exec_cmd("~/.config/waybar/scripts/launch.sh --force")
	hl.exec_cmd("hyprpm reload")
end)

-- Waybar: бар под ширину каждого монитора (полный/средний/компактный). Скрипт сам
-- пропускает события, после которых конфиг не меняется.
for _, event in ipairs({ "monitor.added", "monitor.removed", "monitor.layout_changed" }) do
	hl.on(event, function()
		hl.exec_cmd("~/.config/waybar/scripts/launch.sh")
	end)
end

-- Демоны Quickshell: при смене мониторов Qt изредка падает с ошибкой протокола Wayland (так умер quickseek),
-- а quickdesk сам выходит, когда на текущем наборе мониторов нет виджетов. `-n` — запущенный не трогаем.
for _, event in ipairs({ "monitor.added", "monitor.removed" }) do
	hl.on(event, function()
		hl.exec_cmd("sleep 3 && uwsm app -s b -- qs -p ~/Apps/quickseek -n")
		hl.exec_cmd("sleep 3 && uwsm app -s b -- qs -p ~/Apps/quickdesk -n")
	end)
end

-- Обои: новый или повёрнутый монитор получает свой кадр (портретным — обрезка от walls).
-- Пауза — awww-daemon должен успеть создать поверхность на новом выходе.
for _, event in ipairs({ "monitor.added", "monitor.layout_changed" }) do
	hl.on(event, function()
		hl.exec_cmd("sleep 1 && ~/.config/binc/walls outputs")
	end)
end
