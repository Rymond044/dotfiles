"""Проверки завершения сессии без настоящих D-Bus, DPMS и процессов рабочего стола."""
import importlib.machinery
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]


class ShutdownTests(unittest.TestCase):
    def setUp(self):
        gi = types.ModuleType('gi')
        gi.require_version = Mock()
        repository = types.ModuleType('gi.repository')
        repository.Gio = Mock()
        repository.GLib = Mock()
        repository.GLib.Error = RuntimeError
        repository.Gio.bus_get_sync.return_value.call_with_unix_fd_list_sync.return_value = (
            Mock(unpack=lambda: (0,)), Mock(get=lambda _index: 42))
        self.module = types.ModuleType('sleep_hold')
        loader = importlib.machinery.SourceFileLoader('sleep_hold', str(ROOT / 'binc/.config/binc/sleep-hold'))
        with patch.dict(sys.modules, {'gi': gi, 'gi.repository': repository}):
            loader.exec_module(self.module)
        self.module.system = Mock()
        self.module.session = Mock()
        self.events = []

    def signal(self, preparing):
        self.module.on_shutdown(None, None, None, None, None, Mock(unpack=lambda: (preparing,)))

    def test_blanks_before_releasing_shutdown_inhibitor(self):
        self.module.shutdown_fd = 42
        with patch.object(self.module, 'set_dpms', side_effect=lambda state: self.events.append(state)), \
                patch.object(self.module.os, 'close', side_effect=lambda fd: self.events.append(fd)):
            self.signal(True)
        self.assertEqual(self.events, ['off', 42])
        self.assertEqual(self.module.shutdown_fd, -1)

    def test_no_blanking_without_delay_inhibitor(self):
        self.module.shutdown_fd = -1
        with patch.object(self.module, 'set_dpms') as dpms:
            self.signal(True)
        dpms.assert_not_called()

    def test_release_even_if_display_command_fails(self):
        self.module.shutdown_fd = 42
        with patch.object(self.module, 'set_dpms', side_effect=OSError('unavailable')), \
                patch.object(self.module.os, 'close') as close:
            self.signal(True)
        close.assert_called_once_with(42)

    def test_cancel_restores_display_then_rearms(self):
        self.module.shutting_down = True
        with patch.object(self.module, 'set_dpms', side_effect=lambda state: self.events.append(state)), \
                patch.object(self.module, 'take_shutdown', side_effect=lambda: self.events.append('rearm')):
            self.signal(False)
        self.assertEqual(self.events, ['on', 'rearm'])
        self.assertFalse(self.module.shutting_down)

    def test_duplicate_signal_does_not_repeat_blanking(self):
        self.module.shutdown_fd = 42
        with patch.object(self.module, 'set_dpms') as dpms, patch.object(self.module.os, 'close'):
            self.signal(True)
            self.signal(True)
        dpms.assert_called_once_with('off')

    def test_dpms_has_deadline_and_uses_lua_dispatch(self):
        with patch.object(self.module.subprocess, 'run', return_value=Mock(returncode=0, stdout='ok\n')) as run:
            self.assertTrue(self.module.set_dpms('off'))
        args, kwargs = run.call_args
        self.assertEqual(args[0], ['hyprctl', 'dispatch', 'hl.dsp.dpms({ action = "off" })'])
        self.assertLessEqual(kwargs['timeout'], 1)

    def test_dpms_timeout_is_nonfatal(self):
        with patch.object(self.module.subprocess, 'run', side_effect=subprocess.TimeoutExpired('hyprctl', 0.75)):
            self.assertFalse(self.module.set_dpms('off'))

    def test_sleep_still_waits_for_lock_and_fade(self):
        self.module.GLib.SOURCE_REMOVE = False
        with patch.object(self.module, 'locked', return_value=True):
            self.assertFalse(self.module.wait_and_release(0))
        self.assertEqual(self.module.GLib.timeout_add.call_args.args[0], int(self.module.HOLD * 1000))


class WaybarLaunchTests(unittest.TestCase):
    def run_launcher(self, mode, force=False):
        with tempfile.TemporaryDirectory(prefix='dotfiles-session-test-') as tmp:
            home = Path(tmp)
            binaries = home / 'bin'
            binaries.mkdir()
            cache = home / '.cache'
            (cache / 'glass').mkdir(parents=True)
            (cache / 'glass/waybar.css').touch()
            (cache / 'waybar').mkdir()
            scripts = {
                'hyprctl': 'printf \'[{"name":"test-output","width":1800,"height":2880,"scale":2,"transform":1,"disabled":false}]\\n\'\n',
                'systemctl': 'exit 0\n',
                'pkill': 'exit 0\n',
                'sleep': 'exit 0\n',
                'pgrep': '''n=0
test ! -f "$HOME/count" || n=$(<"$HOME/count")
echo $((n+1)) >"$HOME/count"
case "$TEST_MODE" in
  hung) ((n < 150));;
  *) exit 1;;
esac
''',
                'systemd-cat': 'echo "$*" >"$HOME/journal-command"\nshift\nexec "$@"\n',
                'uwsm': 'echo "$*" >"$HOME/launch-command"\n',
                'setsid': 'echo "$*" >"$HOME/legacy-launch"\n',
            }
            for name, body in scripts.items():
                target = binaries / name
                target.write_text('#!/bin/bash\n' + body)
                target.chmod(0o755)
            env = dict(os.environ, HOME=tmp, XDG_CACHE_HOME=str(cache), TEST_MODE=mode,
                       PATH=str(binaries) + ':' + os.environ['PATH'])
            result = subprocess.run(['bash', str(ROOT / 'waybar/.config/waybar/scripts/launch.sh'),
                                     *(['--force'] if force else [])], env=env,
                                    capture_output=True, text=True, timeout=5)
            # Дожидаемся только короткой заглушки фонового запуска, не живого Waybar.
            deadline = time.monotonic() + 1
            while not (home / 'launch-command').exists() and time.monotonic() < deadline and result.returncode == 0:
                time.sleep(0.01)
            return result, {p.name: p.read_text() for p in home.iterdir() if p.is_file()}, (cache / 'waybar/config.jsonc').read_text()

    def test_stuck_old_bar_has_bounded_wait_and_no_second_bar(self):
        result, files, _ = self.run_launcher('hung', force=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('launch-command', files)
        self.assertNotIn('legacy-launch', files)
        self.assertIn('did not stop', result.stderr)

    def test_launch_is_managed_and_keeps_journal_and_rotated_geometry(self):
        result, files, config = self.run_launcher('absent', force=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('-s b -- waybar -c', files['launch-command'])
        self.assertIn('uwsm app', files['journal-command'])
        self.assertNotIn('legacy-launch', files)
        self.assertIn('medium', config)
        self.assertIn('test-output', config)


@unittest.skipUnless(shutil.which('dbus-daemon'), 'requires a private D-Bus daemon')
class PrivateBusTests(unittest.TestCase):
    def test_real_signals_and_inhibitor_fds_without_touching_desktop(self):
        try:
            from gi.repository import Gio, GLib
        except ImportError:
            self.skipTest('requires python-gobject')
        with tempfile.TemporaryDirectory(prefix='dotfiles-private-bus-') as tmp:
            bus = subprocess.Popen(['dbus-daemon', '--session', '--nofork', '--print-address=1',
                                    '--address=unix:path=' + tmp + '/bus'],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            helper = None
            connection = None
            readers = {}
            try:
                address = bus.stdout.readline().strip()
                if not address:
                    self.fail('private bus could not start: ' + bus.stderr.read())
                connection = Gio.DBusConnection.new_for_address_sync(
                    address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                    Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
                connection.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus',
                                     'org.freedesktop.DBus', 'RequestName',
                                     GLib.Variant('(su)', ('org.freedesktop.login1', 0)),
                                     GLib.VariantType('(u)'), Gio.DBusCallFlags.NONE, 1000, None)
                info = Gio.DBusNodeInfo.new_for_xml('''<node><interface name="org.freedesktop.login1.Manager">
                  <method name="Inhibit"><arg type="s" direction="in"/><arg type="s" direction="in"/>
                    <arg type="s" direction="in"/><arg type="s" direction="in"/>
                    <arg type="h" direction="out"/></method>
                  <signal name="PrepareForShutdown"><arg type="b"/></signal>
                </interface></node>''')

                def inhibit(_connection, _sender, _path, _interface, _method, params, invocation):
                    what, _who, _why, mode = params.unpack()
                    self.assertEqual(mode, 'delay')
                    read_fd, write_fd = os.pipe()
                    os.set_blocking(read_fd, False)
                    readers.setdefault(what, []).append(read_fd)
                    descriptors = Gio.UnixFDList.new()
                    index = descriptors.append(write_fd)
                    os.close(write_fd)
                    invocation.return_value_with_unix_fd_list(GLib.Variant('(h)', (index,)), descriptors)

                registration = connection.register_object('/org/freedesktop/login1', info.interfaces[0],
                                                          inhibit, None, None)
                command = Path(tmp) / 'hyprctl'
                events = Path(tmp) / 'display-events'
                command.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >>"$HOME/display-events"\nprintf "ok\\n"\n')
                command.chmod(0o755)
                env = dict(os.environ, HOME=tmp, DBUS_SYSTEM_BUS_ADDRESS=address,
                           DBUS_SESSION_BUS_ADDRESS=address, PATH=tmp + ':' + os.environ['PATH'])
                helper = subprocess.Popen([sys.executable, str(ROOT / 'binc/.config/binc/sleep-hold')],
                                          env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

                def until(condition):
                    deadline = time.monotonic() + 3
                    while time.monotonic() < deadline:
                        while GLib.MainContext.default().pending():
                            GLib.MainContext.default().iteration(False)
                        if condition():
                            return
                        if helper.poll() is not None:
                            self.fail('helper exited: ' + helper.stderr.read())
                        time.sleep(0.005)
                    self.fail('private-bus condition timed out')

                until(lambda: 'shutdown' in readers and 'sleep' in readers)
                self.assertFalse(events.exists(), 'startup must not change displays')
                with self.assertRaises(BlockingIOError):
                    os.read(readers['shutdown'][0], 1)
                connection.emit_signal(None, '/org/freedesktop/login1', 'org.freedesktop.login1.Manager',
                                       'PrepareForShutdown', GLib.Variant('(b)', (True,)))

                def released():
                    try:
                        return os.read(readers['shutdown'][0], 1) == b''
                    except BlockingIOError:
                        return False

                until(released)
                self.assertIn('action = "off"', events.read_text())
                with self.assertRaises(BlockingIOError):
                    os.read(readers['sleep'][0], 1)
                connection.emit_signal(None, '/org/freedesktop/login1', 'org.freedesktop.login1.Manager',
                                       'PrepareForShutdown', GLib.Variant('(b)', (False,)))
                until(lambda: len(readers['shutdown']) == 2)
                self.assertIn('action = "on"', events.read_text())
                self.assertEqual(len(events.read_text().splitlines()), 2)
                connection.unregister_object(registration)
            finally:
                for process in (helper, bus):
                    if process is not None:
                        process.terminate()
                        try:
                            process.communicate(timeout=3)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.communicate()
                if connection is not None and not connection.is_closed():
                    connection.close_sync(None)
                for fds in readers.values():
                    for fd in fds:
                        os.close(fd)


if __name__ == '__main__':
    unittest.main()
