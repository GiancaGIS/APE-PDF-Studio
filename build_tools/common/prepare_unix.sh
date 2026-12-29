#!/usr/bin/env bash
# Bootstrap only an explicitly selected virtual environment.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
python="${1:?Specify the virtualenv Python}"
cd "$root"
if "$python" -c 'import sys; sys.exit(0 if sys.platform in ("linux", "darwin") and sys.version_info >= (3, 14) and sys.prefix != sys.base_prefix else 1)'; then
    "$python" -m pip install --disable-pip-version-check 'pip>=25.3'
else
    echo 'A Linux/macOS Python 3.14+ virtualenv is required.' >&2
    exit 1
fi
if ! "$python" build_tools/common/release_privacy.py --mupdf-native >/dev/null 2>&1; then
    # The generated C++ bindings can embed the absolute source path in
    # __FILE__. Compile in a private directory outside the user's profile.
    native_work="$(mktemp -d /tmp/ape-mupdf.XXXXXXXX)"
    trap 'rm -rf -- "$native_work"' EXIT
    "$python" build_tools/common/prepare_patched_mupdf.py --build-root "$native_work"
    PIPCL_SHOW_ENV=0 PYMUPDF_SETUP_MUPDF_BUILD="$native_work/mupdf-1.28.7-source" \
        "$python" -m pip wheel --build-constraint requirements-native-build.txt --no-deps \
        --wheel-dir "$native_work/wheels" "$native_work/pymupdf-1.28.2"
    "$python" -m pip install --no-index --no-deps --force-reinstall \
        --find-links "$native_work/wheels" 'pymupdf==1.28.2.post1287'
    "$python" build_tools/common/release_privacy.py --mupdf-native
fi
if [[ "${2:-}" == "--runtime-only" ]]; then
    "$python" -m pip install --disable-pip-version-check -e .
    "$python" build_tools/common/release_privacy.py --mupdf-native
    exit 0
fi
"$python" -m pip install --disable-pip-version-check -e '.[installer,dev]'
"$python" build_tools/common/build_opencv.py
if [[ "$(uname -s)" == Darwin ]]; then
    # PyInstaller converts the repository's PNG master to the bundle's ICNS.
    "$python" -m pip install --disable-pip-version-check Pillow
fi
"$python" -m pip check
