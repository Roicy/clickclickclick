"""Generate the portable application's dependency notices, entirely offline.

Run .venv/Scripts/python.exe scripts/notices.py <absolute portable directory>
after installing requirements-dev.txt and running npm ci in web/.
"""

import argparse
from importlib import metadata
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
SITE = ROOT / ".venv" / "Lib" / "site-packages"
FILENAME = "THIRD-PARTY-NOTICES.txt"
LICENSE = re.compile(r"^(?:licen[sc]e|notice|copyright|copying)(?:[.\-_]|$)", re.I)


def read(path):
    return path.read_text(encoding="utf-8-sig").strip()


def load_terms(directory):
    """Include third-party notices nested inside wheel license trees."""
    paths = {file for file in directory.iterdir() if file.is_file() and LICENSE.match(file.name)}
    for sub in directory.iterdir():
        if sub.is_dir() and sub.name.lower() == "licenses":
            paths.update(path for path in sub.rglob("*") if path.is_file())
    if not paths:
        raise ValueError(f"Missing license text for {directory.name}")
    return [(file.relative_to(directory).as_posix(), read(file)) for file in sorted(paths)]


def section(name, version, source, terms):
    items = [f"{name} {version}", f"Source: {source}"]
    for filename, text in terms:
        if not text:
            raise ValueError(f"Empty notice for {name}")
        items.append(f"\n[{filename}]\n{text}")
    return "\n".join(items)


def web_packages():
    seen = set()
    lock = json.loads(read(WEB / "package-lock.json"))
    for entry, row in sorted(lock["packages"].items()):
        if not entry or row.get("dev"):
            continue
        folder = (WEB / entry).resolve()
        if not folder.is_relative_to(WEB / "node_modules"):
            raise ValueError("Expected an installed package under web/node_modules")
        installed = json.loads(read(folder / "package.json"))
        name, version = installed["name"], row["version"]
        if installed["version"] != version:
            raise ValueError(f"Run npm ci in web/ to install the locked version of {name}")
        if (name, version) not in seen:
            seen.add((name, version))
            yield section(name, version, f"https://www.npmjs.com/package/{name}/v/{version}",
                          load_terms(folder))


def python_packages():
    # Runtime wheels and PyInstaller's bootloader. The hooks and packaging
    # helpers are included conservatively, even if the freezer strips them.
    required = {}
    for file in ("requirements.txt", "requirements-dev.txt"):
        for line in read(ROOT / file).splitlines():
            spec = line.partition("#")[0].strip()
            if not spec or spec.startswith("-r"):
                continue
            match = re.fullmatch(r"([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+!-]+)", spec)
            if not match:
                raise ValueError(f"Expected a pinned dependency in {file}")
            name, version = match.groups()
            if file == "requirements.txt" or name.lower() == "pyinstaller":
                required[name.lower()] = version
    installed = {}
    for directory in SITE.glob("*.dist-info"):
        dist = metadata.Distribution.at(directory)
        installed[dist.name.lower()] = (dist, directory)
    for helper in ("packaging", "pyinstaller-hooks-contrib", "setuptools"):
        if helper in installed:
            required.setdefault(helper, installed[helper][0].version)
    for name, expected in sorted(required.items()):
        if name not in installed or installed[name][0].version != expected:
            raise ValueError(f"Install {name}=={expected} in the project .venv before packaging")
        dist, directory = installed[name]
        terms = load_terms(directory)
        if name == "setuptools":
            for vendor in sorted((SITE / "setuptools/_vendor").glob("*.dist-info")):
                terms.extend((f"{vendor.name}/{label}", text) for label, text in load_terms(vendor))
        yield section(dist.name, expected, f"https://pypi.org/project/{dist.name}/{expected}/", terms)
    for filename in ("LICENSE_PYTHON.txt", "LICENSE.txt", "LICENSE"):
        path = Path(sys.base_prefix) / filename
        if path.is_file():
            yield section("CPython", sys.version.split()[0], "https://www.python.org/",
                          [(filename, read(path))])
            return
    raise ValueError("No CPython license in the interpreter installation")


def generate():
    if Path(sys.prefix).resolve() != (ROOT / ".venv").resolve():
        raise ValueError("Use the project .venv interpreter")
    sections = [
        "ClickClickClick | Third-party notices\n\n"
        "This document includes production npm packages, Python runtime wheels, "
        "CPython, and the packaging helpers used for the Windows distribution.\n"
        "The Electron and Chromium license files are provided separately in this folder.",
        *web_packages(),
        *python_packages(),
    ]
    report = ("\n\n" + "=" * 76 + "\n\n").join(sections) + "\n"
    if re.search(r"(?i)(?:[a-z]:[\\/](?:Users|Program Files)|/home/[^/]+/|/Users/[^/]+/|"
                 r"-----BEGIN [A-Z ]*PRIVATE KEY-----|github_pat_|ghp_[0-9a-z]{20,})", report):
        raise ValueError("Unexpected local paths or private data in notices")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    destination = parser.parse_args().directory
    if not destination.is_absolute() or not destination.is_dir():
        parser.error("Supply an existing absolute portable directory")
    target = destination / FILENAME
    if target.is_symlink():
        parser.error("The output file must not be a symbolic link")
    report = generate()
    target.write_text(report, encoding="utf-8", newline="\n")
    print(f"Generated {FILENAME} ({len(report.encode('utf-8'))} bytes).")


if __name__ == "__main__":
    main()
