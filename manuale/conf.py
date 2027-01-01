"""Manuale d'uso di Timone (Read the Docs): Sphinx + MyST, come quello di Tana."""

import tomllib
from pathlib import Path

_pyproject = tomllib.loads((Path(__file__).parent.parent / "pyproject.toml").read_text())
release = _pyproject["project"]["version"]
version = ".".join(release.split(".")[:2])

project = "Timone – Manuale d'uso"
copyright = "AGESCI Campania"
author = "AGESCI Campania"
language = "it"

extensions = ["myst_parser"]
source_suffix = {".md": "markdown"}
exclude_patterns = ["_build"]
myst_heading_anchors = 3

html_theme = "furo"
html_title = f"Timone {release} – Manuale d'uso"
html_theme_options = {
    "light_css_variables": {"color-brand-primary": "#6F2C91", "color-brand-content": "#6F2C91"},
    "dark_css_variables": {"color-brand-primary": "#c9a0e0", "color-brand-content": "#c9a0e0"},
}

latex_documents = [("index", "timone-manuale.tex", project, author, "manual")]
