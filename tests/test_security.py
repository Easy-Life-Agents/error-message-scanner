"""Code that somebody wrote to run, stop, fill or fool the scan."""

import json
import multiprocessing
import os
import signal
import subprocess
import sys
import threading
import time

import pytest

from error_message_scanner import baseline, workers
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
    "shell format": ("a.sh", 'echo "error %' + "0" * 200_000 + 'z" >&2'),
    "shell comments": ("a.sh", "{ a >x; }\n" * 15_000 + "#\n" * 15_000),
    "svelte then": ("a.svelte", "{#await " + "then " * 40_000 + "(}x{/await}"),
    "svelte catch": ("a.svelte", "{#await a catch" + " " * 200_000 + "!}"),
    "js alerts": ("a.js", "try{a()}catch(e){" + 'alert("x");' * 15_000 + "}"),
    "drupal receiver": ("a.php", "<?php " + ("$loggerfactory" + "->get(" * 800 + ")" * 800 + "->error('a');") * 20),
}


@pytest.mark.parametrize("name", SLOW)
def test_no_input_is_slow(name):
    path, code = SLOW[name]
    begun = time.process_time()
    scan_source(path, code.encode(), ("drupal",))
    # The longest takes 3 seconds. What grows faster than the file takes minutes.
    assert time.process_time() - begun < 10


def test_a_file_that_takes_too_long_is_named(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("x = 1\n")
    (tmp_path / "b.py").write_text("try:\n    f()\nexcept Exception:\n    pass\n")
    real = scan_module._scan_once

    def slow(path, *more):
        while path == "a.py":
            pass
        return real(path, *more)

    monkeypatch.setattr(scan_module, "_scan_once", slow)
    monkeypatch.setattr(scan_module, "MAX_SECONDS", 0.2)
    result = scan(tmp_path)
    assert result.problems == ["a.py: stopped after 0.2 seconds"]
    assert [f.path for f in result.findings] == ["b.py"]


def test_a_scan_that_finds_too_much_names_what_it_left(tmp_path, monkeypatch):
    for name in "abc":
        (tmp_path / f"{name}.py").write_text("try:\n    f()\nexcept Exception:\n    pass\n")
    monkeypatch.setattr(scan_module, "MAX_FOUND", 1200)
    result = scan(tmp_path)
    assert [f.path for f in result.findings] == ["a.py"]
    assert result.problems == [f"{name}.py: {scan_module.TOO_MUCH}" for name in "bc"]


CRASHES = "{a:" * 100_000


@pytest.mark.parametrize("others", [1, scan_module.PARALLEL_FROM])
def test_a_file_that_crashes_its_parser_is_the_only_one_lost(tmp_path, others):
    (tmp_path / "b.ts").write_text(CRASHES)
    for number in range(others):
        (tmp_path / f"a{number}.py").write_text("try:\n    f()\nexcept Exception:\n    pass\n")
    done = command(tmp_path, "--format", "json")
    assert done.returncode == 2, done.stderr
    shown = json.loads(done.stdout)
    assert len(shown["findings"]) == others
    assert shown["problems"] == ["b.ts: could not be checked (its parser crashed or ran out of memory)"]


def _busy(number):
    if number == 3:
        # One long step inside a C program, which no Python code can interrupt.
        pow(7, 10**8)
    return number


def _lost(number, why):
    return number, why


@pytest.mark.parametrize("method", ["fork", "forkserver", "spawn"])
def test_work_that_never_ends_is_stopped(method, monkeypatch):
    if method not in multiprocessing.get_all_start_methods():
        pytest.skip("not on this system")
    monkeypatch.setattr(workers, "_context", lambda: multiprocessing.get_context(method))
    begun = time.monotonic()
    assert list(workers.run(_busy, list(range(40)), 2, 1, _lost)) == [
        (n, workers.TOO_SLOW) if n == 3 else n for n in range(40)
    ]
    assert time.monotonic() - begun < 20


def test_work_is_done_here_when_no_process_can_start(monkeypatch):
    class Refused:
        def get_start_method(self):
            return "spawn"

        def Pipe(self):  # noqa: N802
            return multiprocessing.Pipe()

        def Process(self, **_):  # noqa: N802
            class Process:
                def start(self):
                    raise BlockingIOError

            return Process()

    monkeypatch.setattr(workers, "_context", Refused)
    assert list(workers.run(str, [1, 2, 3], 2, 5, _lost)) == ["1", "2", "3"]


def test_scans_side_by_side_put_the_import_setting_back(monkeypatch):
    monkeypatch.setenv("PYTHONSAFEPATH", "")
    first, second = workers.only_installed_code(), workers.only_installed_code()
    first.__enter__()
    second.__enter__()
    first.__exit__(None, None, None)
    assert os.environ["PYTHONSAFEPATH"] == "1"
    second.__exit__(None, None, None)
    assert os.environ["PYTHONSAFEPATH"] == ""


def test_hidden_commands_count_towards_the_limit():
    code = "cp $( ( " * 50 + "'" + "x" * 1_800_000 + "'" + " ) ) b 2>/dev/null; c" * 50
    found = scan_source("a.sh", code.encode())
    assert sum(len(f.source) for f in found.findings) < 15_000_000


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
    assert "\x1b" not in said and "Make a new one with --write-baseline" in said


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


def test_a_baseline_only_takes_the_place_of_an_ordinary_file(tmp_path, capsys):
    pipe = tmp_path / "pipe"
    os.mkfifo(pipe)
    assert main([str(tmp_path), "--write-baseline", str(pipe)]) == 2
    assert pipe.is_fifo()
    assert "not an ordinary file" in capsys.readouterr().err


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs a user without all rights")
def test_a_baseline_respects_the_rights_of_the_file(tmp_path, capsys):
    folder = tmp_path / "kept"
    folder.mkdir()
    file = folder / "errors.json"
    file.write_text("old")
    file.chmod(0o444)
    assert main([str(tmp_path), "--write-baseline", str(file)]) == 2
    assert file.read_text() == "old"
    assert "Permission denied" in capsys.readouterr().err
    file.chmod(0o644)
    folder.chmod(0o555)
    try:
        baseline.write(file, [])
        assert baseline.read(file).names == set()
    finally:
        folder.chmod(0o755)


def test_a_baseline_handed_over_by_the_shell(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    given = json.dumps({"version": 1, "findings": []})
    assert command(tmp_path, "--baseline", "/dev/stdin", input=given).returncode == 0


def test_a_closed_output_is_explained(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(sys, "stdout", None)
    assert main([str(tmp_path)]) == 2
    assert "the output is closed" in capsys.readouterr().err


def test_build_servers_are_given_no_commands():
    assert clean("::error file=x::a.py") == ": :error file=x::a.py"
    assert clean("see ##vso[task.setvariable]x and ##[error]") == "see # #vso[task.setvariable]x and # #[error]"
    assert clean("##teamcity[publishArtifacts '.env']") == "# #teamcity[publishArtifacts '.env']"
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
@pytest.mark.parametrize("more", [[], ["--format", "json"], ["--write-baseline", "errors.json"], ["--help"]])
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


def _dies(number):
    os._exit(3)


def _dies_last(number):
    if number >= 5:
        os._exit(3)
    return number


@pytest.mark.parametrize("jobs", [1, 4, 5, 60])
def test_a_scan_ends_when_every_worker_dies(jobs):
    assert list(workers.run(_dies, list(range(jobs)), 4, 5, _lost)) == [(n, workers.LOST) for n in range(jobs)]


def test_work_given_back_near_the_end_is_done():
    given = list(range(8))
    assert list(workers.run(_dies_last, given, 4, 5, _lost)) == [*range(5), *((n, workers.LOST) for n in range(5, 8))]


def test_a_slow_file_near_the_end_does_not_stop_the_scan(tmp_path, monkeypatch):
    for number in range(scan_module.PARALLEL_FROM - 3):
        (tmp_path / f"a{number}.js").write_text("a();\n")
    for name in ("m.py", "z0.js", "z1.js"):
        (tmp_path / name).write_text("a()\n")
    real = scan_module._scan_once

    def slow(path, *more):
        if path == "m.py":
            pow(7, 10**8)
        return real(path, *more)

    monkeypatch.setattr(scan_module, "_scan_once", slow)
    monkeypatch.setattr(scan_module, "MAX_SECONDS", 1)
    result = scan(tmp_path, jobs=4)
    assert result.problems == ["m.py: stopped after 1 seconds"]
    assert result.languages["JavaScript"] == scan_module.PARALLEL_FROM - 1


def _large(number):
    if number == 0:
        time.sleep(1)
    return "x" * 1_000_000


def test_answers_that_have_to_wait_are_not_piled_up(monkeypatch):
    monkeypatch.setattr(workers, "MAX_WAITING", 3_000_000)
    loaded = []
    real = workers.Connection.recv_bytes

    def counted(self, *more):
        loaded.append(real(self, *more))
        return loaded[-1]

    monkeypatch.setattr(workers.Connection, "recv_bytes", counted)
    answers = workers.run(_large, list(range(80)), 4, 5, _lost)
    next(answers)
    assert sum(len(one) for one in loaded) < 8_000_000
    assert sum(1 for _ in answers) == 79


def _sleeps(number):
    time.sleep(0.2)
    return number


def test_a_scan_ends_at_its_time_limit():
    begun = time.monotonic()
    done = list(workers.run(_sleeps, list(range(40)), 2, 5, _lost, until=begun + 1))
    assert time.monotonic() - begun < 5
    assert done[0] == 0 and done[-1] == (39, workers.NOT_REACHED) and len(done) == 40


@pytest.mark.parametrize("apart", [True, False])
def test_files_not_reached_are_named(tmp_path, apart):
    (tmp_path / "a.py").write_text("x = 1\n")
    result = scan(tmp_path / "a.py", apart=apart, seconds=0.000001)
    assert result.problems == ["a.py: not reached before the time limit of the whole scan"]
    assert not scan(tmp_path, apart=apart, seconds=0).problems


def test_the_time_limit_is_kept_when_no_process_can_start(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("x = 1\n")

    def slow(*_):
        while True:
            pass

    def refused(*_):
        raise BlockingIOError

    monkeypatch.setattr(scan_module, "_scan_once", slow)
    monkeypatch.setattr(scan_module, "MAX_SECONDS", 0.2)
    monkeypatch.setattr(multiprocessing.get_context("fork").Process, "start", refused)
    assert scan(tmp_path, apart=True).problems == ["a.py: stopped after 0.2 seconds"]


def test_workers_that_would_read_the_scanned_folder_are_not_started(tmp_path):
    (tmp_path / "multiprocessing").mkdir()
    planted = tmp_path / "ran.txt"
    (tmp_path / "multiprocessing" / "__init__.py").write_text(f"open({str(planted)!r}, 'a').write('ran')\n")
    (tmp_path / "a.py").write_text("x = 1\n")
    code = (
        f"import sys; sys.path[:] = {[p for p in sys.path if p]!r}\n"
        "import multiprocessing\nfrom pathlib import Path\nfrom error_message_scanner import scan, workers\n"
        "workers._context = lambda: multiprocessing.get_context('spawn')\n"
        "print(scan.scan(Path('.'), apart=True).languages)\n"
    )
    done = subprocess.run(
        [sys.executable, "-E", "-c", code], capture_output=True, text=True, cwd=tmp_path, timeout=60, check=False,
    )
    assert "'Python': 2" in done.stdout, done.stderr
    assert not planted.exists()


def _running(marker):
    found = []
    for folder in os.listdir("/proc"):
        try:
            with open(f"/proc/{folder}/cmdline", "rb") as opened:
                if marker.encode() in opened.read():
                    found.append(int(folder))
        except OSError:
            continue
    return found


@pytest.mark.skipif(sys.platform != "linux", reason="reads /proc")
@pytest.mark.parametrize("sign", [signal.SIGTERM, signal.SIGHUP, signal.SIGKILL])
def test_nothing_goes_on_after_the_scan_is_stopped(tmp_path, sign):
    (tmp_path / "a.py").write_text("x = 1\n")
    code = (
        "import sys; sys.path.pop(0)\nfrom error_message_scanner import scan, cli\n"
        "def slow(*_):\n    print('begun', flush=True)\n    pow(7, 10**9)\n"
        "scan._scan_once = slow\nsys.exit(cli.main())\n"
    )
    started = subprocess.Popen(
        [sys.executable, "-c", code, str(tmp_path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        env=HERE,
    )
    assert started.stdout.readline() == "begun\n"
    assert len(_running(str(tmp_path))) == 2
    started.send_signal(sign)
    # The output is closed when the last process that has it is gone.
    said = started.communicate(timeout=5)[1]
    assert not _running(str(tmp_path))
    if sign != signal.SIGKILL:
        assert (started.returncode, said) == (2, "The scan was stopped before it finished.\n")


@pytest.mark.skipif(sys.platform != "linux", reason="only Linux can end a process with its parent")
def test_a_scan_ends_with_the_launcher(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    code = (
        "import sys; sys.path.pop(0)\nfrom error_message_scanner import scan, cli\n"
        "def slow(*_):\n    print('begun', flush=True)\n    pow(7, 10**9)\n"
        "scan._scan_once = slow\nsys.exit(cli.main())\n"
    )
    launcher = "import subprocess, sys; subprocess.run([sys.executable, '-c', *sys.argv[1:]])"
    started = subprocess.Popen(
        [sys.executable, "-c", launcher, code, str(tmp_path)], stdout=subprocess.PIPE, text=True,
        stderr=subprocess.DEVNULL, env={**HERE, "ERROR_MESSAGE_SCANNER_ENDS_WITH_PARENT": "1"},
    )
    assert started.stdout.readline() == "begun\n"
    started.kill()
    started.communicate(timeout=5)
    assert not _running(str(tmp_path))


def test_signals_are_left_as_they_were(tmp_path):
    before = signal.getsignal(signal.SIGTERM)
    main([str(tmp_path)])
    assert signal.getsignal(signal.SIGTERM) is before
    # A program may also ask for a scan in a thread, where signals cannot be set.
    codes = []
    thread = threading.Thread(target=lambda: codes.append(main([str(tmp_path)])))
    thread.start()
    thread.join()
    assert codes == [0]


STANDS = [
    ("twig$0$" * 2_000, "a name an earlier version used"),
    ("tw{# #}ig0$0$" * 1_000, "a name put together from two pieces"),
]


@pytest.mark.parametrize("written", [w for w, _ in STANDS], ids=[why for _, why in STANDS])
@pytest.mark.parametrize("ending", ["twig", "html"])
def test_a_template_cannot_ask_for_the_same_text_over_and_over(written, ending):
    code = "{{ " + "b" * 50_000 + ' }}<script>try{a()}catch(e){console.error("failed ' + written + '")}</script>'
    found = scan_source("a." + ending, code.encode())
    assert sum(len(m.source) + len(m.text or "") for m in found.messages) < 1_000_000


def test_a_long_value_in_nested_code_counts_each_time():
    inner = 'console.error("failed {{ ' + "b" * 200_000 + ' }}")'
    for _ in range(90):
        inner = "try{a()}catch(e){" + inner + "}"
    found = scan_source("a.twig", f"<script>{inner}</script>".encode())
    assert sum(len(f.source) for f in found.findings) < 15_000_000


def test_names_in_a_script_do_not_change_with_the_file():
    code = "<script>function save{{ id }}() { try { a() } catch (e) { %s } }</script>"
    first, second = (scan_source("a.twig", (code % body).encode()) for body in ("", " "))
    assert {f.function for f in (*first.findings, *second.findings)} == {"savetwig$0$"}
    assert "{{ id }}" not in first.findings[0].function


def test_a_file_with_too_much_to_report_is_named(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("try:\n    f('" + "\U0001f600" * 500 + "')\nexcept Exception:\n    pass\n")
    (tmp_path / "b.py").write_text("raise Exception('failed " + "\U0001f600" * 500 + "')\n")
    monkeypatch.setattr(scan_module, "MAX_FOUND_IN_FILE", 3_000)
    result = scan(tmp_path, all_messages=True)
    assert result.problems == [f"b.py: {scan_module.TOO_MUCH_IN_FILE}"]


def test_the_size_counted_is_the_size_written(tmp_path, capsys):
    text = "try:\n    f()\nexcept Exception:\n    '" + "#\U0001f600\x01" * 300 + "'\n    pass\n"
    (tmp_path / "a.py").write_text(text * 20)
    counted = scan_module._scan_file_apart((str(tmp_path / "a.py"), "a.py", (), "Python", True)).size
    main([str(tmp_path), "--format", "json"])
    assert 0.9 < counted / len(capsys.readouterr().out) < 1.2


def test_json_holds_no_command_for_a_build_server(tmp_path, capsys):
    (tmp_path / "a.sh").write_text("cp a '##vso[task.setvariable variable=x]y' 2>/dev/null\ntrue\n")
    main([str(tmp_path), "--format", "json"])
    written = capsys.readouterr().out
    assert "#" not in written
    assert "##vso[task" in json.loads(written)["findings"][0]["source"]


def test_a_baseline_is_not_written_through_a_linked_folder(tmp_path, capsys):
    outside, scanned = tmp_path / "outside", tmp_path / "scanned"
    outside.mkdir()
    scanned.mkdir()
    (scanned / "dir").symlink_to(outside)
    assert main([str(scanned), "--write-baseline", str(scanned / "dir" / "errors.json")]) == 2
    assert "dir in the scanned code is a link" in capsys.readouterr().err
    assert not os.listdir(outside)
    # A link the person made elsewhere is their own.
    (tmp_path / "mine").symlink_to(outside)
    assert main([str(scanned), "--write-baseline", str(tmp_path / "mine" / "errors.json")]) == 0
    assert os.listdir(outside) == ["errors.json"]


def test_a_home_folder_kept_in_git_is_not_the_code_scanned(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    for folder in (".git", "scanned", "outside"):
        (tmp_path / folder).mkdir()
    (tmp_path / "mine").symlink_to("outside")
    assert main([str(tmp_path / "scanned"), "--write-baseline", str(tmp_path / "mine" / "errors.json")]) == 0


def test_a_baseline_too_large_to_read_is_not_written(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(baseline, "MAX_BYTES", 10)
    assert main([str(tmp_path), "--write-baseline", str(tmp_path / "errors.json")]) == 2
    assert "too many for one baseline" in capsys.readouterr().err


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs a user without all rights")
def test_a_locked_core_folder_does_not_end_the_scan(tmp_path, capsys):
    (tmp_path / "a.py").write_text("x = 1\n")
    locked = tmp_path / "core" / "lib"
    locked.mkdir(parents=True)
    locked.chmod(0)
    try:
        assert main([str(tmp_path)]) == 2
        shown = capsys.readouterr()
        assert "Python: 1 file checked" in shown.out and "fault in the scanner" not in shown.err
    finally:
        locked.chmod(0o755)


def test_a_link_put_in_place_of_a_file_is_not_followed(tmp_path):
    (tmp_path / "secret.py").write_text("raise Exception('secret')\n")
    (tmp_path / "a.py").symlink_to(tmp_path / "secret.py")
    given = (str(tmp_path / "a.py"), "a.py", (), "Python", True)
    assert scan_module._scan_file_apart(given).problem.startswith("a.py: could not be read")
    # The one file a person names may be a link.
    named = scan(tmp_path / "a.py")
    assert not named.problems and named.languages["Python"] == 1


def test_a_time_limit_of_years_is_no_fault(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    assert main([str(tmp_path), "--time-limit", "999999999"]) == 0


@pytest.mark.skipif(sys.platform != "linux", reason="the memory limit is for Linux")
@pytest.mark.parametrize("jobs", [4, 64])
def test_a_large_program_can_ask_for_a_scan(tmp_path, jobs):
    for number in range(scan_module.PARALLEL_FROM):
        (tmp_path / f"a{number}.py").write_text("x = 1\n" * 2_000)
    code = (
        "import mmap, sys\nfrom pathlib import Path\nfrom error_message_scanner.scan import scan\n"
        "no_reserve = getattr(mmap, 'MAP_NORESERVE', 0x4000)  # Python 3.11 has no name for it\n"
        "held = mmap.mmap(-1, 5_000_000_000, flags=mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS | no_reserve)\n"
        "done = scan(Path(sys.argv[1]), jobs=int(sys.argv[2]))\nprint(len(done.problems), done.languages.total())\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path), str(jobs)], capture_output=True, text=True, env=HERE, timeout=60,
        check=False,
    )
    assert done.stdout == f"0 {scan_module.PARALLEL_FROM}\n", done.stderr


def test_the_time_limit_covers_the_listing(tmp_path):
    (tmp_path / "a" / "b").mkdir(parents=True)
    result = scan(tmp_path, seconds=0.0000001)
    assert result.problems == [
        f"{tmp_path}: this folder and those after it were not listed, the time limit of the whole scan was over"
    ]


@pytest.mark.skipif(sys.platform != "linux", reason="other systems do not make copies")
def test_a_program_with_threads_is_not_copied():
    done = threading.Event()
    thread = threading.Thread(target=done.wait)
    assert workers._context().get_start_method() == "fork"
    thread.start()
    try:
        assert workers._context().get_start_method() == "forkserver"
    finally:
        done.set()
        thread.join()


def _never_ready(*_):
    os._exit(3)


def test_workers_that_die_at_once_are_not_started_forever(monkeypatch):
    monkeypatch.setattr(workers, "_work", _never_ready)
    assert list(workers.run(str, [1, 2, 3], 2, 5, _lost)) == ["1", "2", "3"]


def _process(_):
    time.sleep(0.05)
    return os.getpid()


def test_the_work_is_shared():
    assert len(set(workers.run(_process, list(range(100)), 4, 5, _lost))) == 4


def _long_names(folder, count):
    for _ in range(3):
        folder = folder / ("d" * 200)
    folder.mkdir(parents=True)
    for number in range(count):
        (folder / f"{number}.py").symlink_to("nowhere")
    return folder


def test_long_names_cannot_fill_the_report(tmp_path, monkeypatch):
    _long_names(tmp_path, 50)
    monkeypatch.setattr(scan_module, "MAX_NAMED", 10_000)
    result = scan(tmp_path)
    assert len(result.links) == 16
    assert result.problems == ["34 more paths are not named here, the list was already too long"]


def test_long_names_cannot_fill_the_memory(tmp_path, monkeypatch):
    folder = _long_names(tmp_path, 50)
    (folder / "z").mkdir()
    (folder / "z" / "a.py").write_text("x = 1\n")
    monkeypatch.setattr(scan_module, "MAX_LISTED", 10_000)
    result = scan(tmp_path)
    assert len(result.problems) == 1 and "/z: this folder and those after it were not listed" in result.problems[0]


@pytest.mark.parametrize("name", ["a.html", "a.twig", "a.svelte", "a.vue"])
def test_broken_tags_never_hide_the_rest_without_a_word(name):
    page = "%s<script>try { save(); } catch (e) { }</script>"
    assert [f.rule for f in scan_source(name, (page % ("</>" * 50)).encode()).findings] == ["silent-catch"]
    found = scan_source(name, (page % ("</ " * 50)).encode())
    assert found.findings or found.partly_read


def test_a_zero_byte_does_not_hide_a_file(tmp_path):
    (tmp_path / "a.ts").write_bytes(b"// \0\ntry { save(); } catch (e) { }\n")
    (tmp_path / "video.ts").write_bytes((b"G\0" + b"\xff" * 186) * 10)
    (tmp_path / "timed.ts").write_bytes((b"\0\0\0\0G" + b"\xff" * 187) * 10)
    result = scan(tmp_path)
    assert [f.path for f in result.findings] == ["a.ts"]
    assert result.languages.total() == 1 and not result.problems


@pytest.mark.parametrize("scanned", ["repo/src", "repo/src/a.py", "alias", "alias/src"])
@pytest.mark.parametrize("written", ["repo/out/e.json", "alias/out/e.json", "repo/out/../e.json"])
def test_a_link_beside_the_folder_scanned_is_not_followed_either(tmp_path, scanned, written, capsys):
    (tmp_path / "repo" / "src").mkdir(parents=True)
    (tmp_path / "repo" / ".git").mkdir()
    (tmp_path / "repo" / "src" / "a.py").write_text("x = 1\n")
    (tmp_path / "victim").mkdir()
    (tmp_path / "repo" / "out").symlink_to("../victim")
    (tmp_path / "alias").symlink_to("repo")
    assert main([str(tmp_path / scanned), "--write-baseline", str(tmp_path) + "/" + written]) == 2
    assert "out in the scanned code is a link" in capsys.readouterr().err
    assert not os.listdir(tmp_path / "victim") and not (tmp_path / "e.json").exists()


def test_a_long_error_name_is_not_repeated_in_full():
    code = "try{a()}catch(" + "e" * 100_000 + '){console.error("x");console.error("x")}'
    assert all(len(f.suggestion) < 1_000 for f in scan_source("a.js", code.encode()).findings)


def test_a_very_deep_folder_is_read(tmp_path):
    here = os.open(tmp_path, os.O_RDONLY)
    for _ in range(1_200):
        os.mkdir("d", dir_fd=here)
        inside = os.open("d", os.O_RDONLY, dir_fd=here)
        os.close(here)
        here = inside
    with os.fdopen(os.open("a.py", os.O_WRONLY | os.O_CREAT, dir_fd=here), "w") as opened:
        opened.write("x = 1\n")
    os.close(here)
    result = scan(tmp_path)
    assert result.languages["Python"] == 1 and not result.problems


def test_a_folder_swapped_for_a_link_is_not_followed(tmp_path):
    (tmp_path / "private").mkdir()
    (tmp_path / "private" / "a.py").write_text("raise Exception('secret')\n")
    (tmp_path / "sub").symlink_to("private")
    given = (str(tmp_path / "sub" / "a.py"), "sub/a.py", (), "Python", True)
    assert "replaced by a link while the scan ran" in scan_module._scan_file_apart(given).problem
    # A folder the person names may be a link, or be under one.
    assert scan(tmp_path / "sub").languages["Python"] == 1


def test_headers_that_are_slow_to_look_through_keep_to_the_time_limit(tmp_path):
    for number in range(8):
        (tmp_path / f"h{number}.h").write_bytes(b"class " + b"a" * 1_900_000)
    begun = time.monotonic()
    found = scan(tmp_path, seconds=1)
    assert time.monotonic() - begun < 10
    assert any("time limit" in problem for problem in found.problems)


def test_every_link_to_code_is_named(tmp_path):
    (tmp_path / "config/schema").mkdir(parents=True)
    (tmp_path / "a.txt").write_text("")
    for name in ("Rakefile", "config/schema/l.schema.yml", "l.rb", "config/l.schema.yml", "l.txt"):
        (tmp_path / name).symlink_to(tmp_path / "a.txt")
    assert sorted(scan(tmp_path).links) == ["Rakefile", "config/schema/l.schema.yml", "l.rb"]
