"""Public application metadata shared by the Windows and Unix build tools."""
import json
import re
import tomllib


def project_identity(root):
    with (root / "pyproject.toml").open("rb") as stream:
        project = tomllib.load(stream)["project"]
    version = project["version"]
    author = project["authors"][0]["name"]
    if (not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)
            or any(int(part) > 65535 for part in version.split("."))):
        raise ValueError("Invalid project.version in pyproject.toml")
    if not author or author != author.strip() or not author.isprintable() or any(c in author for c in '{}'):
        raise ValueError("Invalid project.authors[0].name in pyproject.toml")
    return {"version": version, "author": author}


def compiled_identity(root, library):
    """Reject packaging stale native modules after editing the project metadata."""
    path = library / "ape_pdf_studio/project.json"
    if json.loads(path.read_bytes()) != project_identity(root):
        raise RuntimeError("Compiled application metadata differs from pyproject.toml")
    return str(path), "ape_pdf_studio"
