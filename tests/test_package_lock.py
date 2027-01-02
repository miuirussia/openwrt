"""Package-list selection and native OpenWrt dependency generation."""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / 'packages/routerfw-package-lock'
spec = importlib.util.spec_from_file_location('package_lock', PACKAGE / 'depends.py')
package_lock = importlib.util.module_from_spec(spec)
spec.loader.exec_module(package_lock)


class PackageLock(unittest.TestCase):
    def test_only_packages_in_the_image_are_locked(self):
        result = package_lock.dependencies(
            '# Firmware packages\nbase-files\nbase-files\nluci-app-5gmodem\n'
            'luci-app-5gmodem-lite # optional\n',
            'CONFIG_PACKAGE_base-files=y\nCONFIG_PACKAGE_luci-app-5gmodem=y\n'
            'CONFIG_PACKAGE_luci-app-5gmodem-lite=m\n',
            'Package: base-files\nVersion: 1~26971fcf87\n\n'
            'Package: luci-app-5gmodem\nVersion: 4.3.4-r1\n\n'
            'Package: luci-app-5gmodem-lite\nVersion: 4.3.4-r1\n')
        self.assertEqual(result, 'base-files (=1~26971fcf87), luci-app-5gmodem (=4.3.4-r1)')

    def test_empty_list_and_absent_packages_do_not_add_dependencies(self):
        for packages in ('', '# no locks\n', 'luci-app-5gmodem-lite\n'):
            with self.subTest(packages=packages):
                self.assertEqual(package_lock.dependencies(packages, '', ''), '')

    def test_selected_package_without_version_stops_the_build(self):
        with self.assertRaisesRegex(ValueError, 'Missing package versions: base-files'):
            package_lock.dependencies('base-files', 'CONFIG_PACKAGE_base-files=y\n', '')

    def test_invalid_names_and_self_dependency_are_rejected(self):
        for name in ('base-files=2', 'base-files libc', 'routerfw-package-lock'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                package_lock.dependencies(name, '', '')


class NativeLockBuild:
    """Use prepared OpenWrt rules and tools in an isolated package build."""

    def __init__(self, source, root, apk, fakeroot):
        self.root = root
        for name in ('include', 'scripts', 'target'):
            shutil.copytree(source / name, root / name, symlinks=True)
        shutil.copy2(source / 'rules.mk', root)
        shutil.copytree(source / 'package/base-files', root / 'package/base-files')
        shutil.copytree(PACKAGE, root / 'package/local/routerfw-package-lock')
        (root / 'tmp').mkdir()
        (root / 'staging_dir/host/bin').mkdir(parents=True)
        for name in ('apk', 'mkhash', 'fakeroot'):
            tool = {'apk': apk, 'fakeroot': fakeroot}.get(name, source / 'staging_dir/host/bin' / name)
            (root / 'staging_dir/host/bin' / name).symlink_to(tool)
        # Version resolution invokes nested make through $(shell ...).
        self.environment = {**os.environ, 'SOURCE_DATE_EPOCH': '1798749484',
                            'REVISION': 'r39969-26971fcf87'}
        self.options = ['TOPDIR=' + str(root), 'STRIP=strip', 'FAKEROOT=' + str(fakeroot)]
        self.configure({'base-files': 'unused'})

    def make(self, directory, *args):
        result = subprocess.run(['make', '-s', '--no-print-directory', '-C',
                                 str(self.root / directory), *self.options, *args],
                                capture_output=True, text=True, env=self.environment)
        if result.returncode:
            raise AssertionError(result.stdout + result.stderr)
        return result.stdout

    def configure(self, versions):
        (self.root / '.config').write_text(
            'CONFIG_USE_APK=y\nCONFIG_TARGET_BOARD="mediatek"\n'
            'CONFIG_TARGET_SUBTARGET="filogic"\nCONFIG_ARCH="aarch64"\n'
            'CONFIG_TARGET_ARCH_PACKAGES="aarch64_cortex-a53"\n' +
            ''.join(f'CONFIG_PACKAGE_{name}=y\n' for name in
                    sorted({*versions, 'routerfw-package-lock'})))

    def base_version(self):
        return self.make('package/base-files', 'val.VERSION').strip()

    def build(self, versions, destination, key):
        self.configure(versions)
        versions = dict(versions)
        for name in ('luci-app-5gmodem', 'luci-app-5gmodem-lite'):
            versions.setdefault(name, '4.3.4-r1')
        directory = 'package/test-inputs'
        package = self.root / directory
        package.mkdir(exist_ok=True)
        definitions = ['include $(TOPDIR)/rules.mk', 'PKG_NAME:=test-inputs',
                       'PKG_VERSION:=1', 'include $(INCLUDE_DIR)/package.mk']
        for name, version in versions.items():
            if name != 'base-files':
                definitions.append(f'define Package/{name}\n  TITLE:=Test input\n'
                                   f'  VERSION:={version}\nendef\n'
                                   f'$(eval $(call BuildPackage,{name}))')
        (package / 'Makefile').write_text('\n'.join(definitions) + '\n')
        metadata = []
        for directory in ('package/base-files', directory):
            metadata.append('Source-Makefile: ' + directory + '/Makefile\n' +
                            self.make(directory, 'DUMP=1', 'dumpinfo'))
        (self.root / 'tmp/.packageinfo').write_text(''.join(metadata))
        self.make('package/local/routerfw-package-lock', 'compile',
                  'PACKAGE_DIR=' + str(destination), 'CONFIG_SIGN_EACH_PACKAGE=y',
                  'BUILD_KEY_APK_SEC=' + str(key))
