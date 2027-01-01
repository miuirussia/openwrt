"""Shared device layers and APK descriptor format for the builder and updater."""
import hashlib
import re
import urllib.parse

DEFAULT_DEVICE = 'glinet_gl-mt3600be'
DEVICES = (DEFAULT_DEVICE, 'cudy_tr3000-v1', 'cudy_tr3000-256mb-v1')
IGNORED = {'.git', '.gitkeep', '__pycache__'}


def input_layers(directory, device):
    return directory, directory / 'devices' / device


def device_files(directory, device):
    """Merge common files with the selected device, keeping relative paths."""
    files = {}
    for layer in input_layers(directory, device):
        if layer.is_symlink():
            raise RuntimeError('Input layer must be a regular directory: ' + str(layer))
        for path in sorted(layer.rglob('*')):
            relative = path.relative_to(layer)
            if (relative.parts[0] == 'devices' or IGNORED.intersection(relative.parts)):
                continue
            if path.is_file() or path.is_symlink():
                files[relative] = path
    return files


def apk_descriptor(path):
    lines = path.read_text(encoding='utf-8-sig').splitlines()
    if (len(lines) not in (2, 3, 4) or
            not re.fullmatch(r'[A-Fa-f0-9]{64}|SKIP', lines[1].strip())):
        raise RuntimeError(f'{path.name}: expected a URL, SHA-256 or SKIP, '
                           'optional space-separated devices, and optional final prerelease=true.')
    url, digest = (line.strip() for line in lines[:2])
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme not in ('http', 'https') or not parsed.netloc or
            any(char.isspace() for char in url)):
        raise RuntimeError(f'{path.name}: expected an HTTP(S) URL.')
    metadata = [line.strip() for line in lines[2:]]
    prerelease = bool(metadata and metadata[-1] == 'prerelease=true')
    if prerelease:
        metadata.pop()
    if len(metadata) > 1:
        raise RuntimeError(f'{path.name}: expected optional devices followed by prerelease=true.')
    devices = metadata[0].split() if metadata else []
    unknown = set(devices) - set(DEVICES)
    if unknown:
        raise RuntimeError(f'{path.name}: unknown devices: ' + ', '.join(sorted(unknown)))
    return url, digest, devices, prerelease


def apk_inputs(directory, device):
    for relative, package in device_files(directory, device).items():
        if (len(relative.parts) != 1 or package.is_symlink() or
                not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+~\-]*\.apk(?:\.txt)?', package.name)):
            raise RuntimeError('apk/ layers must contain regular .apk files or .apk.txt files '
                               'directly, without subdirectories, symlinks or special characters in filenames.')
        descriptor = apk_descriptor(package) if package.suffix == '.txt' else None
        if descriptor and descriptor[2] and device not in descriptor[2]:
            continue
        yield package, descriptor


def config_fragments(directory, device):
    for group in ('device', 'packages', 'devices/' + device, 'custom'):
        yield from sorted((directory / group).glob('*.config'))


def reference_bytes(root, reference):
    """Read the immutable official metadata and verify the locked checksum."""
    data = (root / reference['path']).read_bytes()
    if hashlib.sha256(data).hexdigest() != reference['sha256']:
        raise RuntimeError('Official profiles.json checksum mismatch.')
    return data
