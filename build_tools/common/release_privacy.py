"""Keep local build paths out of the frozen payload and verify its contents."""
from __future__ import annotations

import argparse
import ast
import csv
import getpass
import io
from importlib.metadata import distribution
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
from urllib.parse import quote
import zipfile


BUILD_MODULE = 'pymupdf._build'
NATIVE_PROFILE = re.compile(rb'(?i)(?:[a-z]:[\\/]+users[\\/]+|/mnt/[a-z]/users/|/(?:home|Users)/)[\w.-]+[\\/]')
EXECUTABLES = {'apepdfstudio.exe', 'apepdfworker.exe', 'ape-pdf-cli.exe', 'apepdfstudio'}
PRIVATE_FILE = re.compile(
    r'(?i)(?:^|/)(?:\.env(?:\..*)?|\.ssh|\.aws|\.git|id_rsa|id_ed25519|desktop\.ini|thumbs\.db)(?:/|$)'
    r'|\.(?:pfx|p12|key|pem|kdbx|pst|eml|dmp|pdb|sqlite3?|bak|log|pdf|xlsx?|pptx?)$')
SECRET = re.compile(rb'(?:gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{82}|'
                    rb'AKIA[A-Z0-9]{16}|S-1-5-21-(?:\d{6,10}-){3}\d+)(?![\w-])')


def private_identities():
    """Read identifiers locally. Never include the search values in diagnostics."""
    values = {getpass.getuser(), socket.gethostname(), os.getenv('COMPUTERNAME'),
              os.getenv('APE_BUILD_FULL_NAME'), os.getenv('APE_BUILD_EMAIL')}
    if sys.platform == 'win32':
        import ctypes
        display = ctypes.create_unicode_buffer(512)
        size = ctypes.c_ulong(len(display))
        if ctypes.windll.secur32.GetUserNameExW(3, display, ctypes.byref(size)):
            values.add(display.value)
    else:
        import pwd
        values.add(pwd.getpwuid(os.getuid()).pw_gecos.partition(',')[0])
    checkout = os.getenv('APE_PRIVATE_BUILD_ROOT', '')
    match = re.match(r'/mnt/./users/([^/]+)/', checkout, re.I)
    if match:
        values.add(match[1])
    for key in ('user.name', 'user.email'):
        try:
            result = subprocess.run(['git', 'config', '--get', key], capture_output=True, timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if result.returncode == 0:
            values.add(result.stdout.decode('utf-8', 'replace').strip())
    return {v for v in values if v and len(v) >= 5 and v.lower() not in {
        'admin', 'administrator', 'runner', 'runneradmin', 'build', 'builder', 'localhost', 'github'}}


class Identity:
    def __init__(self, value, encoding, letter):
        self.value = value.encode(encoding)
        self.pattern = re.compile(rb'(?<!' + letter + rb')' + re.escape(self.value) + rb'(?!' + letter + rb')')

    def __len__(self):
        return len(self.value) + 4

    def matches(self, normalized):
        return self.value in normalized and self.pattern.search(normalized)


def identity_patterns(values, public_author):
    # Full words avoid flagging an account name that prefixes the public handle.
    words = sorted({v.lower() for v in values if v.casefold() != public_author.casefold()})
    if not words:
        return ()
    result = []
    for encoding in ('utf-8', 'utf-16le', 'utf-16be'):
        letter = {'utf-8': rb'[a-z0-9]', 'utf-16le': rb'[a-z0-9]\x00', 'utf-16be': rb'\x00[a-z0-9]'}[encoding]
        result.extend(Identity(word, encoding, letter) for word in words)
    return tuple(result)


def local_paths(*extra):
    roots = (str(Path.home()), os.environ.get('USERPROFILE'), os.environ.get('APE_PRIVATE_BUILD_ROOT'), *extra)
    paths = set()
    for root in roots:
        if not root or len(root.rstrip('/\\')) < 5:
            continue
        slash = root.rstrip('/\\').replace('\\', '/')
        variants = {slash, quote(slash, safe='/:'), quote(slash, safe='/')}
        if len(slash) > 2 and slash[1] == ':':
            backslash = slash.replace('/', '\\')
            variants.update((backslash, backslash.replace('\\', '\\\\'), '/mnt/' + slash[0].lower() + slash[2:]))
        for name in variants:
            for encoding in ('utf-8', 'utf-16le'):
                paths.add(name.encode(encoding).lower())
                paths.add(name.lower().encode(encoding))
    return tuple(sorted(paths))


def public_build_metadata(source):
    """Retain runtime/version fields while removing source locations and git diagnostics."""
    tree = ast.parse(source)
    replacements = {
        'mupdf_location': 'bundled MuPDF',
        'pymupdf_git_branch': None,
        'pymupdf_git_comment': None,
        'pymupdf_git_diff': None,
        'pymupdf_git_diff_n': 0,
    }
    seen_location = False
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
            if isinstance(target, ast.Name) and target.id in replacements:
                statement.value = ast.Constant(replacements[target.id])
                seen_location |= target.id == 'mupdf_location'
    if not seen_location:
        raise RuntimeError('Unexpected PyMuPDF build metadata format')
    return ast.unparse(tree) + '\n'


def private_metadata(name):
    path = Path(name.replace('\\', '/'))
    return path.name.lower() == 'direct_url.json' and path.parent.name.lower().endswith('.dist-info')


def is_record(name):
    path = Path(name.replace('\\', '/'))
    return path.name.lower() == 'record' and path.parent.name.lower().endswith('.dist-info')


def private_record_entry(name):
    # Editable .pth files and pip launchers outside site-packages embed local paths.
    # Their original hashes would identify files that aren't in the frozen app.
    path = Path(name.replace('\\', '/'))
    return (private_metadata(name) or path.suffix.lower() == '.pth'
            or '..' in path.parts or path.is_absolute())


def public_record(data):
    """Omit both the digest and size of local installation metadata."""
    rows = list(csv.reader(io.StringIO(data.decode('utf-8'), newline=''), strict=True))
    kept = [row for row in rows if not (row and private_record_entry(row[0]))]
    if len(kept) == len(rows):
        return data
    output = io.StringIO(newline='')
    csv.writer(output).writerows(kept)
    return output.getvalue().encode('utf-8')


def public_tar_owner(entry):
    entry.uid = entry.gid = 0
    entry.uname = entry.gname = 'root'
    return entry


def public_tables(pure, datas, directory):
    matches = [(source, kind) for module, source, kind in pure if module == BUILD_MODULE]
    if len(matches) != 1:
        raise RuntimeError('Expected one PyMuPDF build metadata module in the frozen application')
    source, kind = matches[0]
    directory.mkdir(parents=True, exist_ok=True)
    replacement = directory / '_build.py'
    replacement.write_text(public_build_metadata(Path(source).read_text(encoding='utf-8')), encoding='utf-8')
    # A fresh list makes PyInstaller compile this source without using the
    # original Analysis code cache for the private metadata module.
    pure = [(module, src, typecode) for module, src, typecode in pure if module != BUILD_MODULE]
    pure.append((BUILD_MODULE, str(replacement), kind))
    files = []
    for name, src, typecode in datas:
        if private_metadata(name):
            continue
        if is_record(name):
            original = Path(src).read_bytes()
            cleaned = public_record(original)
            if cleaned != original:
                # Never edit the installed distribution or derive output paths from its RECORD.
                target = directory / f'record-{len(files)}.csv'
                target.write_bytes(cleaned)
                src = str(target)
        files.append((name, src, typecode))
    return pure, files


def has_local_path(data, markers):
    normalized = data.lower()
    if any(v in data for v in (b'ghp_', b'gho_', b'ghu_', b'ghs_', b'ghr_', b'github_pat_', b'AKIA', b'S-1-5-21-')):
        if SECRET.search(data):
            return True
    return any(marker in normalized if isinstance(marker, bytes) else marker.matches(normalized)
               for marker in markers)


def file_has_local_path(path, markers):
    overlap = max(128, max(map(len, markers), default=1))
    tail = b''
    with path.open('rb') as stream:
        while chunk := stream.read(1024**2):
            combined = tail + chunk
            if has_local_path(combined, markers):
                return True
            tail = combined[-overlap:] if overlap else b''
    return False


def embedded_findings(path, markers):
    from PyInstaller.archive.readers import CArchiveReader

    archive = CArchiveReader(str(path))
    for name, (_, _, _, _, kind) in archive.toc.items():
        if has_local_path(name.encode(), markers):
            yield 'private archive name'
        if kind == 'z':
            pyz = archive.open_embedded_archive(name)
            for module in pyz.toc:
                payload = pyz.extract(module, raw=True)
                if has_local_path(module.encode(), markers):
                    yield 'PYZ:private module'
                elif payload and has_local_path(payload, markers):
                    yield f'PYZ:{module}'
        elif kind != 'o':
            payload = archive.extract(name)
            if has_local_path(payload, markers):
                yield name
            if name.lower().endswith('.zip'):
                with zipfile.ZipFile(io.BytesIO(payload)) as archive_zip:
                    yield from zip_findings(archive_zip, markers)


def zip_findings(archive, markers, depth=0):
    if depth > 5:
        raise RuntimeError('Nested distribution archive exceeds review depth')
    if has_local_path(archive.comment, markers):
        yield 'archive comment'
    for entry in archive.infolist():
        name = entry.filename
        data = archive.read(entry)
        if (private_metadata(name) or PRIVATE_FILE.search(name) or has_local_path(name.encode(), markers)
                or has_local_path(entry.comment + entry.extra, markers) or has_local_path(data, markers)
                or (is_record(name) and public_record(data) != data)):
            yield 'private RECORD' if is_record(name) else 'private archive entry'
        if data.startswith(b'PK\x03\x04'):
            with zipfile.ZipFile(io.BytesIO(data)) as nested:
                yield from zip_findings(nested, markers, depth + 1)


def check_paths(paths, markers):
    findings = []
    for root in paths:
        if not root.exists():
            raise RuntimeError('Privacy check input is missing: ' + root.name)
        for path in root.rglob('*') if root.is_dir() else (root,):
            name = path.relative_to(root).as_posix() if root.is_dir() else path.name
            if has_local_path(name.encode(), markers):
                findings.append('private filename')
                continue
            if PRIVATE_FILE.search(name):
                findings.append('private file type')
                continue
            if path.is_symlink():
                if has_local_path(os.fsencode(os.readlink(path)), markers):
                    findings.append(name)
                continue
            if not path.is_file():
                continue
            record = path.read_bytes() if is_record(path.as_posix()) else None
            if (private_metadata(path.as_posix()) or file_has_local_path(path, markers)
                    or (record is not None and public_record(record) != record)):
                findings.append(name)
            if path.name.lower() in EXECUTABLES:
                findings.extend(f'{name}:{entry}' for entry in embedded_findings(path, markers))
            elif path.suffix.lower() in ('.zip', '.docx', '.whl'):
                with zipfile.ZipFile(path) as archive:
                    findings.extend(f'{name}:{entry}' for entry in zip_findings(archive, markers))
    if findings:
        raise RuntimeError('Local build information in distribution files: ' + ', '.join(sorted(set(findings))))


def check_mupdf_native():
    import pymupdf

    if pymupdf.mupdf_version != '1.28.7':
        raise RuntimeError('The corrected MuPDF 1.28.7 runtime is required')
    package = distribution('PyMuPDF')
    native = [package.locate_file(name) for name in package.files or ()
              if '.so' in name.name or name.suffix.lower() in ('.dylib', '.dll', '.pyd')]
    if not native:
        raise RuntimeError('PyMuPDF native library files were not found')
    markers = local_paths()
    for path in native:
        check_native_data(path.name, path.read_bytes(), markers)


def check_native_data(name, data, markers):
    if has_local_path(data, markers) or NATIVE_PROFILE.search(data):
        raise RuntimeError('Local build path in PyMuPDF native library: ' + name)


def check_mupdf_wheel(path):
    markers = local_paths()
    with zipfile.ZipFile(path) as wheel:
        native = [name for name in wheel.namelist() if name.lower().endswith(('.pyd', '.dll'))]
        if not native:
            raise RuntimeError('PyMuPDF native library files were not found in the wheel')
        for name in native:
            check_native_data(name, wheel.read(name), markers)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('paths', nargs='*', type=Path)
    parser.add_argument('--mupdf-native', action='store_true', help='check the installed native MuPDF libraries')
    parser.add_argument('--mupdf-wheel', type=Path, help='check the native DLLs in a Windows PyMuPDF wheel')
    parser.add_argument('--quiet', action='store_true', help='report the result only through the exit status')
    args = parser.parse_args()
    if not args.paths and not args.mupdf_native and args.mupdf_wheel is None:
        parser.error('Specify a bundle, archive or installer to verify')
    try:
        if args.mupdf_native:
            check_mupdf_native()
        if args.mupdf_wheel is not None:
            check_mupdf_wheel(args.mupdf_wheel)
        check_paths(args.paths, local_paths())
    except (ImportError, OSError, RuntimeError, ValueError, zipfile.BadZipFile) as exc:
        if not args.quiet:
            print(f'Privacy check failed: {exc}', file=sys.stderr)
        return 1
    if not args.quiet:
        print('Build privacy check passed.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
