"""Границы автономной установки: план, файловые конфликты и повторный запуск."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import components as c
import installer


class ComponentPlanTests(unittest.TestCase):
    def test_detects_distribution_families(self):
        for release, manager in [({'ID': 'ubuntu'}, 'apt'), ({'ID': 'debian'}, 'apt'),
                                 ({'ID': 'endeavouros', 'ID_LIKE': 'arch'}, 'pacman'),
                                 ({'ID': 'fedora'}, 'dnf'), ({'ID': 'rocky', 'ID_LIKE': 'rhel centos fedora'}, 'dnf'),
                                 ({'ID': 'opensuse-tumbleweed', 'ID_LIKE': 'opensuse suse'}, 'zypper')]:
            with self.subTest(release=release):
                self.assertEqual(c.detect_manager(release), manager)
        with self.assertRaises(RuntimeError):
            c.detect_manager({'ID': 'alpine'})

    def test_each_component_is_independent_on_every_manager(self):
        for manager in ('apt', 'pacman', 'dnf', 'zypper'):
            for name in ('kitty', 'nvim', 'zsh'):
                with self.subTest(manager=manager, component=name):
                    plan = c.make_plan([name], manager)
                    self.assertEqual(plan['components'], [name])
                    self.assertFalse(plan['system_files'] or plan['units'] or plan['env_files'])
                    self.assertFalse({'hyprland', 'uwsm', 'wallust', 'linux-firmware'} & set(plan['packages']))
                    if name != 'zsh':
                        self.assertNotIn('zsh', plan['packages'])
                        self.assertEqual(plan['shell_projects'], [])
                    if name != 'nvim':
                        self.assertNotIn('neovim', plan['packages'])

    def test_preview_never_downloads_or_runs_commands(self):
        with patch.object(c, 'detect_manager', return_value='apt'), \
             patch.object(c, 'request_json', side_effect=AssertionError('network')), \
             patch.object(installer, 'run', side_effect=AssertionError('command')), \
             contextlib.redirect_stdout(io.StringIO()) as output:
            installer.main(['kitty', 'zsh', '--plan'])
        plan = json.loads(output.getvalue())
        self.assertIn('zsh', plan['packages'])
        self.assertEqual(plan['mode'], 'components')

    def test_invalid_selection_fails_before_changes(self):
        for selected in ([], ['unknown']):
            with self.assertRaises(ValueError):
                c.make_plan(selected, 'apt')
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            installer.main(['kitty', '--desktop', '--plan'])

    def test_unknown_distro_component_plan_fails_but_desktop_plan_is_portable(self):
        with patch.object(c, 'detect_manager', side_effect=RuntimeError('unsupported')):
            with self.assertRaises(RuntimeError):
                c.make_plan(['kitty'])
        with contextlib.redirect_stdout(io.StringIO()) as output:
            installer.main(['--desktop', '--plan'])
        self.assertIn('hyprland', json.loads(output.getvalue())['repo'])

    def test_versions_compare_numerically(self):
        self.assertLess(c.version_tuple('NVIM v0.9.5'), c.version_tuple('0.11.2'))
        self.assertGreater(c.version_tuple('kitty 0.43.1 created by Kovid Goyal'), c.version_tuple('0.43.0'))
        self.assertEqual(c.version_tuple('not a version'), (0, 0, 0))

    def test_bad_download_checksum_stops_before_extraction(self):
        with tempfile.TemporaryDirectory() as temp, \
             patch.object(c.urllib.request, 'urlopen', return_value=io.BytesIO(b'corrupted')):
            with self.assertRaisesRegex(RuntimeError, 'Checksum mismatch'):
                c.download('https://example.invalid/release', Path(temp) / 'archive', 'sha256:' + '0' * 64)

    def test_api_limit_uses_official_redirect_without_secrets(self):
        response = type('Response', (), {
            'geturl': lambda self: 'https://github.com/kovidgoyal/kitty/releases/tag/v0.51.1',
            '__enter__': lambda self: self,
            '__exit__': lambda self, *args: None,
        })()
        app = c.ComponentInstaller(c.make_plan(['kitty'], 'apt'))
        error = c.urllib.error.HTTPError('https://api.github.com', 403, 'rate limit', {}, None)
        with patch.object(c, 'request_json', side_effect=error), \
             patch.object(c.urllib.request, 'urlopen', return_value=response), \
             patch.object(c.platform, 'machine', return_value='x86_64'):
            release, asset = app.release('kitty')
        self.assertEqual(release['tag_name'], 'v0.51.1')
        self.assertEqual(asset['browser_download_url'], 'https://github.com/kovidgoyal/kitty/releases/download/v0.51.1/kitty-0.51.1-x86_64.txz')


class ComponentFileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='dotfiles-component-test-')
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.app = c.ComponentInstaller(c.make_plan(['kitty', 'nvim', 'zsh'], 'apt'), home=self.home)

    def test_copies_configs_preserves_env_and_backs_up_conflicts(self):
        (self.home / '.env').write_text('SECRET=private\n')
        (self.home / '.zshenv').write_text('export KEEP_ME=yes\n')
        (self.home / '.zshrc').write_text('old shell config\n')
        self.app.configs()
        self.assertEqual((self.home / '.env').read_text(), 'SECRET=private\n')
        self.assertEqual((self.home / '.zshenv').read_text(), 'export KEEP_ME=yes\n')
        self.assertEqual((self.app.files.backup / '.zshrc').read_text(), 'old shell config\n')
        kitty = (self.home / '.config/kitty/kitty.conf').read_text()
        self.assertNotIn('.cache/wallust', kitty)
        self.assertIn('shell zsh', kitty)
        shell = (self.home / '.zshrc').read_text()
        for fragment in ('uwsm', 'pacman', '.npm-global', 'gungnir', 'BEGIN_DESKTOP_ONLY'):
            self.assertNotIn(fragment, shell)
        for fragment in ('zsh-autosuggestions', 'zsh-shift-select', 'zsh-syntax-highlighting', 'zsh-z', 'starship init', "alias ls='eza'", "alias rm='trash-put'"):
            self.assertIn(fragment, shell)
        static = (self.home / '.config/nvim/lua/plugins/neopywal.lua').read_text()
        self.assertIn('tokyonight', static)
        self.assertIn('enabled = false', static)
        self.assertFalse((self.home / '.config/nvim/lazy-lock.json').is_symlink())
        lock = json.loads((self.home / '.config/nvim/lazy-lock.json').read_text())
        original_lock = json.loads((c.ROOT / 'nvim/.config/nvim/lazy-lock.json').read_text())
        original_lock.pop('neopywal')
        self.assertEqual(lock, original_lock)

    def test_repeated_config_install_is_unchanged_then_backs_up_local_edit(self):
        self.app.configs()
        backup = self.app.files.backup
        self.app.configs()
        self.assertFalse(backup.exists())
        target = self.home / '.config/kitty/kitty.conf'
        target.write_text('local customization\n')
        self.app.configs()
        self.assertEqual((backup / '.config/kitty/kitty.conf').read_text(), 'local customization\n')

    def test_single_component_does_not_create_other_configs_or_env(self):
        app = c.ComponentInstaller(c.make_plan(['kitty'], 'apt'), home=self.home)
        app.configs()
        self.assertFalse((self.home / '.zshrc').exists())
        self.assertFalse((self.home / '.zshenv').exists())
        self.assertFalse((self.home / '.config/nvim').exists())
        self.assertNotIn('shell ', (self.home / '.config/kitty/kitty.conf').read_text())

    def test_existing_stow_fold_does_not_write_to_repository(self):
        (self.home / '.config').mkdir()
        (self.home / '.config/kitty').symlink_to(c.ROOT / 'kitty/.config/kitty', target_is_directory=True)
        original = (c.ROOT / 'kitty/.config/kitty/kitty.conf').read_bytes()
        self.app.configs()
        self.assertFalse((self.home / '.config/kitty').is_symlink())
        self.assertEqual((c.ROOT / 'kitty/.config/kitty/kitty.conf').read_bytes(), original)

    @unittest.skipUnless(shutil.which('zsh'), 'requires zsh')
    def test_portable_shell_parses(self):
        self.app.configs()
        subprocess.run(['zsh', '-n', str(self.home / '.zshrc')], check=True, capture_output=True)

    def test_apply_invokes_only_selected_operations(self):
        app = c.ComponentInstaller(c.make_plan(['zsh'], 'apt'), home=self.home)
        calls = []
        with patch.object(c.os, 'geteuid', return_value=1000), \
             patch.object(c, 'run', side_effect=lambda command, **kw: calls.append(command)), \
             patch.object(app, 'font'), patch.object(app, 'shell_projects') as projects, \
             patch.object(c.shutil, 'which', side_effect=lambda name: '/usr/bin/' + name), \
             patch.object(c, 'confirm', return_value=False), patch.dict(os.environ):
            app.apply()
        projects.assert_called_once()
        self.assertFalse(any('nvim' in command or 'systemctl' in command or 'chsh' in command for command in calls))
        self.assertTrue((self.home / '.zshrc').exists())
        self.assertFalse((self.home / '.zshenv').exists())
        self.assertEqual(json.loads((self.home / '.local/state/dotfiles/components.json').read_text())['components'], ['zsh'])

    def test_failed_neovim_restore_does_not_record_success(self):
        app = c.ComponentInstaller(c.make_plan(['nvim'], 'apt'), home=self.home)
        def commands(command, **kwargs):
            if command[0] == 'nvim':
                raise subprocess.CalledProcessError(1, command)
        with patch.object(c.os, 'geteuid', return_value=1000), \
             patch.object(c, 'run', side_effect=commands), patch.object(app, 'node'), \
             patch.object(app, 'font'), patch.object(app, 'shell_projects'), \
             patch.object(c, 'compatible', return_value=True), \
             patch.object(c.shutil, 'which', side_effect=lambda name: '/usr/bin/' + name), \
             patch.dict(os.environ):
            with self.assertRaises(subprocess.CalledProcessError):
                app.apply()
        self.assertFalse((self.home / '.local/state/dotfiles/components.json').exists())

    def test_declined_upstream_release_does_not_download(self):
        with patch.object(self.app, 'release', return_value=({'tag_name': 'v1'}, {'browser_download_url': 'https://example.invalid/release'})), \
             patch.object(c, 'confirm', return_value=False), patch.object(c, 'download') as download:
            with self.assertRaisesRegex(RuntimeError, 'declined'):
                self.app.install_release('kitty')
        download.assert_not_called()
        self.assertFalse((self.home / '.local').exists())

    def test_login_shell_changes_only_after_confirmation(self):
        app = c.ComponentInstaller(c.make_plan(['zsh'], 'apt'), home=self.home)
        calls = []
        with patch.object(c.os, 'geteuid', return_value=1000), \
             patch.object(c, 'run', side_effect=lambda command, **kw: calls.append(command)), \
             patch.object(app, 'font'), patch.object(app, 'shell_projects'), \
             patch.object(c.shutil, 'which', side_effect=lambda name: '/usr/bin/' + name), \
             patch.object(c.pwd, 'getpwuid', return_value=type('Account', (), {'pw_shell': '/bin/bash'})()), \
             patch.object(c, 'confirm', return_value=True), patch.dict(os.environ):
            app.apply()
        self.assertIn(['chsh', '-s', '/usr/bin/zsh'], calls)

    def test_tar_escape_is_rejected(self):
        archive = self.home / 'bad.tar.gz'
        with tarfile.open(archive, 'w:gz') as stream:
            item = tarfile.TarInfo('../escaped')
            item.size = 4
            stream.addfile(item, io.BytesIO(b'oops'))
        with self.assertRaises(RuntimeError):
            c.unpack_tar(archive, self.home / 'unpacked')

    def test_tar_symlink_escape_is_rejected(self):
        archive = self.home / 'bad.tar.gz'
        with tarfile.open(archive, 'w:gz') as stream:
            item = tarfile.TarInfo('link')
            item.type = tarfile.SYMTYPE
            item.linkname = '../../escaped'
            stream.addfile(item)
        with self.assertRaises(RuntimeError):
            c.unpack_tar(archive, self.home / 'unpacked')


if __name__ == '__main__':
    unittest.main()
