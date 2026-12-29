# Corresponding source and rebuilding APE PDF Studio

Copyright (C) 2027 GiancaGIS. APE PDF Studio is licensed under AGPL-3.0-only.

The **same GitHub release as the Windows and Linux installers** provides the
application source through **Source code (zip)** at no additional charge.
GitHub generates this archive from the `v<version>` tag. It contains the
application, native shell extension, artwork, build scripts, tests, license
texts and exact dependency lock from the build's source commit.

The Windows release files include the following.

- `APEPDFStudio-<version>-DependencySources.zip`: original source distributions
  of runtime/build dependencies, Qt, PySide/Shiboken, Qt PDF/WebEngine/PDFium,
  CPython and the OCR data. Includes separate MuPDF and its third-party sources.
  Also includes native OpenSSL, Rust crates, XML/XSLT libraries, the exact
  OpenBLAS/LAPACK commit and Windows build patches, and CPython's native externals.
- `APEPDFStudio-<version>-SHA256SUMS.txt`: hashes of the release assets.

The installed `licenses/source-manifest.json` records each upstream archive's
filename, version, URL and SHA-256, plus the application source file hashes.
`licenses/dependency-manifest.json` identifies the packages used for that build.
It also records native versions independently of their Python bindings.
The dependency ZIP also contains both manifests. Download the tagged source
and dependency archive belonging to your installer version.

For Linux, use the same tagged application source with the matching
`APEPDFStudio-<version>-linux-<architecture>-DependencySources.zip`. Its
source records identify any dependency archives shared with Windows.
For an AppImage build, the archive also includes the exact type-2 runtime,
libfuse, Squashfuse and Zstandard sources and the container build recipe.
The AppImage contains the upstream license notices and the provenance record.
For macOS development packages, see the source ZIP and build environment
inventory. Build instructions are in the [native build guide](docs/distribution/README.md).

## Rebuild and relink the AppImage launcher

Unpack the matching Linux `DependencySources.zip` and run these commands from
the extracted directory on Linux with Docker available. The compiler uses a
Debian base image pinned by digest. The build inventory records the compiler
packages, source hashes and launcher hash used for the release.

```bash
cp build-tools/appimage/build-runtime.sh sources/appimage/
mkdir -p runtime-out
docker build -t ape-appimage-builder build-tools/appimage
docker run --rm --network none --read-only --cap-drop ALL \
  --security-opt=no-new-privileges --tmpfs /tmp:rw,exec -e HOME=/tmp \
  --user "$(id -u):$(id -g)" \
  -v "$PWD/sources/appimage:/inputs:ro" -v "$PWD/runtime-out:/out" \
  ape-appimage-builder sh /inputs/build-runtime.sh 4
```

To test a modified libfuse, unpack `fuse-3.15.0.tar.xz`, edit the source, and
repack it under the same filename and top-level directory before running the
recipe. The recipe applies the runtime project's mount patch from the type-2
source archive. Keep that patch applicable to your changes.

To use the rebuilt launcher, extract the distributed AppImage with
`--appimage-extract`. Recompress `squashfs-root` and join it to the launcher.
The original AppImage remains available alongside the rebuilt copy.

```bash
SOURCE_DATE_EPOCH=0 mksquashfs squashfs-root payload.squashfs \
  -noappend -all-root -no-xattrs -comp zstd
cat runtime-out/runtime payload.squashfs > APEPDFStudio-rebuilt.AppImage
chmod +x APEPDFStudio-rebuilt.AppImage
```

## Rebuild the application on Windows x64

1. Unpack GitHub's **Source code (zip)** from the matching version tag. Install the CPython version recorded in
   `dependency-manifest.json` (the current release uses Python 3.14.11 x64).
2. Install Visual Studio/Build Tools with Desktop development with C++, x64
   MSVC and Windows SDK; install Inno Setup 6.3 or later to build the installer.
   These are separately available system/build tools, not application code.
3. In PowerShell, from the unpacked project root:

   ```powershell
   py -3.14 -m venv .venv-build
   .\build_tools\windows\build_patched_mupdf.ps1 -PythonExe .\.venv-build\Scripts\python.exe
   .\.venv-build\Scripts\python.exe -m pip install --find-links .dev-deps/patched-wheels -r requirements-release.txt
   .\.venv-build\Scripts\python.exe -m pip install --no-build-isolation --no-deps -e .
   .\.venv-build\Scripts\python.exe build_tools/common/build_opencv.py
   .\build_tools\windows\build_windows_installer.ps1 -PythonExe .\.venv-build\Scripts\python.exe -SkipDependencyInstall
   ```

   The dependency lock fixes package versions. Network access is needed to
   retrieve packages and verify upstream source archives on the first build.
   To reuse release source archives offline, unpack `sources/` from the
   dependency ZIP into `.dev-deps/legal/sources/`, retain the source manifest
   and run `build_tools/common/prepare_release.py --seed-source-manifest source-manifest.json`
   before using `-OfflineSources` with the installer build script.

4. The application folder is produced under `dist/APEPDFStudio/`. The installer
   is under `dist/installer/`; source assets are under `dist/release/`.

The Windows build compiles every `src/ape_pdf_studio/**/*.py` module with Cython
and MSVC into `.pyd` files under `build/windows/cython/lib`. Cython's exact
version is pinned in the release requirements; its source and license accompany
the dependency archive. PyInstaller analyzes the original imports but ships our
compiled extensions instead of Python source/bytecode modules. Minimal EXE entry
points and the pre-import integrity bootstrap remain inside the EXEs.

The native packaging flows build OpenCV from the verified upstream Python
source distribution using `build_tools/common/build_opencv.py`. The recipe
disables Intel IPP and FFmpeg, keeps the image-processing modules used by the
application, and removes private paths from the native build report. The
inventory records the source archive hash, CMake options and extension hash.
On Linux, the dependency archive contains the original OpenCV source
distribution under `sources/python/`. Place it in `.dev-deps/legal/sources/`
of the tagged application checkout to reuse it. The macOS development source
ZIP includes it in this cache directory.

`build_tools/common/prepare_bundle_integrity.py` generates the application hash manifest
and the digest embedded in each launcher. Modified builds regenerate both;
there is no secret key or prohibition on rebuilding. The manifest seals only
APE's own modules/resources and native isolation/Explorer adapters. It does not
pin third-party DLLs or prevent compatible Qt/PySide replacements. Source edits
are unrestricted in development. Installer read-only attributes on our files
are reversible and are handled during upgrades/uninstall. The verifier detects
basic changes, not an attacker who can patch or replace the launcher itself.
Signed releases sign our PYDs and native helpers before sealing, and sign the
final EXEs/installer afterward without changing already sealed binaries.

Install optional development dependencies to run the supplied tests:
`python -m pip install pytest` then `python -m pytest -q`.

## Rebuild or replace third-party libraries

Upstream archives contain their own build systems, configuration files and
instructions. Their original directory structures and licenses are preserved.
Unpack both the PyMuPDF and MuPDF archives before building. Qt's full source and the separately versioned Qt PDF/WebEngine
archive cover native Qt DLLs and PDFium/Chromium; the PySide archive covers
bindings and Shiboken.

- Qt: https://doc.qt.io/qt-6/windows-building.html
- Qt for Python: https://doc.qt.io/qtforpython-6/building_from_source/index.html
- Qt PDF/WebEngine: https://wiki.qt.io/QtWebEngine/Qt6Build
- PyMuPDF: https://pymupdf.readthedocs.io/en/latest/installation.html

Use the source manifest's **exact versions** and the appropriate upstream
Windows build instructions. Wheels built from modified sources can be installed
in the build environment before rebuilding APE. To replace compatible Qt/PySide
libraries in an installed copy, close APE and the relevant Explorer preview
processes, back up the installation and replace libraries under
`_internal/PySide6/` and `_internal/shiboken6/`. The app has no library-signature
check that prevents replacement. For incompatible ABI changes, rebuild the
application and bindings together. Users retain the LGPL rights to modify,
relink, run replacement libraries and reverse engineer for debugging them.

## Redistributing a release

Publish the installer and matching dependency archive on the release tagged
`v<version>`. Tag the exact commit used for the build and retain all relevant
copyright and license notices. Preserve the tags and dependency assets so
recipients of older installers can still obtain their corresponding source.
See the [build and distribution guide](docs/distribution/README.md#windows).
