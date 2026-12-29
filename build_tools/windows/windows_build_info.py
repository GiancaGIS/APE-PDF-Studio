"""Validate the build interpreter and return the canonical release version."""
import json
from pathlib import Path
import platform
import struct
import sys

if sys.version_info < (3, 14):
    raise SystemExit("Serve Python 3.14 o successivo.")
if sys.platform != "win32" or struct.calcsize("P") != 8 or platform.machine().lower() not in ("amd64", "x86_64"):
    raise SystemExit("Serve Python Windows x64.")

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root / "build_tools/common"))
from project_metadata import project_identity

project = project_identity(root)
print(json.dumps(project) if "--json" in sys.argv else project["version"])
