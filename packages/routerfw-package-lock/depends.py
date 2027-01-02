"""Resolve selected package versions for the firmware dependency lock."""
from pathlib import Path
import re
import subprocess
import sys


def dependencies(packages, config, metadata, resolve=None):
    names = list(dict.fromkeys(line.partition('#')[0].strip()
                              for line in packages.splitlines()))
    names = [name for name in names if name]
    if any(not re.fullmatch(r'[a-z0-9][a-z0-9+_.-]*', name) or
           name == 'routerfw-package-lock' for name in names):
        raise ValueError('packages.list must contain package names, one per line.')
    selected = set(re.findall(r'^CONFIG_PACKAGE_(.+)=y$', config, re.M))
    versions = {}
    name = None
    source = None
    for line in metadata.splitlines():
        if line.startswith('Source-Makefile: '):
            source = line.removeprefix('Source-Makefile: ')
        elif line.startswith('Package: '):
            name = line.removeprefix('Package: ')
        elif line.startswith('Version: ') and name in names and name in selected:
            version = resolve(name, source) if resolve else line.removeprefix('Version: ')
            if not re.fullmatch(r'[A-Za-z0-9._+~:-]+', version):
                raise ValueError('Invalid package version: ' + name)
            versions[name] = version
    missing = (set(names) & selected) - versions.keys()
    if missing:
        raise ValueError('Missing package versions: ' + ', '.join(sorted(missing)))
    return ', '.join(f'{name} (={versions[name]})' for name in names if name in versions)


def build_version(topdir, name, source):
    if not source:
        raise ValueError('Missing source Makefile: ' + name)
    # CONTROL is frozen for each binary package by OpenWrt's native packaging rules.
    output = subprocess.check_output(
        ['make', '-r', '-s', '--no-print-directory', '-C', str((topdir / source).parent),
         'TOPDIR=' + str(topdir), 'DUMP=',
         '--eval=routerfw-lock-version:;@$(info $(Package/' + name + '/CONTROL))true',
         'routerfw-lock-version'], text=True)
    version = re.search(r'^Version: (.+)$', output, re.M)
    if not version:
        raise ValueError('Missing build version: ' + name)
    return version[1]


if __name__ == '__main__':
    try:
        packages, config, metadata = map(Path, sys.argv[1:])
        print(dependencies(packages.read_text(), config.read_text(), metadata.read_text(),
                           lambda name, source: build_version(config.resolve().parent, name, source)))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
