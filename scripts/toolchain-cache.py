#!/usr/bin/env python3
"""Identify compatible OpenWrt host tools and toolchain build directories."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_inputs import device_files, device_lock


INPUT = Path(__file__).resolve().parent.parent
SOURCE_INPUTS = ('tools', 'toolchain', 'include', 'scripts', 'config',
                 'target/linux', 'rules.mk', 'Makefile', 'Config.in')
HOST_INPUTS = tuple(name for name in SOURCE_INPUTS if name not in ('toolchain', 'target/linux'))
HOST_VARIABLES = ('tools_enabled', 'tools_config', 'HOSTCC', 'HOSTCXX',
                  'HOST_CFLAGS', 'HOST_CXXFLAGS', 'HOST_CPPFLAGS', 'HOST_LDFLAGS',
                  'GNU_HOST_NAME', 'YEAR_2038')


def source_files(source, inputs=SOURCE_INPUTS):
    # Ignore generated files such as scripts/config/conf, but include new patches.
    output = subprocess.check_output([
        'git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard',
        '--', *inputs,
    ], cwd=source)
    return sorted(set(os.fsdecode(path) for path in output.split(b'\0') if path))


def fingerprint(source, files, metadata, host=False):
    digest = hashlib.sha256()

    def add(name, content):
        digest.update(name.encode() + b'\0' + hashlib.sha256(content).digest())

    add('metadata', json.dumps(metadata, sort_keys=True).encode())
    package_options = set()
    host_options = set()
    for name in files:
        path = source / name
        if path.is_symlink():
            content = b'symlink\0' + os.fsencode(os.readlink(path))
        elif path.is_file():
            content = path.read_bytes()
            package_options.update(re.findall(rb'\bCONFIG_PACKAGE_[\w+.-]+', content))
            if name.startswith('tools/') and name != 'tools/Makefile':
                host_options.update(re.findall(rb'\bCONFIG_[\w+.-]+', content))
        else:
            content = b'deleted'
        add(name, content)
        if path.exists() or path.is_symlink():
            add(name + ':mode', str(path.lstat().st_mode & 0o777).encode())

    settings = []
    for line in (source / '.config').read_bytes().splitlines():
        match = re.fullmatch(rb'(CONFIG_[\w+.-]+)=(.*)', line)
        if not match:
            continue
        option, value = match.groups()
        if host and option not in host_options:
            continue
        # Ordinary feed/package selection does not change the compiler. Keep
        # package options explicitly read by core build rules (e.g. kmod-b43).
        if option.startswith(b'CONFIG_FEED_'):
            continue
        if option.startswith(b'CONFIG_PACKAGE_') and option not in package_options:
            continue
        if value != b'n':
            settings.append(line)
    add('config', b'\n'.join(sorted(settings)))
    return digest.hexdigest()


def normalize_mtimes(source, files, epoch):
    # PKG_FILES_MD5 and rebuild checks include source mtimes. Fresh checkouts
    # must match the checkout which produced the cached .prepared stamps.
    for name in files:
        path = source / name
        if path.exists() or path.is_symlink():
            os.utime(path, (epoch, epoch), follow_symlinks=False)


def build_metadata(root, lock, host_packages, runner_image, host=False):
    metadata = {name: lock[name] for name in
                ('repository', 'commit', 'target', 'kernel', 'source_date_epoch')}
    metadata['host_packages'] = sorted(host_packages)
    metadata['runner_image'] = runner_image
    metadata['patches'] = {
        str(relative): hashlib.sha256(path.read_bytes()).hexdigest()
        for relative, path in device_files(root / 'patches', lock['device']).items()
        if relative.parts[0] in ('openwrt', 'kernel') and path.suffix == '.patch'
    }
    metadata['builder'] = {
        name: hashlib.sha256((root / 'scripts' / name).read_bytes()).hexdigest()
        for name in ('toolchain-cache.py', 'builder.py', 'build_inputs.py',
                     'install-deps.sh', 'build-packages.txt')
    }
    if host:
        for name in ('target', 'kernel', 'patches'):
            metadata.pop(name)
    return metadata


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', action='store_true')
    args = parser.parse_args()
    root = Path(os.environ.get('ROUTERFW_INPUT_DIR', INPUT))
    source = Path(os.environ.get('ROUTERFW_WORK_DIR', '/work')) / 'openwrt'
    lock = json.loads((root / 'openwrt.lock.json').read_text())
    lock = device_lock(lock, os.environ.get('ROUTERFW_DEVICE') or lock['device'])
    packages = subprocess.check_output([
        'dpkg-query', '-W', '-f=${Package}=${Version}\n',
    ], text=True).splitlines()
    metadata = build_metadata(root, lock, packages, os.environ.get('ImageVersion', ''),
                              host=args.host)
    if args.host:
        metadata['host_variables'] = subprocess.check_output([
            'make', '-s', '--no-print-directory',
            *(f'val.{name}' for name in HOST_VARIABLES),
        ], cwd=source, text=True)
    files = source_files(source, HOST_INPUTS if args.host else SOURCE_INPUTS)
    key = fingerprint(source, files, metadata, host=args.host)
    normalize_mtimes(source, files, lock['source_date_epoch'])
    with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
        output.write(f'key={key}\n')
    print('Toolchain cache key:', key)


if __name__ == '__main__':
    main()
