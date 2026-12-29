#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  python=python3
  if command -v python3.14 >/dev/null 2>&1; then python=python3.14; fi
  "$python" -m venv .venv
fi
if ! .venv/bin/python -c 'import sys; sys.exit(sys.version_info < (3, 14))'; then
  echo 'Recreate .venv with Python 3.14 or later.' >&2
  exit 1
fi
if ! .venv/bin/python -c 'import PySide6, pymupdf, pypdf, pdf2docx, docx, cryptography, ape_pdf_studio; from pypdf.xmp import XmpInformation; from ape_pdf_studio.core.security.policy import configure_parser; configure_parser(); assert tuple(map(int,pypdf.__version__.split("."))) >= (7,4,2); assert tuple(map(int,PySide6.__version__.split("."))) >= (6,12,1); assert tuple(map(int,pymupdf.mupdf_version.split("."))) >= (1,28,7); assert XmpInformation.dc_title.fset is not None' >/dev/null 2>&1; then
  bash build_tools/common/prepare_unix.sh .venv/bin/python --runtime-only
fi
exec .venv/bin/python -m ape_pdf_studio "$@"
