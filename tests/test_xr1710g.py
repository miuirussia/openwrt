"""Exercise the XR1710G net hotplug script with isolated board/UCI stubs."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
from builder import patch_files


class MT76PatchSeries(unittest.TestCase):
    def test_locked_sources_accept_complete_series_forward_without_fuzz(self):
        archives = [os.environ.get('ROUTERFW_OPENWRT_SOURCE_ARCHIVE'),
                    os.environ.get('ROUTERFW_MT76_SOURCE_ARCHIVE')]
        if not all(archives):
            self.skipTest('Requires pinned OpenWrt and mt76 source archives.')
        version = subprocess.check_output(['patch', '--version'], text=True)
        if 'GNU patch' not in version:
            self.skipTest('Requires GNU patch for strict forward-only validation.')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            trees = []
            for archive in archives:
                with tarfile.open(archive) as source:
                    tree = root / source.getmembers()[0].name.split('/')[0]
                    source.extractall(root, filter='data')
                    trees.append(tree)
            openwrt, mt76 = trees
            for patch in patch_files('openwrt', 'gemtek_xr1710g-ubi'):
                subprocess.run(['git', 'apply', str(patch)], cwd=openwrt,
                               check=True, capture_output=True)
            recipe = (openwrt / 'package/kernel/mt76/Makefile').read_text()
            pin = re.search(r'^PKG_SOURCE_VERSION:=([0-9a-f]{40})$', recipe, re.M)[1]
            self.assertTrue(mt76.name.endswith(pin), 'mt76 archive must match the locked source')
            patches = sorted((openwrt / 'package/kernel/mt76/patches').glob('*.patch'))
            self.assertTrue(patches)
            for patch in patches:
                result = subprocess.run(['patch', '--forward', '--fuzz=0', '--batch',
                                         '-p1', '-d', str(mt76), '-i', str(patch)],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 0,
                                 patch.name + '\n' + result.stdout + result.stderr)


class FlowOffloadHotplug(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        subprocess.run(['git', 'apply', str(ROOT / 'patches/devices/gemtek_xr1710g-ubi/'
                                          'openwrt/220-xr1710g-flow-offload-wifi.patch')],
                       cwd=self.root, check=True, capture_output=True)
        self.script = self.root / ('target/linux/airoha/an7581/base-files/etc/hotplug.d/net/'
                                   '50-xr1710g-flow-offload-wifi')
        self.script.write_text(self.script.read_text()
                               .replace('. /lib/functions.sh', '. "$MOCK_FUNCTIONS"')
                               .replace('/etc/init.d/firewall', '"$MOCK_FIREWALL"')
                               .replace('lock=/var/run/xr1710g-flow-offload.pending',
                                        'lock="$MOCK_LOCK"'))
        subprocess.run(['/bin/sh', '-n', str(self.script)], check=True)
        functions = self.root / 'functions.sh'
        functions.write_text('''
board_name() { echo "$MOCK_BOARD"; }
uci() {
    case "$3" in
        *flow_offloading_hw) echo "$MOCK_HW" ;;
        *flow_offloading) echo "$MOCK_SW" ;;
    esac
}
''')
        self.firewall = self.root / 'firewall'
        self.firewall.write_text('''#!/bin/sh
echo "$1" >> "$MOCK_RELOAD_LOG"
touch "$MOCK_RELOAD_STARTED"
while [ "$MOCK_BLOCK_RELOAD" = 1 ] && [ ! -f "$MOCK_RELOAD_RELEASE" ]; do
    /bin/sleep 0.01
done
echo done >> "$MOCK_DONE_LOG"
''')
        self.firewall.chmod(0o755)
        sleep = self.root / 'sleep'
        sleep.write_text('''#!/bin/sh
touch "$MOCK_SLEEP_STARTED"
while [ ! -f "$MOCK_SLEEP_RELEASE" ]; do /bin/sleep 0.01; done
''')
        sleep.chmod(0o755)
        self.lock = self.root / 'pending'
        self.sleep_started = self.root / 'sleep-started'
        self.sleep_release = self.root / 'sleep-release'
        self.reload_started = self.root / 'reload-started'
        self.reload_release = self.root / 'reload-release'
        self.log = self.root / 'reload.log'
        self.done = self.root / 'done.log'
        self.env = dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ['PATH'],
                        ACTION='add', DEVICENAME='phy0-ap0', MOCK_BOARD='gemtek,xr1710g-ubi',
                        MOCK_SW='1', MOCK_HW='1', MOCK_FUNCTIONS=str(functions),
                        MOCK_FIREWALL=str(self.firewall), MOCK_LOCK=str(self.lock),
                        MOCK_SLEEP_STARTED=str(self.sleep_started),
                        MOCK_SLEEP_RELEASE=str(self.sleep_release),
                        MOCK_RELOAD_STARTED=str(self.reload_started),
                        MOCK_RELOAD_RELEASE=str(self.reload_release),
                        MOCK_RELOAD_LOG=str(self.log), MOCK_DONE_LOG=str(self.done),
                        MOCK_BLOCK_RELOAD='0')
        self.addCleanup(self.release_workers)

    def release_workers(self):
        self.sleep_release.touch()
        self.reload_release.touch()
        # Let any background shell finish before removing the temporary tree.
        if self.sleep_started.exists():
            self.wait_for(lambda: not self.lock.exists() and self.log.exists()
                          and self.done.exists()
                          and len(self.done.read_text().splitlines()) ==
                          len(self.log.read_text().splitlines()))

    def wait_for(self, condition):
        deadline = time.monotonic() + 5
        while not condition():
            if time.monotonic() > deadline:
                self.fail('Hotplug worker did not reach the expected state.')
            time.sleep(0.01)

    def invoke(self, **changes):
        subprocess.run(['/bin/sh', str(self.script)], env={**self.env, **changes},
                       check=True, capture_output=True)

    def test_ignores_unrelated_events_boards_and_disabled_offload(self):
        for changes in ({'ACTION': 'remove'}, {'DEVICENAME': 'eth0'},
                        {'DEVICENAME': 'phy0-sta0'}, {'MOCK_BOARD': 'glinet,gl-mt3600be'},
                        {'MOCK_SW': '0'}, {'MOCK_HW': '0'}, {'MOCK_HW': ''}):
            with self.subTest(changes=changes):
                self.invoke(**changes)
                self.assertFalse(self.lock.exists())
                self.assertFalse(self.sleep_started.exists())
        self.firewall.chmod(0o644)
        self.invoke()
        self.assertFalse(self.lock.exists())

    def test_coalesces_wifi_additions_and_rearms_during_reload(self):
        self.env['MOCK_BLOCK_RELOAD'] = '1'
        self.invoke()
        self.wait_for(self.sleep_started.exists)
        for device in ('phy1-ap0', 'ap-mld0', 'phy2-mesh0'):
            self.invoke(DEVICENAME=device)
        self.assertFalse(self.log.exists())
        self.sleep_release.touch()
        self.wait_for(self.reload_started.exists)
        self.assertEqual(self.log.read_text().splitlines(), ['reload'])
        self.assertFalse(self.lock.exists())
        self.sleep_started.unlink()
        self.sleep_release.unlink()
        self.invoke(ACTION='move', DEVICENAME='', INTERFACE='phy1-mesh0')
        self.wait_for(self.sleep_started.exists)
        self.assertTrue(self.lock.exists())
        self.sleep_release.touch()
        self.wait_for(lambda: self.log.read_text().splitlines() == ['reload', 'reload'])
        self.reload_release.touch()


if __name__ == '__main__':
    unittest.main()
