# Build and distribution

All commands below start at the repository root unless stated otherwise.
The packaging implementation is in [build_tools](../../build_tools/README.md).
Document processing stays local. Windows x64 is the verified platform.

The minimum interpreter for source builds is **Python 3.14**, as declared in
[`pyproject.toml`](../../pyproject.toml). Recreate older virtual environments
with a supported interpreter. Windows release builds require the exact CPython
x64 version in [`requirements-release.txt`](../../requirements-release.txt).
The standalone packages include Python.

## Build metadata

Edit only `project.version` and `project.authors[0].name` in
[`pyproject.toml`](../../pyproject.toml) to change the application version
and publisher. Use a three-part numeric version. Run the normal build after
editing these fields. The build refreshes package metadata and generates
`project.json` inside the compiled package for the GUI, CLI and workers.
Windows includes it in the integrity manifest. Inno Setup reads the version
and publisher from the verified application executable. Linux uses the same
values for the Debian package and the application inside the AppImage.

The GitHub repository, Windows registration keys and Linux desktop ID are
stable identifiers. Changing the author leaves them intact. Qt uses the author
as its organization name, which also determines its local data directory.

Native installers compile OpenCV from a versioned source archive after checking
its SHA-256. The wheel is built in a separate temporary virtualenv with Intel
IPP and FFmpeg disabled. Installer builds verify the wheel and retain its build
record. On Windows, run `.venv-build/Scripts/python.exe build_tools/common/build_opencv.py`
before using `-SkipDependencyInstall` with an existing virtualenv.

The frozen packages omit pip installation-origin records (`direct_url.json`)
and replace local PyMuPDF source locations and git diagnostics with neutral
build metadata. Native application compilation maps checkout paths to relative
paths. The Windows MuPDF build trims its source path with MSVC. Linux and macOS
compile MuPDF sources in a temporary directory outside the account's home.
An older cached MuPDF library with a profile path is rebuilt during environment
preparation.

Windows and Linux builds run a local privacy and library audit before copying
the installer to the output directory. It checks build identifiers, local paths,
common credential patterns and private file types in the application, PyInstaller
modules and nested ZIP or DOCX files. It compares compiled modules, dependency
records and native files with their build inputs. The build stops for unknown
components. Review their origin before updating the dependency list in
`build_tools/common/package_audit.py`.

Windows verifies Microsoft runtime DLL signatures and compares the solid Inno
Setup payload with the checked bundle. A change to the Inno archive format
requires reviewing the reader. Linux checks system library ownership with
`dpkg-query`, compares the portable archive and checks the extracted Debian
package and AppImage. The audit verifies the upstream archives by hash and
checks the generated source archive metadata separately.

Find local reports and SHA-256 hashes under `build/privacy-review/`. WSL copies
the Linux report back to the checkout. Keep reports and logs out of release
assets. Compare the report hashes to the exact release files after each build.
These checks cannot establish that every possible personal identifier is absent
or authenticate the original dependency supply chain.

The Linux portable archive and AppImage use neutral ownership metadata. The
AppImage has normalized filesystem timestamps and excludes extended attributes.

## Windows

Install the exact **CPython x64** version in
[`requirements-release.txt`](../../requirements-release.txt), **Inno Setup 7.1.1+**,
and **Visual Studio / Build Tools** with **Desktop development with C++** and a
**Windows SDK**. The scripts do not install system packages or compilers.

Run:

```powershell
.\build_tools\windows\build_installer.bat
```

This prepares `.venv-build`, checks release dependency pins and native MuPDF,
then compiles the app modules into PYD, the AppContainer launcher and native shell
providers. It prepares matching source/license assets, seals application integrity,
builds the three EXEs, verifies the bundle and runs smoke tests before Inno Setup.
The selected application license is retained verbatim. Installer scope detection,
disclaimers and optional Explorer integrations use the same maintained ISS file.

Progress and errors remain in `build/windows-build.log`. Dependency inspection is
recorded in `build/windows-build-environment.json`. Python packages are installed
only in a virtualenv. Corrected MuPDF is built/reused through
`build_tools/windows/build_patched_mupdf.ps1`; an upstream wheel is not substituted.
Existing suitable environments are reused.

### Options

```powershell
# Prepare/check dependencies without compiling the application or installer.
.\build_tools\windows\build_installer.bat -PrepareOnly

# Standalone folder, dependency sources and checks; no Inno Setup required.
.\build_tools\windows\build_installer.bat -BundleOnly

# Reuse a prepared environment without installing dependencies.
.\build_tools\windows\build_installer.bat -SkipDependencyInstall

# Reuse the existing bundle, still checking integrity, versions and smoke tests.
.\build_tools\windows\build_installer.bat -SkipBuild

# Same procedure via Python, or a noninteractive PowerShell call.
.\.venv-build\Scripts\python.exe scripts/build.py --help
.\build_tools\windows\build_windows_installer.ps1 -PythonExe .\.venv-build\Scripts\python.exe
```

`-PythonExe` also accepts `-Python`. A global interpreter is used only to create
the project's virtualenv. The prepared environment must match the pinned CPython
version and x64 architecture. `-SkipDependencyInstall`/`-SkipBuild` fail if the
selected environment needs preparation. `-OfflineSources` reuses verified cached
source archives and fails if any required archive is missing or changed; prepare
dependencies separately before using it for an offline build.

Other options: `-InnoCompiler PATH`, `-DistRoot PATH`, `-LicenseFile PATH`, and
`-SkipSmokeTest` for development builds only. The old `scripts/build_installer.bat`
command forwards to this procedure.

### Outputs and delivery

| Location | Contents |
| --- | --- |
| `dist/APEPDFStudio/` | Standalone GUI, private worker, CLI, sandbox, shell DLL, runtime and legal documents |
| `dist/installer/` | `APEPDFStudio-<version>-Setup-x64.exe` |
| `dist/release/` | Dependency source ZIP, checksums and release notes |
| `build/windows/` | Intermediate native/PYD builds, inventory and smoke reports |
| `.dev-deps/` | Verified source/wheel/model caches and development worker runtime |

Distribute the standalone folder or installer with the matching dependency
source archive and checksums. Tag the exact build commit as `v<version>` so
GitHub's automatic source archive includes the build tools, entry points,
native sources and dependency lock. Keep caches, virtualenvs, compiler
intermediates and personal files outside the release. See
[`SOURCE_CODE.md`](../../SOURCE_CODE.md) and
[`THIRD_PARTY_NOTICES.md`](../../THIRD_PARTY_NOTICES.md).

### Signing

Development builds may be unsigned. An authenticated release requires an existing
code-signing certificate, all smoke checks and the prescribed signing steps:

```powershell
.\build_tools\windows\build_installer.bat -Release -CertificateThumbprint CERTIFICATE_THUMBPRINT
```

No key or password is stored in the repository. `-Release` retains signing of
application/native files, installer and uninstaller, timestamp verification and
integrity verification after signing. `-SkipSmokeTest` is rejected for releases.

## Linux

Build natively on glibc Linux with Python 3.14+, a C/C++ compiler, make, the
Qt desktop libraries, `dpkg-deb`, `squashfs-tools` and a running Docker engine.
The reference build host is Ubuntu 26.04.
The `.deb` records its architecture and the build host's glibc version as the
minimum supported version. For the Qt X11 platform plugin on Ubuntu, install
`libgl1 libegl1 libx11-xcb1 libxcb-cursor0 libxkbcommon-x11-0 libxcb-icccm4
libxcb-keysyms1 libxcb-render-util0 libxcb-xkb1`.

```bash
python3.14 -m venv .venv-build
bash build_tools/common/prepare_unix.sh .venv-build/bin/python
.venv-build/bin/python scripts/build.py
```

The last command forwards to `build_tools/linux/build_linux_installer.sh`.
It creates the `.deb`, `.AppImage` and `.tar.gz` from one Linux bundle and
includes each file in the SHA-256 list. Use `--skip-deb` to build the AppImage
and portable archive. Output is in
`dist/linux/`. The Debian package installs under `/opt/ape-pdf-studio`, adds
the desktop launcher and PDF MIME registration, and provides
`ape-pdf-studio` and `ape-pdf-cli` in the usual command path.

Make the AppImage executable with `chmod +x APEPDFStudio-<version>-linux-<arch>.AppImage`
and run it. Where FUSE is unavailable, use `APPIMAGE_EXTRACT_AND_RUN=1` with
the same command. The AppImage has the same architecture, glibc baseline and
host desktop-library requirements as the Linux bundle used for the `.deb`.
The build compiles the launcher from hash-verified sources in a Docker container
with networking disabled. It checks the extracted AppImage for local build
paths and tests the packaged CLI and PDF workers. The dependency archive stores
the launcher sources and compiler recipe. See the
[relinking instructions](../../SOURCE_CODE.md#rebuild-and-relink-the-appimage-launcher).

For builds from Windows, install Python 3.14+ with `venv`, `rsync` and the Linux
prerequisites in Ubuntu WSL. Ensure Docker is available from WSL. The first
build uses `python3` unless `APE_LINUX_PYTHON` selects another interpreter.

```powershell
.\build_tools\linux\build_linux_installer.bat -Distribution Ubuntu
```

This stages build inputs and a dedicated virtualenv on the Linux filesystem,
then copies the finished files to the Windows checkout's `dist/linux/`.
`-PrepareOnly` prepares the WSL virtualenv without packaging the application.
The script does not install system packages or change another project's venv.

## macOS

Use a Mac with Xcode Command Line Tools and Python 3.14+ of the target
architecture. Apple Silicon and Intel use separate native builds.

```bash
python3.14 -m venv .venv-build
bash build_tools/common/prepare_unix.sh .venv-build/bin/python
.venv-build/bin/python scripts/build.py
```

This invokes `build_tools/macos/build_macos_app.sh`. In `dist/macos/`, the ZIP
contains `APE PDF Studio.app` and the PKG installs it in `/Applications` with a
license page. Optional `--codesign-identity` and `--installer-identity` use
already configured Developer ID certificates. The default app is signed ad hoc
and the PKG is unsigned. Notarization is a separate release step.

## Unix build checks and artifacts

Both flows compile the application modules with Cython, package Python and
Qt, and exercise the frozen CLI, PDF preflight and Qt PDF renderer before
packaging. Both builds produce an environment report and SHA-256 checksums.
For Linux, GitHub generates the application source ZIP from the matching tag.
The local `DependencySources.zip` contains the original OpenCV source used for
that Linux build. The macOS development build includes an application source
ZIP with OpenCV. Prepare and verify
the matching third-party source and notices for the actual build environment
before public distribution. Windows AppContainer and its integrity bootstrap
are Windows-specific. Linux/macOS keep the separate workers and resource limits.
On Linux the renderer limits writable data to 768 MiB and virtual address space
to 48 GiB to accommodate Qt PDF's inaccessible address-space reservation.

The [Linux and macOS installers workflow](../../.github/workflows/unix-build.yml)
can run on demand on native GitHub runners and produces development artifacts.
Source startup remains available through `bash run_linux.sh` and
`bash run_mac.command`.

## Qt PDF provenance for 1.3.2

The Qt PDF and Qt PDF Widgets libraries in the Windows x64 staging bundle,
Linux amd64 `.deb` and Linux x86_64 AppImage match the libraries in the published
`PySide6_Pdf 6.12.0.140` wheels for their respective platforms. The wheel
SHA-256 hashes match the [PyPI release metadata](https://pypi.org/pypi/PySide6-Pdf/6.12.0.140/json).

The Qt SDK snapshot `6.12.0-0-202609281005` links those library builds to the
revisions reported by its Qt PDF SPDX software bills of materials (SBOMs).

| Platform | Qt PDF revision in the SBOM | Wheel comparison with SDK libraries |
| --- | --- | --- |
| Windows x64 | `d505fc23640d2bd6345e6483eb73daf4e19f5829` | Same bytes after excluding the PE checksum, certificate-directory entry and Authenticode certificate table. The CodeView GUIDs and build timestamps also match. |
| Linux x86_64 | `555d9ab0ed0b2d9e89f527b7511ac87d05b848c0` | Identical files and ELF build IDs. |

The [Windows SDK catalog](https://mirrors.ocf.berkeley.edu/qt/online/qtsdkrepository/windows_x86/extensions/qtpdf/6120/61400/msvc2022_64/),
[Linux SDK catalog](https://mirrors.ocf.berkeley.edu/qt/online/qtsdkrepository/linux_x64/extensions/qtpdf/6120/61400/x86_64/)
and [source catalog](https://mirrors.ocf.berkeley.edu/qt/online/qtsdkrepository/all_os/extensions/qtwebengine/6120/61400/src_doc_examples/)
list the 28 September 2026 snapshot on the [Qt mirror network](https://download.qt.io/static/mirrorlist/mirmon/).
Its published source archive is
`6.12.0-0-202609281005qtwebengine-everywhere-src-6.140.0.tar.xz`, with SHA-256
`141e9b230e5ec9ee65a7357ca4b87d702e4badc515289eeade1047a788bb96e7`.
The archived `.tag` matches the public
[`v6.140.0-rc` Qt WebEngine revision](https://github.com/qt/qtwebengine/tree/v6.140.0-rc).
All 1,801 files from that revision's Git export match the corresponding files
in the Qt source archive. The Linux build revision above comes from the SDK
SBOM. Both prepared 1.3.2 `DependencySources.zip` files contain the source
archive with the verified SHA-256.

### Qt PDF with PySide6 6.12.1 on Windows x64

The development environment uses PySide6_Pdf 6.12.1.140. Qt6Pdf.dll and
Qt6PdfWidgets.dll match the [Windows SDK snapshot](https://download.qt.io/online/qtsdkrepository/windows_x86/extensions/qtpdf/6121/61400/msvc2022_64/Updates.xml)
`6.12.1-0-202611261246` after excluding the PE checksum, certificate directory
entry and Authenticode certificate table in memory. The SDK's Qt PDF SPDX file
identifies revision `3a2e0225bb1a65795dcbd4b150279085d19d956a`.
The [source catalog](https://download.qt.io/online/qtsdkrepository/all_os/extensions/qtwebengine/6121/61400/src_doc_examples/extensions.qtwebengine.6121.61400.src/)
lists `6.12.1-0-202611261246qtwebengine-everywhere-src-6.140.0.tar.xz`.
Its SHA-256 is `dcaf1b9e65457ae04d36964676db928e191de4023e56b9001aa1cd0b18c65e69`.
The release tooling pins that archive by both Qt and Qt PDF versions. Recheck
the binaries in each final installer and the corresponding source archives
before publication. The Windows development check does not cover Linux or macOS.

## Verification

The GitHub security workflow uses these same maintained paths. Useful focused
checks from a prepared Windows environment:

```powershell
.\.venv-build\Scripts\python.exe scripts/prepare_build.py --inspect
.\build_tools\windows\build_windows_sandbox.ps1
.\.venv-build\Scripts\python.exe build_tools/checks/test_windows_sandbox.py
.\.venv-build\Scripts\python.exe build_tools/common/compile_app_modules.py
.\.venv-build\Scripts\python.exe build_tools/checks/test_compiled_modules.py
.\.venv-build\Scripts\python.exe scripts/qa/fuzz_security_protocol.py --cases 10000
```

Running a source test, building a local installer and running the GitHub pipeline
are separate checks. Report which were actually performed.
