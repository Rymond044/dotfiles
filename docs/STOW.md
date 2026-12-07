# Как устроены dotfiles и как ими пользоваться

## Идея в двух словах

Версионируемые конфиги лежат в `~/dotfiles` (это git-репо). В домашней папке вместо настоящих
файлов — **симлинки** в репо. Их расставляет [GNU stow](https://www.gnu.org/software/stow/).
Правишь `~/.config/hypr/...` как раньше, а на самом деле меняется файл в `~/dotfiles`, и
`git status` сразу это видит.

```
~/.config/hypr  ->  ~/dotfiles/hypr/.config/hypr
~/.zshrc        ->  ~/dotfiles/zsh/.zshrc
```

## Структура репо

```
~/dotfiles/
├── hypr/            ← stow-пакет: внутри повторяется путь от $HOME
│   └── .config/hypr/...
├── zsh/
│   ├── .zshrc
│   └── .config/starship.toml
├── …                ← остальные пакеты (см. `./dot list`)
├── system/          ← НЕ stow: копии файлов из /etc (ставятся копированием)
│   └── etc/...
├── packages/        ← scopes.json + системные списки pacman/AUR/units
├── hardware/        ← выбираемые аппаратные настройки
├── install/         ← установщик, шаблоны и закреплённые проекты
├── docs/            ← эта документация
├── dot              ← скрипт-обёртка для всех операций
└── bootstrap.sh     ← развернуть всё на чистой системе
```

**Пакет** — папка верхнего уровня. Всё внутри неё раскладывается в `$HOME` с теми же путями:
`waybar/.config/waybar/style.css` → `~/.config/waybar/style.css`.

Пакеты: `binc btop cc clipse fastfetch fontconfig ghostty git gtk hypr kitty nvim nwg-displays
qt session swaync wallust waybar waypaper yazi zsh`.

- `gtk` — gtk-3.0/4.0, `.gtkrc-2.0`, nwg-look, xsettingsd
- `qt` — qt5ct, qt6ct, Kvantum (сейчас не используются: Qt на `QT_QPA_PLATFORMTHEME=kde`, палитру в
  `~/.config/kdeglobals` пишет `binc/theme`)
- `session` — mimeapps.list, chromium/electron-flags, user-dirs, MControlCenter.conf, systemd/user,
  uwsm/env* (окружение сессии), ~/.local/share/dbus-1/services (перекрытие активации Nautilus)
- `binc` — скрипты в `~/.config/binc` (путь оставлен прежним, на него ссылаются конфиги) + `arch_logo.txt`

## «Свёрнутые» папки (tree folding)

Если папки в `$HOME` ещё нет, stow делает ссылкой **всю папку** (`~/.config/hypr` →
репо). Если папка уже есть, stow создаёт её и ставит ссылки на отдельные файлы.

Свёрнутая папка удобна: всё, что приложение создаст в ней (новые файлы, сгенерированный
`hyprlock.conf`), физически окажется в репо, а лишнее отсекает `.gitignore`.

Исключение — `clipse`: в `~/.config/clipse` лежит история буфера обмена, поэтому папка
настоящая и в ней ссылки только на `config.json` и `custom_theme.json`.

## Повседневное использование

```sh
cd ~/dotfiles
git status               # что поменялось в конфигах
git add -p && git commit # закоммитить
git push
```

Редактировать можно как угодно: через `~/.config/...` или прямо в `~/dotfiles/...`, это одни и те же файлы.

### Скрипт `dot`

```sh
./dot list               # список пакетов
./dot link               # расставить ссылки всех пакетов (stow --restow)
./dot link hypr waybar   # только этих
./dot unlink yazi        # убрать ссылки пакета (файлы в репо остаются)
./dot check              # проверить, что все ссылки на месте
./dot adopt session      # забрать в репо файл, который приложение заменило (см. ниже)
```

Удобно сделать алиас: `alias dot=~/dotfiles/dot`.

`link` использует те же исключения локальных/генерируемых файлов, что и установщик,
и создаёт ссылки без сворачивания каталогов. В частности, существующие
`~/.config/hypr/monitors.lua` и `monitors.conf` сохраняются; внутренний
`plugins/lua/monitors.lua` подключается как обычный обязательный модуль.

### Добавить новый конфиг под учёт

Например, `~/.config/mpv`:

```sh
mkdir -p ~/dotfiles/mpv/.config
mv ~/.config/mpv ~/dotfiles/mpv/.config/
cd ~/dotfiles && ./dot link mpv     # то же самое: stow -t ~ mpv
git add mpv && git commit -m "mpv: add config"
```

Одиночный файл в существующий пакет:

```sh
mv ~/.config/foo.conf ~/dotfiles/session/.config/
./dot link session
```

### Убрать конфиг из-под учёта

```sh
./dot unlink yazi                          # ссылки пропали
cp -r ~/dotfiles/yazi/.config/yazi ~/.config/  # вернуть настоящую папку
git rm -r yazi
```

### Когда приложение «ломает» ссылку

Некоторые программы сохраняют настройки так: пишут временный файл и переименовывают его
поверх старого. Симлинк при этом заменяется обычным файлом, и изменения перестают попадать
в репо. Обычно так ведут себя Qt/GLib-приложения с одиночными файлами: `MControlCenter.conf`,
`mimeapps.list`, `user-dirs.dirs`. Внутри свёрнутых папок проблемы нет.

```sh
./dot check            # покажет REPLACED ~/.config/mimeapps.list
./dot adopt session    # stow --adopt: файл переезжает в репо, ссылка восстанавливается
git diff               # посмотреть, что поменялось; лишнее откатить git checkout -- <файл>
```

### Голый stow (что делает `dot` внутри)

```sh
stow -d ~/dotfiles -t ~ hypr          # создать ссылки
stow -d ~/dotfiles -t ~ -R hypr       # пересоздать (после добавления файлов)
stow -d ~/dotfiles -t ~ -D hypr       # удалить ссылки
stow -d ~/dotfiles -t ~ -n -v hypr    # dry-run: показать, что будет сделано
stow -d ~/dotfiles -t ~ --adopt hypr  # конфликтующие файлы из ~ забрать в репо
```

Если stow пишет `existing target is not owned by stow` — в `$HOME` уже лежит настоящий
файл. Либо убрать его в сторону, либо `--adopt` (тогда содержимое репо заменится файлом из `$HOME`, проверь `git diff`).

## Системные файлы (`system/`)

Файлы из `/etc` **копируются**, а не линкуются: initramfs (mkinitcpio), udev и systemd
читают их до того, как доступен `/home`, и ждут файлы, принадлежащие root.

В `system/` — общие настройки. Профили Wi-Fi/MSI EC/NVMe/сканера/Xbox перенесены
в `hardware/` и применяются только при соответствующем выборе в установщике.
GRUB/initramfs дополняются с сохранением текущих параметров; полные старые снимки
лежат в `hardware/msi/reference/`. Детали — [INSTALL.md](INSTALL.md).

```sh
./dot sys diff           # чем /etc отличается от репо
./dot sys install        # показать diff → спросить → sudo install; затем предложит
                         # grub-mkconfig / mkinitcpio -P / udevadm reload / daemon-reload
./dot sys pull           # правил /etc руками → забрать изменения в репо
./dot sys add /etc/sysctl.d/99-foo.conf   # поставить новый файл на учёт
```

Перед `sys install` с изменениями grub/mkinitcpio сделай снапшот snapper.

## Списки пакетов

```sh
./dot pkgs save      # аудит неизвестных пакетов; назначения scope сохраняются
./dot pkgs diff      # неизвестные явно установленные пакеты
./dot pkgs install   # выбор пакетов по scopes (без установки конфигов)
./dot pkgs export    # списки общей базы из packages/scopes.json
```

## Новая машина

Для отдельных компонентов доступна автономная установка; полный рабочий стол Arch
выбирается отдельно. Требуется Python 3.11+:

```sh
git clone --recurse-submodules https://github.com/Rymond044/dotfiles.git ~/dotfiles
~/dotfiles/dot install kitty nvim zsh --plan
~/dotfiles/dot install kitty nvim zsh
# Полное окружение Arch с разделением system/user/hardware:
~/dotfiles/bootstrap.sh --desktop
```

Автономная установка компонентов создаёт копии конфигов со статической темой;
для их обновления нужно повторить установку. `dot link` по-прежнему создаёт ссылки
на исходные конфиги рабочего стола, а `dot check` проверяет именно ссылки.

User-программы выбираются чекбоксами. По умолчанию отмечены Telegram, Discord, KeePassXC
и qBittorrent. Аппаратные опции выбираются отдельно. Невыбранные приложения не удаляются.
Конфиги личных программ ставятся только при их выборе; локальные секреты сохраняются.
Свои приложения, плагины и Oh My Zsh устанавливаются автоматически; плагины заканчивают
настройку при следующем графическом входе.

`./dot plan` показывает чистую базу без изменений. Все варианты выбора, устройство
каталога, бэкапы и проверки описаны в [INSTALL.md](INSTALL.md).

## Что не в репо

- `~/.zshenv`: там секреты (API-ключи).
- `hypr/hyprlock.conf`: собирает `~/.config/binc/lock` при каждой блокировке из шаблона wallust
  (`wallust/templates/hyprlock.conf.j2` → `~/.cache/wallust/hyprlock.conf`) под текущие мониторы.
- `~/.cache/wallust/*`: тоже генерирует wallust.
- `binc/myvpn`.
- `CLAUDE.md`: рабочий трекер (в `.gitignore`, лежит рядом локально).

## Сабмодуль

`hypr/.config/hypr/plugins` — Lua split-monitor-workspaces (SMW). Версия закреплена
сабмодулем; bootstrap восстанавливает её автоматически. Сборка и hyprpm не нужны.

Из корня `~/dotfiles`:

```sh
./dot smw status          # текущая и закреплённая версии, без сети
./dot smw restore         # восстановить закреплённую версию, в том числе после клонирования
./dot smw update --check  # скачать и проверить обновление, не меняя Lua-файлы
./dot smw update          # обновить под установленный Hyprland
```

`update` определяет установленную версию через `Hyprland --version` и берёт только
соответствующую ветку, например `release/0.57.x` для 0.57.2. Для другой целевой версии:
`./dot smw update --hyprland 0.57.2`. Если подходящей ветки нет, команда завершится
ошибкой, без перехода на `main`. Перед переключением проверяются синтаксис всех Lua-файлов
через `luac -p` и продолжение текущей истории Git. Это не доказывает совместимость Lua API
или правильность поведения в сессии. `--check` обновляет только Git-объекты/FETCH_HEAD.

Локальные правки и незаписанное переключение сабмодуля блокируют обновление;
`restore` также сохраняет локальные правки, отказываясь их перезаписывать.
Закреплённая версия берётся из индекса dotfiles (после `git add` — уже новая).
Команды не добавляют изменения в индекс, не создают коммиты и не перезагружают Hyprland.

`restore` и применённый `update` также добавляют отсутствующие ссылки на Lua-файлы
SMW в `~/.config/hypr/plugins`. Это работает и после появления новых модулей в
сабмодуле, отдельно от локальных настроек экранов. Чужие файлы и ссылки вызывают
ошибку и сохраняются. `update --check` ссылки не создаёт. `status` показывает
недостающие ссылки, а `./dot check hypr` проверяет обязательные файлы SMW и их ссылки.

Если старая установка сообщает `module 'plugins.lua.monitors' not found`:

```sh
cd ~/dotfiles
./dot smw restore
./dot check hypr
hyprctl reload
hyprctl configerrors
```

После обновления вручную примените конфиг (`hyprctl reload`, когда готовы) и проверьте
переключение/перенос окон на каждом мониторе, Waybar и переподключение экрана.
Пока новая версия не добавлена в индекс, откат: `./dot smw restore`, затем ручной reload.
После проверки сохраните новую версию обычным коммитом сабмодуля в dotfiles:

```sh
git diff --submodule=log -- hypr/.config/hypr/plugins
git add hypr/.config/hypr/plugins
git commit -m "Update split-monitor-workspaces for Hyprland 0.57"
```

На другой машине обычный `./dot smw restore` восстановит именно записанный коммит,
без выбора самой свежей версии из сети.
