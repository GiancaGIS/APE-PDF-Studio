"""Verify the frozen Windows/Linux payload against its build inputs, before distribution."""
from __future__ import annotations

import argparse
import ast
import base64
from collections import Counter
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import sysconfig
import tarfile
import zipfile

from project_metadata import project_identity
from release_privacy import check_paths, has_local_path, identity_patterns, local_paths, private_identities

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / 'build/privacy-review'
# Distribution names, including runtime hooks and optional imports frozen by PyInstaller.
DEPENDENCIES = {
    'cffi', 'colorama', 'cryptography', 'cython', 'fire', 'fonttools', 'lxml', 'numpy',
    'opencv-python-headless', 'pdf2docx', 'pycparser', 'pyinstaller', 'pyinstaller-hooks-contrib',
    'pymupdf', 'pypdf', 'pyside6', 'pyside6-addons', 'pyside6-essentials', 'pyside6-pdf',
    'pyside6-webengine', 'python-docx', 'shiboken6', 'termcolor', 'typing-extensions',
}
NATIVE = re.compile(r'(?i)\.(?:exe|dll|pyd|dylib|so(?:\.\d+)*)$')


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def markers():
    return local_paths(str(ROOT)) + identity_patterns(private_identities(), project_identity(ROOT)['author'])


def installed_files():
    records = {}
    for package in metadata.distributions():
        name = re.sub('[-_.]+', '-', package.name or '').lower()
        if name not in DEPENDENCIES:
            continue
        for item in package.files or ():
            if item.hash and item.hash.mode == 'sha256' and '..' not in item.parts:
                sha = base64.urlsafe_b64decode(item.hash.value + '=').hex()
                path = Path(item.locate()).absolute()
                records.setdefault(path, set()).add(sha)
    return records


def verify_microsoft(files):
    """PyInstaller sometimes finds UCRT redistributables in other programs on PATH."""
    if not files:
        return
    if sys.platform != 'win32' or any(not re.fullmatch(
            r'(?i)(?:api-ms-win-[a-z0-9-]+|ucrtbase|vcruntime140(?:_1)?|msvcp140(?:_[12])?)\.dll',
            path.name) for path in files):
        raise RuntimeError('Unrecognized external runtime')
    script = """
    $ErrorActionPreference = 'Stop'
    foreach ($path in (ConvertFrom-Json $env:APE_RUNTIME_DLLS)) {
        $signature = Get-AuthenticodeSignature -LiteralPath $path
        if ($signature.Status -ne 'Valid' -or
            $signature.SignerCertificate.Subject -notmatch '(^|, )O=Microsoft Corporation(,|$)') { exit 1 }
    }
    """
    shell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    subprocess.run([shell, '-NoProfile', '-NonInteractive', '-Command', script], check=True,
                   env={**os.environ, 'APE_RUNTIME_DLLS': json.dumps(list(map(str, files)))},
                   capture_output=True, timeout=120)


def verify_system(files):
    if not files:
        return
    if sys.platform == 'win32':
        verify_microsoft(files)
        return
    paths = sorted({str(path.resolve(strict=True)) for path in files})
    if not all(name.startswith(('/usr/lib/', '/lib/', '/lib64/', '/usr/lib64/')) for name in paths):
        raise RuntimeError('Library outside system directories')
    # Check ownership of the actual targets, including versioned symlinks.
    result = subprocess.run(['dpkg-query', '-S', *paths], capture_output=True, text=True, timeout=60)
    owned = {line.partition(': ')[2] for line in result.stdout.splitlines()}
    if result.returncode or not set(paths) <= owned:
        raise RuntimeError('Library without a matching system package')


def toc(directory, name, index):
    return ast.literal_eval((directory / name).read_text(encoding='utf-8'))[index]


def verify_modules(compiled, search):
    inventory = json.loads((compiled / 'compiled-modules.json').read_bytes())
    expected = {}
    for name in inventory['modules']:
        source = Path(*name.split('.')).with_suffix('.py')
        if not source.is_relative_to('ape_pdf_studio') or '..' in source.parts:
            raise RuntimeError('Unexpected application module')
        path = ROOT / 'src' / source
        if digest(path) != inventory['sources'].get(path.relative_to(ROOT).as_posix()):
            raise RuntimeError('Application source changed since compilation')
        binary = source.with_suffix(inventory['suffix'])
        expected[binary.as_posix()] = (compiled / 'lib' / binary).absolute()
    # Check original strings too, before Cython string-table compression.
    check_paths([ROOT / 'src' / Path(*name.split('.')).with_suffix('.py')
                 for name in inventory['modules']], search)
    return expected


def native_files(bundle):
    result = {}
    for path in bundle.rglob('*'):
        if path.is_symlink():
            if not path.resolve(strict=True).is_relative_to(bundle.resolve()):
                raise RuntimeError('External link in application bundle')
            continue
        if path.is_file():
            with path.open('rb') as stream:
                header = stream.read(4)
            if NATIVE.search(path.name) or header.startswith((b'MZ', b'\x7fELF')):
                result[path.relative_to(bundle).as_posix()] = digest(path)
    return result


def verify_inventory(actual, expected):
    if actual.keys() != expected.keys():
        raise RuntimeError('Missing or unrecognized native library in package')
    if actual != expected:
        raise RuntimeError('Packaged native library differs from its verified input')


def verify_namespaces(embedded, namespaces):
    """PyInstaller represents PEP 420 namespace parents without a source path."""
    from PyInstaller.loader.pyimod01_archive import PYZ_ITEM_NSPKG

    for parent in namespaces:
        entry = embedded.get(parent)
        if (not entry or entry[0] != PYZ_ITEM_NSPKG or entry[2] != 0
                or not any(name.startswith(parent + '.') and name not in namespaces for name in embedded)):
            raise RuntimeError('Unverified Python namespace in the embedded archive')


def verify_sources(path, search, originals):
    """Verify upstream archives by hash, scan the release metadata separately."""
    seen = set()
    with zipfile.ZipFile(path) as archive:
        for entry in archive.infolist():
            name = entry.filename
            if name in seen or '..' in Path(name).parts or has_local_path(name.encode(), search):
                raise RuntimeError('Unexpected dependency source entry')
            seen.add(name)
            if name in originals:
                with archive.open(entry) as stream:
                    if hashlib.file_digest(stream, 'sha256').hexdigest() != originals[name]:
                        raise RuntimeError('Changed upstream source archive')
            elif name not in {'source-manifest.json', 'dependency-manifest.json', 'SOURCE_CODE.md',
                              'linux-build-environment.json', 'README.md'} or has_local_path(archive.read(entry), search):
                raise RuntimeError('Private or unexpected source asset')
    if not originals.keys() <= seen:
        raise RuntimeError('Missing upstream source archive')


def verify_assets(directory, search, originals):
    sums, = directory.glob('*-SHA256SUMS.txt')
    expected = {name: sha for sha, name in (line.split('  ', 1) for line in sums.read_text().splitlines())}
    actual = {file.name: digest(file) for file in directory.iterdir() if file != sums}
    if expected != actual:
        raise RuntimeError('Release file list or checksum mismatch')
    sources, = directory.glob('*-DependencySources.zip')
    verify_sources(sources, search, originals)


def verify_bundle(bundle, work, compiled, search):
    from PyInstaller.archive.readers import CArchiveReader

    bundle, work, compiled = (path.absolute() for path in (bundle, work, compiled))
    check_paths([bundle], search)
    records = installed_files()
    app = verify_modules(compiled, search)
    counts = Counter()
    external = set()
    expected = {}
    stdlib = Path(sysconfig.get_path('stdlib')).absolute()
    base = Path(sys.base_prefix).absolute()
    pure = toc(work, 'PYZ-00.toc', 1)
    modules = set()
    namespaces = set()
    for name, src, _ in pure:
        if src in (None, '-'):
            namespaces.add(name)
            modules.add(name)
            continue
        path = Path(src).absolute()
        if path in records and digest(path) in records[path]:
            counts['python_dependency'] += 1
        elif (name.partition('.')[0] in sys.stdlib_module_names or name.startswith('_sysconfigdata_')) and (
                path.is_relative_to(stdlib) and not {'site-packages', 'dist-packages'}.intersection(path.parts)):
            counts['python_standard'] += 1
        elif name == 'pymupdf._build' and path in {
                compiled.parent / 'public-metadata/_build.py', compiled / 'public-metadata/_build.py'}:
            counts['python_dependency'] += 1
        else:
            raise RuntimeError('Unverified Python module in PyInstaller archive')
        modules.add(name)

    collected = set()
    for destination, src, kind in toc(work, 'COLLECT-00.toc', 0):
        name = destination.replace('\\', '/')
        collected.add(name if kind == 'EXECUTABLE' else '_internal/' + name)
        if kind == 'SYMLINK':
            continue
        source = Path(src).absolute()
        if kind == 'EXECUTABLE':
            if (name not in {'APEPDFStudio', 'ape-pdf-cli.exe', 'APEPDFStudio.exe', 'APEPDFWorker.exe'}
                    or source != work / name):
                raise RuntimeError('Unexpected application executable')
            archive = CArchiveReader(str(bundle / name))
            embedded = archive.open_embedded_archive('PYZ.pyz').toc
            verify_namespaces(embedded, namespaces)
            if set(embedded) != modules or archive.extract('PYZ.pyz') != (work / 'PYZ-00.pyz').read_bytes():
                raise RuntimeError('Embedded module inventory differs from the build')
            expected[name] = digest(source)
            counts['launcher'] += 1
            continue
        if not NATIVE.search(name) and not name.endswith('.py'):
            if kind == 'DATA' and digest(bundle / '_internal' / name) != digest(source):
                raise RuntimeError('Packaged data differs from its input')
            continue
        sha = digest(source)
        if name in app and app[name] == source:
            counts['application'] += 1
        elif source in records and sha in records[source]:
            counts['dependency'] += 1
        elif (sys.platform == 'win32' and (source.parent == base or source.parent == base / 'DLLs')
              and Path(name).name == source.name):
            counts['python_runtime'] += 1
        elif source.name == Path(name).name or sys.platform == 'linux':
            external.add(source)
            counts['system_runtime'] += 1
        else:
            raise RuntimeError('Unrecognized library origin')
        if name.endswith('.py'):
            if digest(bundle / '_internal' / name) != sha:
                raise RuntimeError('Packaged Python file differs from its input')
        else:
            expected['_internal/' + name] = sha
    if counts['application'] != len(app) or not counts['launcher']:
        raise RuntimeError('Application module inventory is incomplete')
    verify_system(external)
    if sys.platform == 'win32':
        collected.update({'LICENSE', 'NOTICE', 'SOURCE_CODE.md', 'THIRD_PARTY_NOTICES.md'})
        legal = compiled.parent / 'legal'
        collected.update('licenses/' + p.relative_to(legal).as_posix() for p in legal.rglob('*') if p.is_file())
        for directory, name in [('shell', 'APEPDFShell.dll'), ('sandbox', 'APEPDFSandbox.exe')]:
            expected[name] = digest(compiled.parent / directory / name)
            collected.add(name)
            counts['native_helper'] += 1
    contents = {p.relative_to(bundle).as_posix() for p in bundle.rglob('*') if p.is_file() or p.is_symlink()}
    if contents != collected:
        raise RuntimeError('Missing or unexpected files in the bundle')
    verify_inventory(native_files(bundle), expected)
    counts['native_files'] = len(expected)
    counts['python_namespaces'] = len(namespaces)
    return dict(counts)


def verify_portable(archive, bundle):
    actual = {}
    with tarfile.open(archive, 'r:gz') as package:
        for member in package:
            if member.uid or member.gid or member.uname != 'root' or member.gname != 'root':
                raise RuntimeError('Non-neutral archive owner')
            if member.isdir():
                continue
            name = member.name.removeprefix('APEPDFStudio/')
            if name in actual or not member.name.startswith('APEPDFStudio/'):
                raise RuntimeError('Unexpected portable archive entry')
            if member.issym():
                actual[name] = ('link', member.linkname)
            elif member.isfile():
                with package.extractfile(member) as stream:
                    actual[name] = ('file', hashlib.file_digest(stream, 'sha256').hexdigest())
            else:
                raise RuntimeError('Unsupported portable archive entry')
    if actual != tree(bundle):
        raise RuntimeError('Portable archive differs from the checked bundle')


def tree(folder):
    return {path.relative_to(folder).as_posix(): ('link', os.readlink(path)) if path.is_symlink()
            else ('file', digest(path)) for path in folder.rglob('*') if path.is_symlink() or path.is_file()}


def write_report(platform, counts, artifacts):
    hashes = {path.name: digest(path) for path in artifacts}
    report = {'platform': platform, 'version': project_identity(ROOT)['version'],
              'inventory': counts, 'sha256': hashes}
    REPORTS.mkdir(parents=True, exist_ok=True)
    file = REPORTS / (platform + '-package-audit.json')
    file.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    print(f'[privacy] Verified {counts["native_files"]} native files. Report: build/privacy-review/{file.name}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('--installer', type=Path)
    parser.add_argument('--license', type=Path)
    parser.add_argument('--sources', type=Path)
    args = parser.parse_args()
    search = markers()
    if args.installer:
        from inno_payload import verify_installer
        counts = json.loads((REPORTS / 'windows-bundle-package-audit.json').read_bytes())['inventory']
        check_paths([args.installer, args.bundle], search)
        counts['installer_records'] = verify_installer(args.installer, args.bundle, args.license, search)
        manifest = json.loads((args.bundle / 'licenses/source-manifest.json').read_bytes())
        verify_sources(args.sources, search, {'sources/' + item['filename']: item['sha256']
                                              for item in manifest['archives']})
        write_report('windows', counts, [args.installer, args.sources])
    else:
        counts = verify_bundle(args.bundle, ROOT / 'build/pyinstaller/APEPDFStudio',
                               ROOT / 'build/windows/cython', search)
        write_report('windows-bundle', counts, [])


if __name__ == '__main__':
    main()
