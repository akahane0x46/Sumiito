"""Collect dependency notices for the selected platform using only installed files."""

from __future__ import annotations

import json
import platform
import re
import sys
import sysconfig
import tomllib
from importlib.metadata import distribution
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

NOTICE = re.compile(r"^(?:licen[cs]e|copying|notice|authors)(?:[._-]|$)", re.IGNORECASE)


def _python_distributions(root: Path, desktop: bool):
    config = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    queue = [*config["dependencies"], "pyinstaller", "awscrt"]
    if desktop:
        queue += config["optional-dependencies"]["gui"]
        if sys.platform == "linux":
            queue += ["PyGObject", "pycairo"]
    seen = set()
    while queue:
        requirement = Requirement(queue.pop())
        name = canonicalize_name(requirement.name)
        if name in seen or (requirement.marker and not requirement.marker.evaluate()):
            continue
        seen.add(name)
        package = distribution(name)
        yield package
        queue += package.requires or []


def _read(path):
    return path.read_text(encoding="utf-8", errors="replace").strip()


def notices(root: Path, desktop: bool) -> str:
    sections = ["Sumiito dependency notices\nIncludes native build support libraries and their notices."]
    stdlib, prefix = Path(sysconfig.get_path("stdlib")), Path(sys.base_prefix)
    python_license = next(
        (
            p
            for p in [prefix / "LICENSE.txt", prefix / "LICENSE_PYTHON.txt", stdlib / "LICENSE.txt"]
            if p.is_file()
        ),
        None,
    )
    version = platform.python_version()
    info = _read(python_license) if python_license else f"https://docs.python.org/{version}/license.html"
    sections.append(f"Python {version}\n{info}")
    for package in sorted(_python_distributions(root, desktop), key=lambda pkg: pkg.name.lower()):
        title = f"{package.name} {package.version}"
        files = [f for f in package.files or [] if NOTICE.match(f.name) and f.locate().is_file()]
        statements = [_read(f.locate()) for f in files]
        if not statements:
            metadata = package.metadata
            statements.extend(
                item
                for item in (
                    metadata.get("License-Expression"),
                    metadata.get("License"),
                    metadata.get("Author"),
                    f"https://pypi.org/project/{package.name}/{package.version}/",
                )
                if item
            )
            if canonicalize_name(package.name) == "proxy-tools":
                # The wheel advertises MIT but ships a BSD source attribution and no license file.
                statements.append(_read(package.locate_file("proxy_tools/__init__.py")).split('"""')[1])
            print(f"License file missing, review metadata before distribution: {title}")
        sections.append(title + "\n" + "\n\n".join(statements))

    if desktop:
        frontend = root / "frontend"
        packages = json.loads(_read(frontend / "package-lock.json"))["packages"]
        for key, package in packages.items():
            if not key or package.get("dev"):
                continue
            folder = frontend / key
            files = [p for p in sorted(folder.iterdir()) if NOTICE.match(p.name) and p.is_file()]
            if not files:
                raise ValueError(
                    f"Missing npm license file for {key}. Please check the installed package."
                )
            title = f"{key.split('node_modules/')[-1]} {package['version']}"
            sections.append(title + "\n" + "\n\n".join(map(_read, files)))
    return ("\n\n" + "-" * 72 + "\n\n").join(sections) + "\n"
