"""APE PDF Studio - a modular desktop PDF application."""


def _identity():
    import sys
    from pathlib import Path

    module = Path(__file__)
    if getattr(sys, "frozen", False) or module.suffix in (".pyd", ".so"):
        # Native builds carry only these public fields next to the compiled package.
        import json
        data = json.loads(module.with_name("project.json").read_bytes())
        return data["version"], data["author"]

    if module.parent.parent.name == "src":
        import tomllib
        try:
            with (module.parents[2] / "pyproject.toml").open("rb") as stream:
                project = tomllib.load(stream)["project"]
            return project["version"], project["authors"][0]["name"]
        except (FileNotFoundError, PermissionError):
            # The development AppContainer can read site-packages but not the checkout root.
            pass

    from importlib.metadata import metadata
    installed = metadata("ape-pdf-studio")
    return installed["Version"], installed["Author"]


__version__, __author__ = _identity()
