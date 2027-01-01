"""Toolchain reuse must survive feed changes and reject incompatible builds."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('toolchain_cache', ROOT / 'scripts/toolchain-cache.py')
cache = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cache)


class ToolchainCache(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.source = Path(directory.name)
        subprocess.run(['git', 'init', '-q', self.source], check=True)
        (self.source / '.gitignore').write_text('scripts/config/conf\n')
        self.write('tools/example/Makefile', 'PKG_NAME:=example\n')
        self.write('tools/Makefile', 'tools-$(CONFIG_PACKAGE_kmod-b43) += b43-tools\n')
        self.write('toolchain/gcc/Makefile', 'include $(TOPDIR)/rules.mk\n')
        self.write('scripts/config/Makefile', 'conf: conf.c\n')
        subprocess.run(['git', 'add', '.'], cwd=self.source, check=True)
        self.config = 'CONFIG_GCC_VERSION="15.3.0"\nCONFIG_USE_MUSL=y\n'
        (self.source / '.config').write_text(self.config)
        self.lock = json.loads((ROOT / 'openwrt.lock.json').read_text())
        self.packages = ['gcc=13.3', 'libc6=2.39']

    def write(self, name, content):
        path = self.source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def key(self):
        metadata = cache.build_metadata(ROOT, self.lock, self.packages, 'test-image')
        return cache.fingerprint(self.source, cache.source_files(self.source), metadata)

    def host_key(self, variables='same selected tools and compiler flags'):
        metadata = cache.build_metadata(ROOT, self.lock, self.packages, 'test-image', host=True)
        metadata['host_variables'] = variables
        return cache.fingerprint(self.source, cache.source_files(self.source, cache.HOST_INPUTS),
                                 metadata, host=True)

    def test_host_tools_are_shared_between_devices(self):
        before = self.host_key()
        self.lock = cache.device_lock(self.lock, 'gemtek_xr1710g-ubi')
        (self.source / '.config').write_text(
            self.config + 'CONFIG_TARGET_airoha=y\nCONFIG_PACKAGE_luci-app-airoha=y\n')
        self.write('target/linux/airoha/kernel.patch', 'target-specific kernel patch')
        self.assertEqual(self.host_key(), before)
        self.assertNotEqual(self.host_key('different tools or host compiler flags'), before)

    def test_host_tool_specific_config_invalidates_shared_tools(self):
        self.write('tools/example/Makefile', 'HOST_FLAGS:=$(CONFIG_EXAMPLE_HOST_OPTION)\n')
        before = self.host_key()
        (self.source / '.config').write_text(self.config + 'CONFIG_EXAMPLE_HOST_OPTION=y\n')
        self.assertNotEqual(self.host_key(), before)

    def test_feed_and_package_changes_reuse_toolchain(self):
        before = self.key()
        self.lock['feeds'][0]['commit'] = 'f' * 40
        self.lock['feeds'].append({'name': 'new-feed', 'commit': 'e' * 40})
        (self.source / '.config').write_text(
            self.config + 'CONFIG_FEED_new_feed=y\nCONFIG_PACKAGE_luci-app-example=y\n'
            '# CONFIG_PACKAGE_unused is not set\n')
        self.assertEqual(self.key(), before)

    def test_compiler_and_core_package_options_invalidate_toolchain(self):
        before = self.key()
        for setting in ('CONFIG_GCC_VERSION="16.0"\nCONFIG_USE_MUSL=y\n',
                        self.config + 'CONFIG_PACKAGE_kmod-b43=y\n'):
            with self.subTest(setting=setting):
                (self.source / '.config').write_text(setting)
                self.assertNotEqual(self.key(), before)

    def test_source_kernel_and_host_changes_invalidate_toolchain(self):
        before = self.key()
        original = copy.deepcopy(self.lock)
        for field in ('commit', 'kernel', 'source_date_epoch'):
            with self.subTest(field=field):
                self.lock = copy.deepcopy(original)
                if field == 'kernel':
                    self.lock[field]['version'] = '6.19.1'
                elif field == 'source_date_epoch':
                    self.lock[field] += 1
                else:
                    self.lock[field] = 'a' * 40
                self.assertNotEqual(self.key(), before)
        self.lock = original
        self.packages[0] = 'gcc=14.0'
        self.assertNotEqual(self.key(), before)

    def test_new_kernel_patch_and_modified_tools_invalidate_toolchain(self):
        before = self.key()
        patch = self.write('target/linux/generic/pending-6.18/new.patch', 'kernel fix\n')
        self.assertNotEqual(self.key(), before)
        patch.unlink()
        self.assertEqual(self.key(), before)
        self.write('tools/example/Makefile', 'PKG_NAME:=changed\n')
        self.assertNotEqual(self.key(), before)

    def test_generated_files_do_not_change_key(self):
        before = self.key()
        self.write('scripts/config/conf', 'generated binary')
        self.write('build_dir/host/example/.built', '')
        self.assertEqual(self.key(), before)

    def test_mtimes_are_reproducible_without_following_symlinks(self):
        target = self.write('outside', 'leave the target unchanged')
        link = self.source / 'tools/link'
        link.symlink_to(target)
        target_mtime = target.stat().st_mtime_ns
        files = cache.source_files(self.source)
        before = self.key()
        cache.normalize_mtimes(self.source, files, 1234567890)
        first = {name: (self.source / name).lstat().st_mtime_ns for name in files}
        for name in files:
            os.utime(self.source / name, None, follow_symlinks=False)
        cache.normalize_mtimes(self.source, files, 1234567890)
        self.assertEqual(first, {name: (self.source / name).lstat().st_mtime_ns for name in files})
        self.assertTrue(all(value == 1234567890_000000000 for value in first.values()))
        self.assertEqual(target.stat().st_mtime_ns, target_mtime)
        self.assertEqual(self.key(), before)


if __name__ == '__main__':
    unittest.main()
