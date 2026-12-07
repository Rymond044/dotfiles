"""Независимая установка пользовательских компонентов; план не требует сети."""
from __future__ import annotations

import hashlib
import gzip
import json
import os
from pathlib import Path
import platform
import pwd
import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import urllib.error
import urllib.request
import zipfile

from installer import Installer, ROOT, confirm, run


def catalog():
    return json.loads((ROOT / 'install/components.json').read_text())


def detect_manager(release=None):
    if release is None:
        release = {}
        for line in Path('/etc/os-release').read_text().splitlines():
            if '=' in line and not line.startswith('#'):
                key, value = line.split('=', 1)
                release[key] = shlex.split(value)[0] if value else ''
    ids = {release.get('ID', ''), *release.get('ID_LIKE', '').split()}
    for manager, family in [('pacman', {'arch', 'manjaro'}), ('apt', {'debian', 'ubuntu'}),
                            ('dnf', {'fedora', 'rhel', 'centos'}), ('zypper', {'opensuse', 'opensuse-leap', 'opensuse-tumbleweed', 'suse', 'sles'})]:
        if ids & family:
            return manager
    raise RuntimeError('Unsupported distribution. Configs can still be linked with ./dot link kitty nvim zsh; install dependencies manually.')


def package_commands(manager, packages):
    if not packages:
        return []
    if manager == 'apt':
        return [['sudo', 'apt-get', 'update'], ['sudo', 'apt-get', 'install', '--no-install-recommends', *packages]]
    if manager == 'pacman':
        return [['sudo', 'pacman', '-Syu', '--needed', *packages]]
    if manager == 'dnf':
        return [['sudo', 'dnf', 'install', *packages]]
    if manager == 'zypper':
        return [['sudo', 'zypper', 'refresh'], ['sudo', 'zypper', 'install', *packages]]
    raise ValueError(f'Unsupported package manager: {manager}')


def make_plan(selected, manager=None):
    data = catalog()
    selected = sorted(set(selected))
    unknown = set(selected) - data['components'].keys()
    if unknown or not selected:
        raise ValueError('Select components: kitty, nvim, zsh. Unknown: ' + ', '.join(sorted(unknown)))
    manager = manager or detect_manager()
    packages = set(data['base'][manager])
    upstream = []
    for name in selected:
        item = data['components'][name]
        packages.update(item['packages'][manager])
        if 'minimum' in item:
            upstream.append(f'{name}: official stable GitHub release if installed version < {item["minimum"]}')
        if 'node_minimum' in item:
            upstream.append(f'Node.js: official LTS release from nodejs.org if installed version < {item["node_minimum"]}')
        for tool in item.get('fallback_tools', {}).get(manager, []):
            minimum = item.get('tool_minimums', {}).get(tool)
            condition = f'version < {minimum} or command is missing' if minimum else 'command is missing'
            upstream.append(f'{tool}: official stable GitHub release if {condition}')
    upstream.append('CaskaydiaMono Nerd Font: official nerd-fonts release if font is missing')
    return dict(mode='components', components=selected, manager=manager, packages=sorted(packages),
                commands=package_commands(manager, sorted(packages)), upstream=upstream,
                shell_projects=json.loads((ROOT / 'install/projects.json').read_text())['shell'] if 'zsh' in selected else [],
                config_mode='copies, with backups; repeat install to update',
                theme='static', env_files=False, system_files=[], units=[],
                login_shell='ask before chsh' if 'zsh' in selected else 'preserve',
                note='No downloads during --plan. Release assets and versions are printed before installation.')


def version_tuple(text):
    match = re.search(r'(\d+)\.(\d+)(?:\.(\d+))?', text)
    return tuple(int(part or 0) for part in match.groups()) if match else (0, 0, 0)


def compatible(command, minimum):
    binary = shutil.which(command)
    if not binary:
        return False
    result = subprocess.run([binary, '--version'], text=True, capture_output=True)
    return result.returncode == 0 and version_tuple(result.stdout) >= version_tuple(minimum)


def render_kitty(zsh=False):
    text = (ROOT / 'kitty/.config/kitty/kitty.conf').read_text()
    # Без выбора Zsh Kitty использует оболочку учётной записи по умолчанию.
    text = re.sub(r'^shell .*\n', 'shell zsh\n' if zsh else '', text, flags=re.M)
    text = text.replace('include ~/.cache/wallust/kitty.conf', 'include skwd-theme.conf')
    # Современный Kitty принимает полное имя опции; основной конфиг здесь не меняем.
    return re.sub(r'^single_window_margin\s', 'single_window_margin_width ', text, flags=re.M)


def render_zsh():
    text = (ROOT / 'zsh/.zshrc').read_text()
    text = text.replace('export EDITOR="nvim"', 'if command -v nvim >/dev/null 2>&1; then\n    export EDITOR="nvim"\nfi')
    # Эти явно помеченные блоки принадлежат только полной установке рабочего стола.
    return re.sub(r'^# BEGIN_DESKTOP_ONLY\n.*?^# END_DESKTOP_ONLY\n', '', text, flags=re.M | re.S)


def request_json(url):
    request = urllib.request.Request(url, headers={'User-Agent': 'dotfiles-component-installer', 'Accept': 'application/vnd.github+json'})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def download(url, destination, digest=None):
    print(f'Download: {url}', flush=True)
    request = urllib.request.Request(url, headers={'User-Agent': 'dotfiles-component-installer'})
    with urllib.request.urlopen(request, timeout=60) as response, destination.open('wb') as output:
        shutil.copyfileobj(response, output)
    if digest and digest.startswith('sha256:'):
        with destination.open('rb') as stream:
            actual = hashlib.file_digest(stream, 'sha256').hexdigest()
        if actual != digest.split(':', 1)[1]:
            raise RuntimeError(f'Checksum mismatch: {url}')


def unpack_tar(archive, target):
    """Python 3.11: проверяем пути и ссылки до извлечения всех файлов."""
    target = target.resolve()
    with tarfile.open(archive) as source:
        members = source.getmembers()
        for item in members:
            path = (target / item.name).resolve()
            if not path.is_relative_to(target) or item.isdev() or item.isfifo():
                raise RuntimeError(f'Unsafe archive member: {item.name}')
            if item.issym() or item.islnk():
                link = (path.parent if item.issym() else target) / item.linkname
                if not link.resolve().is_relative_to(target):
                    raise RuntimeError(f'Unsafe archive link: {item.name}')
        # Фильтр data доступен не во всех поддерживаемых Python 3.11.
        if hasattr(tarfile, 'data_filter'):
            source.extractall(target, filter='data')
        else:
            if any(item.issym() or item.islnk() for item in members):
                raise RuntimeError('Update Python to a supported patch release with tarfile.data_filter before extracting links.')
            source.extractall(target)


class ComponentInstaller:
    def __init__(self, plan, home=None):
        self.plan = plan
        self.files = Installer({'repo': [], 'aur': []}, home=home)
        self.home = self.files.home
        self.bin = self.home / '.local/bin'
        self.releases = []

    def release(self, name):
        repos = {'nvim': 'neovim/neovim', 'kitty': 'kovidgoyal/kitty',
                 'starship': 'starship/starship', 'eza': 'eza-community/eza',
                 'tree-sitter': 'tree-sitter/tree-sitter',
                 'font': 'ryanoasis/nerd-fonts'}
        repo = repos[name]
        try:
            release = request_json(f'https://api.github.com/repos/{repo}/releases/latest')
        except urllib.error.HTTPError as error:
            if error.code not in (403, 429):
                raise
            # Публичный redirect не использует лимит GitHub API и не требует токенов.
            request = urllib.request.Request(f'https://github.com/{repo}/releases/latest', method='HEAD', headers={'User-Agent': 'dotfiles-component-installer'})
            with urllib.request.urlopen(request, timeout=60) as response:
                tag_url = response.geturl()
            prefix = f'https://github.com/{repo}/releases/tag/'
            if not tag_url.startswith(prefix):
                raise RuntimeError(f'Cannot resolve the official stable release: {tag_url}')
            release = {'tag_name': tag_url[len(prefix):], 'assets': None}
            print('GitHub API limit reached; using the official release redirect.', flush=True)
        arch = {'x86_64': 'x86_64', 'amd64': 'x86_64', 'aarch64': 'aarch64', 'arm64': 'aarch64'}.get(platform.machine().lower())
        if not arch:
            raise RuntimeError('Official binary installation supports x86_64 and aarch64 only.')
        tag = release['tag_name']
        assets = {
            'nvim': f'nvim-linux-{"arm64" if arch == "aarch64" else arch}.tar.gz',
            'kitty': f'kitty-{tag.lstrip("v")}-{arch}.txz',
            'starship': f'starship-{arch}-unknown-linux-musl.tar.gz',
            'eza': f'eza_{arch}-unknown-linux-gnu.tar.gz',
            'tree-sitter': f'tree-sitter-linux-{"arm64" if arch == "aarch64" else "x64"}.gz',
            'font': 'CascadiaMono.zip',
        }
        asset = ({'name': assets[name], 'browser_download_url': f'https://github.com/{repo}/releases/download/{tag}/{assets[name]}'}
                 if release['assets'] is None else next((item for item in release['assets'] if item['name'] == assets[name]), None))
        if asset is None:
            raise RuntimeError(f'No official {name} binary for {arch}: {assets[name]}')
        print(f'Official release: {name} {tag}: {asset["browser_download_url"]}', flush=True)
        return release, asset

    def install_release(self, name):
        release, asset = self.release(name)
        if not confirm(f'Install {name} {release["tag_name"]} from the URL above into your home directory?'):
            raise RuntimeError(f'{name} installation declined; rerun after installing a compatible version.')
        with tempfile.TemporaryDirectory(prefix='dotfiles-release-') as temp:
            archive = Path(temp) / asset['name']
            download(asset['browser_download_url'], archive, asset.get('digest'))
            content = Path(temp) / 'content'
            content.mkdir()
            if name == 'tree-sitter':
                with gzip.open(archive, 'rb') as source, (content / name).open('wb') as output:
                    shutil.copyfileobj(source, output)
                (content / name).chmod(0o755)
            else:
                unpack_tar(archive, content)
            destination = self.home / '.local/share/dotfiles/apps' / name / release['tag_name']
            self.files.local_parents(destination)
            if not destination.exists():
                destination.parent.mkdir(parents=True, exist_ok=True)
                # Перенос в той же файловой системе, без частичной целевой установки.
                with tempfile.TemporaryDirectory(dir=destination.parent, prefix='.install-') as staging:
                    tree = Path(staging) / 'tree'
                    shutil.copytree(content, tree, symlinks=True)
                    tree.rename(destination)
            if name == 'nvim':
                binary = next(destination.glob('nvim-linux-*/bin/nvim'))
            elif name == 'kitty':
                binary = destination / 'bin/kitty'
            else:
                binary = next(destination.rglob(name))
            self.files.link(binary, self.bin / name)
            if name == 'kitty':
                self.files.link(binary.with_name('kitten'), self.bin / 'kitten')
                # Путь абсолютный: launcher не зависит от PATH графической сессии.
                entry = f'[Desktop Entry]\nType=Application\nName=Kitty\nExec="{self.bin / "kitty"}"\nIcon=utilities-terminal\nTerminal=false\nCategories=System;TerminalEmulator;\n'
                self.files.write(self.home / '.local/share/applications/kitty.desktop', entry.encode())
        self.releases.append({'name': name, 'version': release['tag_name'], 'url': asset['browser_download_url']})

    def font(self):
        result = subprocess.run(['fc-list', ':family=CaskaydiaMono Nerd Font'], text=True, capture_output=True, check=True)
        if result.stdout.strip():
            return
        release, asset = self.release('font')
        if not confirm(f'Install CaskaydiaMono Nerd Font {release["tag_name"]} from the URL above?'):
            raise RuntimeError('Font installation declined; rerun after installing CaskaydiaMono Nerd Font.')
        with tempfile.TemporaryDirectory(prefix='dotfiles-font-') as temp:
            archive = Path(temp) / 'font.zip'
            download(asset['browser_download_url'], archive, asset.get('digest'))
            destination = self.home / '.local/share/fonts/dotfiles-caskaydia'
            with zipfile.ZipFile(archive) as source:
                for item in source.infolist():
                    name = Path(item.filename).name
                    if name.endswith(('.ttf', '.otf')) or 'LICENSE' in name.upper() or name.upper().startswith('OFL'):
                        self.files.write(destination / name, source.read(item))
        run(['fc-cache', '-f', self.home / '.local/share/fonts'])

    def node(self):
        minimum = catalog()['components']['nvim']['node_minimum']
        if compatible('node', minimum):
            return
        arch = {'x86_64': 'x64', 'amd64': 'x64', 'aarch64': 'arm64', 'arm64': 'arm64'}.get(platform.machine().lower())
        if not arch:
            raise RuntimeError('Official Node.js binaries support x86_64 and aarch64 only in this installer.')
        releases = request_json('https://nodejs.org/dist/index.json')
        release = next(item for item in releases if item['lts'] and f'linux-{arch}' in item['files'] and version_tuple(item['version']) >= version_tuple(minimum))
        tag = release['version']
        name = f'node-{tag}-linux-{arch}'
        url = f'https://nodejs.org/dist/{tag}/{name}.tar.xz'
        print(f'Official Node.js LTS: {tag}: {url}', flush=True)
        if not confirm('Install this Node.js LTS release into your home directory?'):
            raise RuntimeError('Node.js installation declined; install a compatible Node.js and rerun.')
        with tempfile.TemporaryDirectory(prefix='dotfiles-node-') as temp:
            checksums = Path(temp) / 'SHASUMS256.txt'
            download(f'https://nodejs.org/dist/{tag}/SHASUMS256.txt', checksums)
            digest = next(line.split()[0] for line in checksums.read_text().splitlines() if line.split()[-1] == f'{name}.tar.xz')
            archive = Path(temp) / 'node.tar.xz'
            download(url, archive, 'sha256:' + digest)
            content = Path(temp) / 'content'
            content.mkdir()
            unpack_tar(archive, content)
            destination = self.home / '.local/share/dotfiles/apps/node' / tag
            self.files.local_parents(destination)
            if not destination.exists():
                destination.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=destination.parent, prefix='.install-') as staging:
                    tree = Path(staging) / 'tree'
                    shutil.copytree(content / name, tree, symlinks=True)
                    tree.rename(destination)
            for command in ('node', 'npm', 'npx'):
                self.files.link(destination / 'bin' / command, self.bin / command)
        if not compatible('node', minimum):
            raise RuntimeError('Node.js is still incompatible after binary installation.')
        self.releases.append({'name': 'node', 'version': tag, 'url': url})

    def configs(self):
        selected = self.plan['components']
        if 'kitty' in selected:
            self.files.write(self.home / '.config/kitty/kitty.conf', render_kitty('zsh' in selected).encode())
            self.files.write(self.home / '.config/kitty/skwd-theme.conf', (ROOT / 'kitty/.config/kitty/skwd-theme.conf').read_bytes())
        if 'zsh' in selected:
            self.files.write(self.home / '.zshrc', render_zsh().encode())
            self.files.write(self.home / '.config/starship.toml', (ROOT / 'zsh/.config/starship.toml').read_bytes())
        if 'nvim' in selected:
            for source in sorted((ROOT / 'nvim/.config/nvim').rglob('*')):
                if source.is_file():
                    relative = source.relative_to(ROOT / 'nvim')
                    content = source.read_bytes()
                    if relative.as_posix().endswith('/lua/plugins/neopywal.lua'):
                        content = (ROOT / 'install/templates/nvim-static.lua').read_bytes()
                    elif source.name == 'lazy-lock.json':
                        # Lazy удаляет отключённую динамическую тему из lock-файла.
                        # Сразу пишем тот же формат, чтобы повторный запуск не создавал бэкап.
                        lock = json.loads(content)
                        lock.pop('neopywal', None)
                        lines = [f'  {json.dumps(name)}: {{ {json.dumps(lock[name], sort_keys=True)[1:-1]} }}' for name in sorted(lock)]
                        content = ('{\n' + ',\n'.join(lines) + '\n}\n').encode()
                    self.files.write(self.home / relative, content)

    def shell_projects(self):
        for item in self.plan['shell_projects']:
            destination = self.home / '.oh-my-zsh'
            if item['name'] != 'oh-my-zsh':
                destination /= 'custom/plugins/' + item['name']
            self.files.clone(item, destination)

    def apply(self):
        if os.geteuid() == 0:
            raise RuntimeError('Run the installer as your regular user, without sudo. Package installation will request sudo separately.')
        for command in self.plan['commands']:
            run(command)
        self.bin.mkdir(parents=True, exist_ok=True)
        # Только окружение процесса установки; .env и .zshenv не читаем и не создаём.
        os.environ['PATH'] = str(self.bin) + os.pathsep + os.environ.get('PATH', '')
        data = catalog()['components']
        if 'nvim' in self.plan['components']:
            self.node()
        for name in self.plan['components']:
            if name in ('kitty', 'nvim') and not compatible(name, data[name]['minimum']):
                self.install_release(name)
                if not compatible(name, data[name]['minimum']):
                    raise RuntimeError(f'{name} is still incompatible after binary installation.')
            for tool in data[name].get('fallback_tools', {}).get(self.plan['manager'], []):
                minimum = data[name].get('tool_minimums', {}).get(tool)
                if (minimum and not compatible(tool, minimum)) or not shutil.which(tool):
                    self.install_release(tool)
                    if not compatible(tool, minimum or '0.0.0'):
                        raise RuntimeError(f'{tool} cannot run after binary installation.')
        self.font()
        if 'nvim' in self.plan['components'] and not shutil.which('fd') and shutil.which('fdfind'):
            self.files.link(Path(shutil.which('fdfind')), self.bin / 'fd')
        self.shell_projects()
        self.configs()
        if 'nvim' in self.plan['components']:
            script = json.dumps(str(ROOT / 'install/templates/restore-components.lua'), ensure_ascii=False)
            setup = ['nvim', '--headless', '--cmd', 'let g:dotfiles_component_setup = 1']
            run([*setup, '+lua dofile(' + script + ')', '+qa'])
            # Новый процесс проверяет запуск уже восстановленных версий плагинов.
            run([*setup, '+lua if not string.match(vim.g.colors_name or "", "^tokyonight") or vim.v.errmsg ~= "" then print(vim.v.errmsg); vim.cmd("cquit 1") end', '+qa'])
        if 'zsh' in self.plan['components']:
            run(['zsh', '-n', self.home / '.zshrc'])
            shell = shutil.which('zsh')
            if Path(pwd.getpwuid(os.getuid()).pw_shell).resolve() != Path(shell).resolve() and confirm('Use zsh as your login shell?'):
                run(['chsh', '-s', shell])
        state = self.home / '.local/state/dotfiles/components.json'
        previous = json.loads(state.read_text()) if state.exists() else {'components': [], 'releases': []}
        previous['components'] = sorted(set(previous['components']) | set(self.plan['components']))
        previous['releases'] = previous['releases'] + self.releases
        self.files.write(state, (json.dumps(previous, indent=2) + '\n').encode())
        print(f'Component installation complete. Backups (when needed): {self.files.backup}')
        print('Restart the terminal or log in again. Local binaries: ~/.local/bin (no environment files were changed).')
