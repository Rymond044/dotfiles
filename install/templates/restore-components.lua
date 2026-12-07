-- Lazy может завершить Neovim с кодом 0 даже после ошибки скачивания/сборки плагина.
require("lazy").restore({ wait = true, show = false })
local issues = {}
local config = require("lazy.core.config")
local lock = vim.json.decode(table.concat(vim.fn.readfile(config.options.lockfile), "\n"))
for name, plugin in pairs(config.plugins) do
  for _, task in ipairs(plugin._.tasks or {}) do
    if task:has_errors() then
      table.insert(issues, name .. ": " .. task.name .. " failed")
    end
  end
  if not plugin.virtual and not (vim.uv or vim.loop).fs_stat(plugin.dir) then
    table.insert(issues, name .. ": plugin directory is missing")
  elseif lock[name] and not plugin._.is_local then
    local head = vim.fn.system({ "git", "-C", plugin.dir, "rev-parse", "HEAD" }):gsub("%s+$", "")
    if vim.v.shell_error ~= 0 or head ~= lock[name].commit then
      table.insert(issues, name .. ": checkout does not match lazy-lock.json")
    end
  end
end
if #issues > 0 then
  vim.api.nvim_err_writeln(table.concat(issues, "\n"))
  vim.cmd("cquit 1")
end
