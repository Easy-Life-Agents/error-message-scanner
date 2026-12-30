import subprocess
import sys
from importlib.machinery import EXTENSION_SUFFIXES
from pathlib import Path

from error_message_scanner import bundled

SOURCE = Path(bundled.__file__).resolve().parents[1]


def a_zip(folder, system, suffix=EXTENSION_SUFFIXES[0]):
    parser = folder / system / "tree_sitter"
    parser.mkdir(parents=True)
    (parser / f"_binding{suffix}").touch()
    (folder / bundled.MARK).write_text("package tree-sitter==1.2\nsystem linux-x86_64-glibc (Python 3.11 to 3.14)\n")
    return folder


def test_the_folder_for_this_system_is_found(tmp_path):
    vendor = a_zip(tmp_path, bundled.system_name())
    assert bundled.packages_folder(vendor) == tmp_path / bundled.system_name()


def test_another_system_or_python_is_not_used(tmp_path):
    assert bundled.packages_folder(a_zip(tmp_path / "a", "other-system")) is None
    assert bundled.packages_folder(a_zip(tmp_path / "b", bundled.system_name(), ".cpython-20-other.so")) is None


def test_the_vendor_folder_of_another_project_is_left_alone(tmp_path):
    vendor = a_zip(tmp_path, bundled.system_name())
    (vendor / bundled.MARK).unlink()
    assert bundled.packages_folder(vendor) is None


def test_the_names_of_systems(monkeypatch):
    monkeypatch.setattr(bundled.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(bundled.sys, "platform", "darwin")
    assert bundled.system_name() == "macos-aarch64"
    monkeypatch.setattr(bundled.sys, "platform", "linux")
    monkeypatch.setattr(bundled, "_has_glibc", lambda: False)
    assert bundled.system_name() == "linux-aarch64-musl"


def test_missing_packages_are_explained(tmp_path):
    told = bundled.missing_packages(ImportError("No module named 'tree_sitter'"), a_zip(tmp_path, "other-system"))
    for part in (bundled.system_name(), "No module named", "linux-x86_64-glibc", "pip install tree-sitter==1.2"):
        assert part in told


def test_starting_without_the_packages_says_so_and_ends_with_2():
    # -S leaves out every installed package.
    code = (
        f"import sys, runpy; sys.path.insert(0, {str(SOURCE)!r}); "
        "runpy.run_module('error_message_scanner', run_name='__main__')"
    )
    done = subprocess.run([sys.executable, "-S", "-c", code], capture_output=True, text=True, check=False)
    assert (done.returncode, done.stdout) == (2, "")
    assert "Install them with" in done.stderr and "Traceback" not in done.stderr
