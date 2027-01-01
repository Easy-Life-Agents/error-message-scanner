"""Builds the zip that runs without pip: the scanner and the packages it needs, for several systems.

    python tools/build_zip.py --lock    choose the package files on PyPI and record them in packages.json
    python tools/build_zip.py --composer FOLDER
                                        fill a checkout of the Composer package's repository
    python tools/build_zip.py           build dist/error-message-scanner-<version>.zip from the last commit

Each package file is checked against the SHA-256 recorded in packages.json.
The same commit and the same packages.json always give the same zip.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCK = Path(__file__).with_name("packages.json")
CACHE = ROOT / "build" / "packages"
NAME = "error-message-scanner"
MARK = f"{NAME}-packages.txt"
SHIPPED = ("CONTRIBUTING.md", "LICENSE", "README.md", "STANDARD.md", "src")
PYTHONS = ("311", "312", "313", "314")
SYSTEMS = {
    "linux-x86_64-glibc": r"manylinux\w*_x86_64",
    "linux-aarch64-glibc": r"manylinux\w*_aarch64",
    "linux-x86_64-musl": r"musllinux\w*_x86_64",
    "macos-x86_64": r"macosx_\w+_x86_64",
    "macos-aarch64": r"macosx_\w+_arm64",
}
PACKAGES = {
    "tree-sitter": "0.27.0",
    "tree-sitter-python": "0.25.0",
    "tree-sitter-php": "0.26.0",
    "tree-sitter-javascript": "0.25.0",
    "tree-sitter-java": "0.23.5",
    "tree-sitter-kotlin": "1.2.0",
    "tree-sitter-c-sharp": "0.25.2",
    "tree-sitter-cpp": "0.23.4",
    "tree-sitter-c": "0.24.2",
    "tree-sitter-objc": "3.0.2",
    "tree-sitter-go": "0.25.0",
    "tree-sitter-typescript": "0.23.2",
    "tree-sitter-ruby": "0.23.1",
    "tree-sitter-rust": "0.24.2",
    "tree-sitter-bash": "0.25.1",
}
# One fixed date, so that the same content gives the same file.
DATE = (2020, 1, 1, 0, 0, 0)


class BuildError(Exception):
    pass


def fetch(url: str) -> bytes:
    if not url.startswith(("https://pypi.org/", "https://files.pythonhosted.org/")):
        raise BuildError(f"Refusing to download {url}: package files come from PyPI only.")
    try:
        with urllib.request.urlopen(url, timeout=60) as answer:  # noqa: S310
            return answer.read()
    except OSError as error:
        raise BuildError(f"Could not download {url}: {error}. Check the connection and run this again.") from error


def lock() -> None:
    """Records one file for every package, system and Python version."""
    chosen = []
    for package, version in PACKAGES.items():
        files = json.loads(fetch(f"https://pypi.org/pypi/{package}/{version}/json"))["urls"]
        for system, pattern in SYSTEMS.items():
            wheels = [f for f in files if re.search(rf"-{pattern}(\.\w+)*\.whl$", f["filename"])]
            stable = [f for f in wheels if "-abi3-" in f["filename"]]
            found = stable or [f for f in wheels if any(f"-cp{v}-cp{v}-" in f["filename"] for v in PYTHONS)]
            if len(found) != (1 if stable else len(PYTHONS)):
                raise BuildError(f"{package} {version} has {len(found)} files for {system}: the zip would have a gap.")
            chosen += [
                {"package": package, "system": system, "url": f["url"], "sha256": f["digests"]["sha256"]} for f in found
            ]
    LOCK.write_text(json.dumps(chosen, indent=1) + "\n", encoding="utf-8")
    print(f"Recorded {len(chosen)} package files in {LOCK}.")


def package_file(entry: dict) -> bytes:
    kept = CACHE / entry["url"].rsplit("/", 1)[-1]
    data = kept.read_bytes() if kept.is_file() else fetch(entry["url"])
    if hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise BuildError(f"{kept.name} is not the file recorded in {LOCK.name}. Delete {kept} and run this again.")
    if not kept.is_file():
        CACHE.mkdir(parents=True, exist_ok=True)
        kept.write_bytes(data)
    return data


def packages() -> dict[str, bytes]:
    """Every file under `vendor`. The versions for each Python differ only in their compiled part."""
    files: dict[str, bytes] = {}
    licensed = set()
    entries = json.loads(LOCK.read_text(encoding="utf-8"))
    for entry in entries:
        with zipfile.ZipFile(io.BytesIO(package_file(entry))) as wheel:
            for name in wheel.namelist():
                if name.endswith("/") or name.endswith(("/RECORD", "/WHEEL")):
                    continue
                if name.startswith("/") or ".." in name.split("/"):
                    raise BuildError(f"{entry['url']} holds an unsafe path: {name}")
                data, path = wheel.read(name), f"vendor/{entry['system']}/{name}"
                if files.setdefault(path, data) != data:
                    raise BuildError(f"Two files for {entry['package']} disagree about {path}.")
                if re.search(r"\.dist-info/(licenses/)?LICEN[SC]E[^/]*$", name):
                    licensed.add(entry["package"])
                    files[f"vendor/licenses/{entry['package']}.txt"] = data
    unlicensed = sorted(set(PACKAGES) - licensed)
    if unlicensed:
        raise BuildError(f"No licence file came with: {', '.join(unlicensed)}. The zip may not be shared without it.")
    listed = [f"package {name}=={version}" for name, version in PACKAGES.items()]
    pythons = f"Python 3.{PYTHONS[0][1:]} to 3.{PYTHONS[-1][1:]}"
    listed += [f"system {system} ({pythons})" for system in SYSTEMS]
    files[f"vendor/{MARK}"] = ("\n".join(listed) + "\n").encode()
    return files


def committed(*paths: str) -> dict[str, bytes]:
    """The scanner's own files as last committed, so that no unfinished edit is shipped."""
    asked = ["git", "-C", str(ROOT), "archive", "--format=tar", "HEAD", *paths]
    done = subprocess.run(asked, capture_output=True, check=False)  # noqa: S603
    if done.returncode:
        raise BuildError(f"Could not read the last commit: {done.stderr.decode('utf-8', 'replace').strip()}")
    with tarfile.open(fileobj=io.BytesIO(done.stdout)) as archive:
        return {m.name: archive.extractfile(m).read() for m in archive.getmembers() if m.isfile()}


def build() -> Path:
    files = committed(*SHIPPED)
    version = re.search(rb'__version__ = "([^"]+)"', files["src/error_message_scanner/__init__.py"]).group(1).decode()
    files |= packages()
    target = ROOT / "dist" / f"{NAME}-{version}.zip"
    target.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as made:
        for path in sorted(files):
            entry = zipfile.ZipInfo(f"{NAME}/{path}", DATE)
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.create_system = 3
            entry.external_attr = 0o644 << 16
            made.writestr(entry, files[path])
    return target


def fill_composer(folder: Path) -> None:
    """Makes the package's repository hold exactly this version. Its own Git history is left alone."""
    if not (folder / ".git").exists():
        raise BuildError(f"{folder} is not a Git checkout. Clone the package's repository there first.")
    if git(folder, "status", "--porcelain"):
        raise BuildError(f"{folder} has changes that are not committed. Commit them or put them away first.")
    files = committed("LICENSE", "pyproject.toml", "src") | packages()
    own = "tools/composer/"
    files |= {path.removeprefix(own): data for path, data in committed(own.rstrip("/")).items()}
    for tracked in filter(None, git(folder, "ls-files", "-z").split("\0")):
        if tracked not in files:
            (folder / tracked).unlink()
    for path, data in files.items():
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(0o755 if path.startswith("bin/") else 0o644)
    size = sum(map(len, files.values()))
    print(f"Put {len(files)} files, {size:,} bytes, in {folder}. Nothing is committed there yet.")


def git(folder: Path, *asked: str) -> str:
    done = subprocess.run(["git", "-C", str(folder), *asked], capture_output=True, text=True, check=False)  # noqa: S603, S607
    if done.returncode:
        raise BuildError(f"Git could not run {asked[0]} in {folder}: {done.stderr.strip()}")
    return done.stdout


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--lock", action="store_true", help="record the package files to use, from PyPI")
    parser.add_argument("--composer", metavar="FOLDER", type=Path, help="fill this checkout of the Composer package")
    options = parser.parse_args()
    try:
        if options.lock:
            lock()
            return 0
        if options.composer:
            fill_composer(options.composer)
            return 0
        target = build()
    except BuildError as error:
        print(error, file=sys.stderr)
        return 1
    data = target.read_bytes()
    print(f"{target}\n{len(data):,} bytes\nsha256 {hashlib.sha256(data).hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
