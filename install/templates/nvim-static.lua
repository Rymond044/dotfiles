-- Автономная установка: фиксированная тема без Wallust и переменных окружения машины.
local plugins = {
  { "RedsXDD/neopywal.nvim", enabled = false },
  { "LazyVim/LazyVim", opts = { colorscheme = "tokyonight" } },
  { "nvim-lualine/lualine.nvim", opts = { options = { theme = "auto" } } },
}

if vim.g.dotfiles_component_setup then
  -- Во время короткого headless-прогона не начинаем фоновые установки языковых
  -- инструментов и парсеров: они продолжатся при обычном запуске редактора.
  table.insert(plugins, {
    "mason-org/mason.nvim",
    config = function(_, opts) require("mason").setup(opts) end,
  })
  table.insert(plugins, { "neovim/nvim-lspconfig", config = function() end })
  table.insert(plugins, { "nvim-treesitter/nvim-treesitter", config = function() end })
end

return plugins
