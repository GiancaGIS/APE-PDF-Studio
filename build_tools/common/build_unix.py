"""Compile, smoke-test and package APE PDF Studio on native Linux or macOS."""
from __future__ import annotations

import argparse
from importlib import metadata
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from xml.etree import ElementTree
import zipfile

from build_appimage import RUNTIME_RECIPE, RUNTIME_RECIPE_FILES, build_appimage, runtime_payload
from build_opencv import source_archive, verify_bundle, verify_installed
import package_audit
from compile_app_modules import compile_modules
from project_metadata import project_identity
from release_privacy import check_mupdf_native, check_paths, local_paths, public_tar_owner

ROOT = Path(__file__).resolve().parents[2]
APP = 'APE PDF Studio'
IDENTIFIER = 'it.giancagis.apepdfstudio'
PACKAGE = 'ape-pdf-studio'


def run(*args, **kwargs):
    print('==>', ' '.join(map(str, args)), flush=True)
    return subprocess.run(list(map(str, args)), check=True, cwd=ROOT, **kwargs)


def version():
    return project_identity(ROOT)['version']


def linux_package(bundle, output, stage, project, machine, *, skip_deb=False):
    app_version = project['version']
    stem = f'APEPDFStudio-{app_version}-linux-{machine}'
    for name, command in (('ape-pdf-studio', ''), ('ape-pdf-cli', ' --ape-cli')):
        launcher = bundle / name
        launcher.write_text('#!/bin/sh\nbase="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)" || exit 1\n'
                            f'exec "$base/APEPDFStudio"{command} "$@"\n', encoding='utf-8')
        launcher.chmod(0o755)
    with tarfile.open(output / (stem + '.tar.gz'), 'w:gz') as archive:
        archive.add(bundle, arcname='APEPDFStudio', filter=public_tar_owner)
    if skip_deb:
        return
    package = stage / 'deb'
    target = package / 'opt/ape-pdf-studio'
    shutil.copytree(bundle, target, symlinks=True)
    for name in ('ape-pdf-studio', 'ape-pdf-cli'):
        wrapper = package / 'usr/bin' / name
        wrapper.parent.mkdir(parents=True, exist_ok=True)
        wrapper.write_text(f'#!/bin/sh\nexec /opt/ape-pdf-studio/{name} "$@"\n', encoding='utf-8')
        wrapper.chmod(0o755)
    desktop = package / 'usr/share/applications' / (IDENTIFIER + '.desktop')
    desktop.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / 'build_tools/linux' / desktop.name, desktop)
    icon = package / 'usr/share/pixmaps' / (IDENTIFIER + '.png')
    icon.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / 'src/ape_pdf_studio/assets/app-icon.png', icon)
    copyright_file = package / 'usr/share/doc' / PACKAGE / 'copyright'
    copyright_file.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / 'LICENSE', copyright_file)
    control = package / 'DEBIAN/control'
    control.parent.mkdir()
    libc = os.confstr('CS_GNU_LIBC_VERSION')
    if not libc or not re.fullmatch(r'glibc [0-9.]+', libc):
        raise RuntimeError('The Linux installer requires a glibc build host.')
    architecture = {'x86_64': 'amd64', 'aarch64': 'arm64'}[machine]
    control.write_text(
        f'Package: {PACKAGE}\nVersion: {app_version}\nArchitecture: {architecture}\n'
        f'Maintainer: {project["author"]}\nSection: graphics\nPriority: optional\n'
        f'Depends: libc6 (>= {libc.split()[1]}), libstdc++6, libgl1, libegl1, libx11-xcb1, libxcb-cursor0, '
        'libxkbcommon-x11-0, libxcb-icccm4, libxcb-keysyms1, libxcb-render-util0, libxcb-xkb1\n'
        'Description: APE PDF Studio\n Local PDF reading and editing application.\n',
        encoding='utf-8')
    installer = output / f'{PACKAGE}_{app_version}_{architecture}.deb'
    run('dpkg-deb', '--root-owner-group', '--build', package, installer)
    run('dpkg-deb', '--info', installer)
    with tempfile.TemporaryDirectory(prefix='deb-privacy-', dir=stage) as extracted:
        run('dpkg-deb', '--raw-extract', installer, extracted)
        check_paths([Path(extracted)], package_audit.markers())
        if package_audit.tree(Path(extracted)) != package_audit.tree(package):
            raise RuntimeError('Debian package differs from the checked staging directory')


def macos_package(bundle, output, stage, app_version, machine, installer_identity):
    stem = f'APEPDFStudio-{app_version}-macOS-{machine}'
    run('codesign', '--verify', '--deep', '--strict', bundle)
    run('ditto', '-c', '-k', '--keepParent', bundle, output / (stem + '.zip'))
    payload = stage / 'applications'
    payload.mkdir()
    run('ditto', bundle, payload / bundle.name)
    component = stage / 'component.pkg'
    run('pkgbuild', '--root', payload, '--install-location', '/Applications',
        '--identifier', IDENTIFIER, '--version', app_version, component)
    distribution = stage / 'Distribution.xml'
    run('productbuild', '--synthesize', '--package', component, distribution)
    resources = stage / 'resources'
    resources.mkdir()
    shutil.copyfile(ROOT / 'LICENSE', resources / 'LICENSE.txt')
    tree = ElementTree.parse(distribution)
    ElementTree.SubElement(tree.getroot(), 'title').text = APP
    ElementTree.SubElement(tree.getroot(), 'license', {'file': 'LICENSE.txt', 'mime-type': 'text/plain'})
    tree.write(distribution, encoding='utf-8', xml_declaration=True)
    sign = ['--sign', installer_identity] if installer_identity else []
    installer = output / (stem + '.pkg')
    run('productbuild', *sign, '--distribution', distribution, '--resources', resources,
        '--package-path', stage, installer)
    if installer_identity:
        run('pkgutil', '--check-signature', installer)


def source_assets(output, target, app_version, machine, opencv, *, appimage=None):
    import pymupdf
    from prepare_release import digest, project_files
    stem = f'APEPDFStudio-{app_version}-{target}-{machine}'
    public = package_audit.DEPENDENCIES | {'ape-pdf-studio', 'altgraph', 'packaging', 'setuptools', 'wheel'}
    inventory = {'platform': platform.platform(), 'python': platform.python_version(), 'OpenCV': opencv,
                 'MuPDF': pymupdf.mupdf_version,
                 'environment': {dist.metadata['Name']: dist.version for dist in metadata.distributions()
                                 if dist.name and re.sub('[-_.]+', '-', dist.name).lower() in public}}
    if appimage is not None:
        _, runtime_sources, provenance = appimage
        inventory['AppImage'] = provenance
    environment = output / (stem + '-build-environment.json')
    environment.write_text(json.dumps(inventory, sort_keys=True, indent=2) + '\n', encoding='utf-8')
    original = source_archive(opencv['recipe'])
    if target == 'linux':
        with zipfile.ZipFile(output / (stem + '-DependencySources.zip'), 'w', zipfile.ZIP_STORED) as archive:
            archive.write(original, f'sources/python/{original.name}')
            if appimage is not None:
                for source in runtime_sources:
                    archive.write(source, f'sources/appimage/{source.name}')
                for name in RUNTIME_RECIPE_FILES:
                    archive.write(RUNTIME_RECIPE / name, f'build-tools/appimage/{name}')
            archive.write(environment, 'linux-build-environment.json')
            archive.writestr('README.md', f'''# APE PDF Studio {app_version} Linux build sources

Get the application and build scripts from GitHub's **Source code (zip)**
for the [matching tag](https://github.com/GiancaGIS/APE-PDF-Studio/archive/refs/tags/v{app_version}.zip).
Place the original OpenCV archive from `sources/python/` in
`.dev-deps/legal/sources/` in the source checkout to rebuild OpenCV.
See `linux-build-environment.json` for the build recipe, versions and hashes.
`sources/appimage/` contains the exact AppImage runtime sources, its libfuse
patches and the pinned libfuse, Squashfuse and Zstandard sources.
`build-tools/appimage/` contains the isolated compiler recipe. See the build
inventory for hashes and compiler packages, and `SOURCE_CODE.md` in the tagged
checkout for rebuild and relinking instructions.
Add the corresponding sources and notices for the other bundled dependencies
before publishing the binaries.
''')
    else:
        with zipfile.ZipFile(output / (stem + '-Source.zip'), 'w', zipfile.ZIP_DEFLATED) as archive:
            prefix = f'APE-PDF-Studio-{app_version}/'
            for path in project_files():
                archive.write(path, prefix + path.relative_to(ROOT).as_posix())
            archive.write(original, prefix + '.dev-deps/legal/sources/' + original.name, zipfile.ZIP_STORED)
    checksums = [f'{digest(path)}  {path.name}' for path in sorted(output.iterdir())]
    (output / (stem + '-SHA256SUMS.txt')).write_text('\n'.join(checksums) + '\n', encoding='ascii')
    if target == 'linux':
        originals = {'sources/python/' + original.name: digest(original)}
        if appimage is not None:
            originals.update({'sources/appimage/' + path.name: digest(path) for path in runtime_sources})
            originals.update({'build-tools/appimage/' + name: digest(RUNTIME_RECIPE / name)
                              for name in RUNTIME_RECIPE_FILES})
        return originals


def build(args):
    target = args.target
    expected_platform = {'linux': 'linux', 'macos': 'darwin'}[target]
    if sys.platform != expected_platform:
        raise RuntimeError(f'{target} packaging must run on its native host.')
    if sys.version_info < (3, 14) or sys.prefix == sys.base_prefix:
        raise RuntimeError('Use a prepared Python 3.14+ virtualenv.')
    machine = platform.machine().lower()
    architectures = {'linux': {'x86_64', 'aarch64'}, 'macos': {'x86_64', 'arm64'}}
    if machine not in architectures[target]:
        raise RuntimeError(f'Unsupported {target} architecture: {machine}')
    if target == 'linux':
        tools = ['docker', 'mksquashfs', 'unsquashfs']
        if not args.skip_deb:
            tools.append('dpkg-deb')
    else:
        tools = ['ditto', 'codesign', 'pkgbuild', 'productbuild', 'pkgutil']
    for tool in tools:
        if not shutil.which(tool):
            raise RuntimeError('Missing native packaging tool: ' + tool)

    import pymupdf
    from ape_pdf_studio import __author__, __version__
    project = project_identity(ROOT)
    app_version = project['version']
    if (__version__, __author__) != (app_version, project['author']) or pymupdf.mupdf_version != '1.28.7':
        raise RuntimeError('Prepare this checkout and corrected MuPDF with prepare_unix.sh.')
    check_mupdf_native()
    opencv = verify_installed()
    work = ROOT / 'build' / target
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='package-', dir=work) as directory:
        stage = Path(directory)
        appimage = runtime_payload(stage, machine, args.jobs) if target == 'linux' else None
        compiled = stage / 'cython'
        compile_modules(compiled, jobs=args.jobs)
        frozen = stage / 'bundle'
        env = {**os.environ, 'APE_BUILD_VERSION': app_version, 'APE_UNIX_COMPILED_DIR': str(compiled),
               'APE_MACOS_CODESIGN_IDENTITY': args.codesign_identity or ''}
        run(sys.executable, '-m', 'PyInstaller', '--noconfirm', '--distpath', frozen,
            '--workpath', stage / 'pyinstaller', ROOT / 'build_tools/common/APEPDFStudio-unix.spec', env=env)
        bundle = frozen / (APP + '.app' if target == 'macos' else 'APEPDFStudio')
        verify_bundle(bundle, opencv)
        executable = bundle / ('Contents/MacOS/APEPDFStudio' if target == 'macos' else 'APEPDFStudio')
        if target == 'linux':
            search = package_audit.markers()
            counts = package_audit.verify_bundle(bundle, stage / 'pyinstaller/APEPDFStudio-unix',
                                                 compiled, search)
        else:
            check_paths([bundle], local_paths())
        run(sys.executable, ROOT / 'build_tools/checks/smoke_unix_bundle.py', executable)
        artifacts = stage / 'artifacts'
        artifacts.mkdir()
        if target == 'macos':
            macos_package(bundle, artifacts, stage, app_version, machine, args.installer_identity)
        else:
            linux_package(bundle, artifacts, stage, project, machine, skip_deb=args.skip_deb)
            build_appimage(bundle, artifacts, stage, app_version, machine, appimage, args.jobs)
        originals = source_assets(artifacts, target, app_version, machine, opencv, appimage=appimage)
        if target == 'linux':
            package_audit.verify_portable(next(artifacts.glob('*.tar.gz')), bundle)
            check_paths(list(artifacts.glob('*.json')), search)
            package_audit.verify_assets(artifacts, search, originals)
            package_audit.write_report('linux', counts, artifacts.iterdir())
        destination = ROOT / 'dist' / target
        destination.mkdir(parents=True, exist_ok=True)
        for path in sorted(artifacts.iterdir()):
            path.replace(destination / path.name)
        print('Packages:', destination, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', choices=['linux', 'macos'])
    parser.add_argument('--python', type=Path, help='Path to the prepared virtualenv interpreter')
    parser.add_argument('--skip-deb', action='store_true', help='Linux only: create the AppImage and portable archive without the .deb')
    parser.add_argument('--jobs', type=int, choices=range(1, 17), default=min(4, os.cpu_count() or 1), metavar='1..16')
    parser.add_argument('--codesign-identity', help='macOS Developer ID Application identity')
    parser.add_argument('--installer-identity', help='macOS Developer ID Installer identity')
    args = parser.parse_args()
    if args.target == 'macos' and args.skip_deb:
        parser.error('--skip-deb applies only to Linux.')
    if args.target == 'linux' and (args.codesign_identity or args.installer_identity):
        parser.error('The selected build option does not apply to this platform.')
    if args.python:
        python = args.python.absolute()
        if python != Path(sys.executable).absolute():
            # Preserve the virtualenv path even when its interpreter is a symlink.
            arguments = [sys.executable, __file__, args.target, '--jobs', str(args.jobs)]
            if args.skip_deb:
                arguments.append('--skip-deb')
            for option, value in (('--codesign-identity', args.codesign_identity), ('--installer-identity', args.installer_identity)):
                if value:
                    arguments.extend((option, value))
            return subprocess.run([str(python), *arguments[1:]], cwd=ROOT).returncode
    try:
        build(args)
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f'Build failed: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
