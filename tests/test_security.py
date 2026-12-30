"""Code that somebody wrote to run, stop, fill or fool the scan."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from error_message_scanner import baseline
from error_message_scanner import scan as scan_module
from error_message_scanner.cli import main
from error_message_scanner.output import clean
from error_message_scanner.scan import scan, scan_source

HERE = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)}
HERE.pop("PYTHONSAFEPATH", None)
START = "import sys; sys.path.pop(0); from error_message_scanner.cli import main; sys.exit(main())"


def command(*arguments, **options):
    """Runs the scan in a process of its own, started the way pip's command starts it."""
    return subprocess.run(
        [sys.executable, "-c", START, *map(str, arguments)], capture_output=True, text=True, env=HERE,
        timeout=60, check=False, **options,
    )


def test_code_in_the_scanned_folder_never_runs(tmp_path):
    for number in range(scan_module.PARALLEL_FROM + 10):
        (tmp_path / f"a{number}.py").write_text("x = 1\n")
    planted = tmp_path / "ran.txt"
    for name in ("multiprocessing", "error_message_scanner", "tree_sitter"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "__init__.py").write_text(f"open({str(planted)!r}, 'a').write('ran')\n")
    done = command(".", cwd=tmp_path)
    assert done.returncode == 0, done.stderr
    assert not planted.exists()


def test_the_import_setting_is_put_back(tmp_path, monkeypatch):
    for number in range(scan_module.PARALLEL_FROM):
        (tmp_path / f"a{number}.py").write_text("x = 1\n")
    monkeypatch.delenv("PYTHONSAFEPATH", raising=False)
    scan(tmp_path, jobs=2)
    assert "PYTHONSAFEPATH" not in os.environ


GROWING = {
    "php hidden": ("a.php", "<?php " + "@" * 30_000 + "f();"),
    "java chain": ("A.java", "class A { void f() { x" + '.sendError(1,"a")' * 20_000 + "; } }"),
    "php name": ("a.php", "<?php function " + "a" * 100_000 + "() {" + "throw new Exception();" * 2_000 + "}"),
    "python name": ("a.py", "def " + "a" * 200_000 + "():\n" + "    raise Exception()\n" * 5_000),
    "short lines": ("a.php", "<?php " + "@f();" * 300_000),
}


@pytest.mark.parametrize("name", GROWING)
def test_a_small_file_cannot_make_a_huge_report(name):
    path, code = GROWING[name]
    begun = time.process_time()
    found = scan_source(path, code.encode())
    kept = sum(len(f.source) + len(f.function) + len(f.suggestion) + len(f.problem) for f in found.findings)
    assert kept < 40_000_000
    assert time.process_time() - begun < 15


SLOW = {
    "twig newlines": ("a.twig", "<script>try{f()}catch(e){" + "\n" * 200_000 + "}</script>"),
    "js blocks": ("a.js", "{" * 20_000 + 'super("a");' * 20_000),
    "java blocks": ("A.java", "class A { A() " + "{" * 5_000 + 'super("a");' * 5_000),
    "twig box": ("a.twig", "<div role=alert>" + "<b>x" * 200_000),
    "php text": ("a.php", '<?php throw new Exception("' + "\\n" * 400_000 + '");'),
    "drupal receiver": ("a.php", "<?php " + ("$loggerfactory" + "->get(" * 800 + ")" * 800 + "->error('a');") * 20),
}


@pytest.mark.parametrize("name", SLOW)
def test_no_input_is_slow(name):
    path, code = SLOW[name]
    begun = time.process_time()
    scan_source(path, code.encode(), ("drupal",))
    assert time.process_time() - begun < 5


def test_a_file_that_takes_too_long_is_named(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("x = 1\n")
    (tmp_path / "b.py").write_text("try:\n    f()\nexcept Exception:\n    pass\n")
    real = scan_module.scan_source

    def slow(path, *more):
        while path == "a.py":
            pass
        return real(path, *more)

    monkeypatch.setattr(scan_module, "scan_source", slow)
    monkeypatch.setattr(scan_module, "MAX_SECONDS", 0.2)
    result = scan(tmp_path)
    assert result.problems == ["a.py: stopped after 0.2 seconds"]
    assert [f.path for f in result.findings] == ["b.py"]


def test_a_scan_that_finds_too_much_names_what_it_left(tmp_path, monkeypatch):
    for name in "ab":
        (tmp_path / f"{name}.py").write_text("try:\n    f()\nexcept Exception:\n    pass\n")
    monkeypatch.setattr(scan_module, "MAX_FOUND", 100)
    result = scan(tmp_path)
    assert [f.path for f in result.findings] == ["a.py"]
    assert result.problems == [f"b.py: {scan_module.TOO_MUCH}"]


def _end_at_once(jobs):
    os._exit(1)


def test_a_process_that_dies_does_not_end_the_scan(tmp_path, monkeypatch):
    for number in range(scan_module.PARALLEL_FROM):
        (tmp_path / f"a{number}.py").write_text("x = 1\n")
    monkeypatch.setattr(scan_module, "_scan_files", _end_at_once)
    monkeypatch.syspath_prepend(str(Path(__file__).parent))
    result = scan(tmp_path, jobs=2)
    assert len(result.problems) == scan_module.PARALLEL_FROM
    assert "ran out of memory or was stopped" in result.problems[0]


def _pipe(path):
    os.mkfifo(path)


def _device(path):
    path.symlink_to("/dev/zero")


def _deep(path):
    path.write_text("[" * 200_000)


@pytest.mark.parametrize("make", [_pipe, _device, _deep])
@pytest.mark.parametrize("above", [False, True])
def test_a_hostile_composer_file_is_passed_over(tmp_path, make, above):
    inside = tmp_path / "inside"
    inside.mkdir()
    (inside / "a.py").write_text("x = 1\n")
    make((tmp_path if above else inside) / "composer.json")
    done = command(inside)
    assert (done.returncode, done.stderr) == (0, "")


@pytest.mark.parametrize("make", [_pipe, _device, _deep])
def test_a_hostile_baseline_is_refused(tmp_path, make, capsys):
    (tmp_path / "a.py").write_text("x = 1\n")
    make(tmp_path / "errors.json")
    assert main([str(tmp_path / "a.py"), "--baseline", str(tmp_path / "errors.json")]) == 2
    said = capsys.readouterr().err
    assert "errors.json" in said and "Traceback" not in said and "fault in the scanner" not in said


def test_a_baseline_cannot_control_the_terminal(tmp_path, capsys):
    (tmp_path / "errors.json").write_text(json.dumps({"version": "\x1b]0;owned\x07", "findings": []}))
    assert main([str(tmp_path), "--baseline", str(tmp_path / "errors.json")]) == 2
    said = capsys.readouterr().err
    assert "\x1b" not in said and "Write it again" in said


def test_a_baseline_is_not_written_through_a_link(tmp_path, capsys):
    mine = tmp_path / "mine.txt"
    mine.write_text("keep me")
    (tmp_path / "errors.json").symlink_to(mine)
    assert main([str(tmp_path), "--write-baseline", str(tmp_path / "errors.json")]) == 2
    assert mine.read_text() == "keep me"
    assert "is a link" in capsys.readouterr().err


def test_a_baseline_keeps_its_rights_and_leaves_nothing_behind(tmp_path):
    kept = tmp_path / "errors.json"
    baseline.write(kept, [])
    assert kept.stat().st_mode & 0o600 == 0o600
    kept.chmod(0o640)
    baseline.write(kept, [])
    assert kept.stat().st_mode & 0o777 == 0o640
    assert os.listdir(tmp_path) == ["errors.json"]


@pytest.mark.skipif(sys.platform == "darwin", reason="its file names are always UTF-8")
def test_a_name_that_is_not_utf_8_still_gives_readable_json(tmp_path, capsys):
    with open(os.path.join(os.fsencode(tmp_path), b"a\xff.py"), "w") as opened:
        opened.write("try:\n    f()\nexcept Exception:\n    pass\n")
    main([str(tmp_path), "--format", "json"])
    written = capsys.readouterr().out
    assert "\\ud" not in written
    assert json.loads(written)["findings"][0]["path"] == "a\\xff.py"


def test_build_servers_are_given_no_commands():
    assert clean("::error file=x::a.py") == ": :error file=x::a.py"
    assert clean("see ##vso[task.setvariable]x and ##[error]") == "see # #vso[task.setvariable]x and # #[error]"
    assert clean("App\\Log::error ## title") == "App\\Log::error ## title"


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs a user without all rights")
def test_a_locked_folder_is_named(tmp_path, capsys):
    locked = tmp_path / "locked"
    locked.mkdir()
    (locked / "b.py").write_text("x = 1\n")
    try:
        locked.chmod(0o444)
        assert main([str(tmp_path)]) == 2
        assert "NOT CHECKED: locked/b.py: could not be read (Permission denied)" in capsys.readouterr().out
        locked.chmod(0)
        assert main([str(locked / "b.py")]) == 2
        said = capsys.readouterr().err
        assert "could not be opened: Permission denied" in said and "nothing at" not in said
    finally:
        locked.chmod(0o755)


@pytest.mark.skipif(not os.path.exists("/dev/full"), reason="needs a disk that is always full")
@pytest.mark.parametrize("more", [[], ["--format", "json"], ["--write-baseline", "errors.json"]])
def test_a_full_disk_is_explained(tmp_path, more):
    (tmp_path / "a.py").write_text("x = 1\n")
    with open("/dev/full", "w") as full:
        done = subprocess.run(
            [sys.executable, "-c", START, "a.py", *more], stdout=full, stderr=subprocess.PIPE, text=True,
            env=HERE, cwd=tmp_path, timeout=60, check=False,
        )
    assert done.returncode == 2
    assert done.stderr.startswith("The report could not be written: No space left") and "\n" not in done.stderr.strip()


def test_a_fault_never_looks_like_findings(tmp_path, monkeypatch, capsys):
    def broken(*_, **__):
        raise MemoryError

    monkeypatch.setattr("error_message_scanner.cli.scan", broken)
    assert main([str(tmp_path)]) == 2
    assert "fault in the scanner (MemoryError)" in capsys.readouterr().err


@pytest.mark.parametrize("given", ["abc", "-1", "1.5", ""])
def test_a_limit_that_is_no_number_is_explained(tmp_path, given, capsys):
    with pytest.raises(SystemExit) as ended:
        main([str(tmp_path), f"--limit={given}"])
    assert ended.value.code == 2
    assert "is not a whole number of 0 or more" in capsys.readouterr().err
