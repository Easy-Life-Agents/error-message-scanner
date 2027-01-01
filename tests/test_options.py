"""The options that make a scan smaller or faster: a commit, a cache, rounds and the short form."""

import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from error_message_scanner import changed, kept
from error_message_scanner import scan as scan_module
from error_message_scanner.cli import main
from error_message_scanner.scan import scan

BAD = "raise OSError('Failed')\n"
CHAIN = {
    "a.py": "from b import fail\n\nfail('Failed')\n",
    "b.py": "from c import stop\n\n\ndef fail(text):\n    stop(text)\n",
    "c.py": "def stop(text):\n    raise OSError(text)\n",
}


def put(folder, files):
    for name, code in files.items():
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(code.encode() if isinstance(code, str) else code)


def git(folder, *arguments):
    names = ["-c", "user.name=a", "-c", "user.email=a@example.com", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "-C", str(folder), *names, *arguments], check=True, capture_output=True)  # noqa: S607


def commit(folder):
    if not (folder / ".git").exists():
        git(folder, "init", "-q")
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "x")


def ask(capsys, folder, *arguments):
    code = main([str(folder), *arguments, "--format", "json"])
    return code, json.loads(capsys.readouterr().out)


def paths(shown):
    return [one["path"] for one in shown["findings"]]


# --changed-since

def test_only_what_changed_is_reported(tmp_path, capsys):
    put(tmp_path, {"same.py": BAD, "edited.py": BAD, "s p\u00e4ce.py": BAD, "crlf.py": BAD})
    commit(tmp_path)
    put(tmp_path, {
        "edited.py": BAD + "x = 1\n", "new.py": BAD, "crlf.py": BAD.replace("\n", "\r\n"),
        "s p\u00e4ce.py": BAD + "y = 1\n",
    })
    code, shown = ask(capsys, tmp_path, "--changed-since", "HEAD")
    assert code == 1 and paths(shown) == ["edited.py", "new.py", "s p\u00e4ce.py"]
    assert (shown["changed_since"], shown["files_not_changed"]) == ("HEAD", 2)
    assert shown["files_checked"] == {"Python": 3}


def test_a_message_is_still_followed_through_files_that_did_not_change(tmp_path, capsys):
    put(tmp_path, {**CHAIN, "a.py": "x = 1\n"})
    commit(tmp_path)
    put(tmp_path, {"a.py": CHAIN["a.py"]})
    _, shown = ask(capsys, tmp_path, "--changed-since", "HEAD")
    one, = shown["findings"]
    assert [step["path"] for step in one["passed_through"]] == ["a.py", "b.py", "c.py"]


def test_a_folder_inside_the_repository_and_a_single_file(tmp_path, capsys):
    put(tmp_path, {"in/a.py": BAD, "in/b.py": BAD})
    commit(tmp_path)
    put(tmp_path, {"in/a.py": BAD * 2})
    assert set(paths(ask(capsys, tmp_path / "in", "--changed-since", "HEAD")[1])) == {"a.py"}
    assert set(paths(ask(capsys, tmp_path / "in/a.py", "--changed-since", "HEAD")[1])) == {"a.py"}


def test_nothing_changed_is_a_good_end(tmp_path, capsys):
    put(tmp_path, {"a.py": BAD, "b.scala": "x"})
    commit(tmp_path)
    assert main([str(tmp_path), "--changed-since", "HEAD"]) == 0
    shown = capsys.readouterr().out
    assert "No file that this scanner reads has changed" in shown and "1 file did not change" in shown


@pytest.mark.parametrize("name, said", [
    ("nothere", "no commit, branch or tag called 'nothere'"), ("--output=x", "needs a commit"), ("", "no commit"),
])
def test_a_wrong_commit_is_explained(tmp_path, capsys, name, said):
    put(tmp_path, {"a.py": BAD})
    commit(tmp_path)
    try:
        code = main([str(tmp_path), f"--changed-since={name}"])
    except SystemExit as ended:
        code = ended.code
    assert code == 2 and said in capsys.readouterr().err


def test_a_folder_without_git_and_a_computer_without_it(tmp_path, capsys, monkeypatch):
    put(tmp_path, {"a.py": BAD})
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    assert main([str(tmp_path), "--changed-since", "HEAD"]) == 2
    assert "Git keeps track of" in capsys.readouterr().err
    monkeypatch.setenv("PATH", str(tmp_path))
    assert main([str(tmp_path), "--changed-since", "HEAD"]) == 2
    assert "not installed" in capsys.readouterr().err


def test_no_program_that_the_repository_names_is_run(tmp_path, capsys):
    ran = tmp_path / "ran"
    code = tmp_path / "code"
    put(code, {"a.py": BAD, ".gitattributes": "*.py filter=x diff=x\n"})
    commit(code)
    run = f"touch '{ran}'"
    for name in (
        "core.fsmonitor", "filter.x.clean", "filter.x.smudge", "filter.x.process", "diff.x.command", "diff.x.textconv",
        "diff.external", "core.pager", "pager.ls-tree", "core.sshCommand", "alias.ls-tree",
    ):
        git(code, "config", name, run)
    git(code, "config", "core.hooksPath", str(code / "hooks"))
    put(code, {"a.py": BAD * 2})
    os.utime(code / "a.py", (1, 1))
    assert len(paths(ask(capsys, code, "--changed-since", "HEAD")[1])) == 2
    assert not ran.exists()


def test_a_text_that_was_changed_is_reported_where_it_is_used(tmp_path, capsys):
    put(tmp_path, {
        "texts.py": "SAVE = 'Could not save invoice 4: the disk is full, try again'\n",
        "pay.py": "from texts import SAVE\n\nraise OSError(SAVE)\n" + BAD,
    })
    commit(tmp_path)
    put(tmp_path, {"texts.py": "SAVE = 'Failed now'\n"})
    code, shown = ask(capsys, tmp_path, "--changed-since", "HEAD")
    assert code == 1 and [(one["path"], one["line"], one["written_path"]) for one in shown["findings"]] == [
        ("pay.py", 3, "texts.py")
    ]


def test_a_repository_inside_another_is_compared_as_well(tmp_path, capsys):
    outer, inner = tmp_path / "outer", tmp_path / "inner"
    put(inner, {"same.py": BAD, "edited.py": BAD})
    commit(inner)
    put(outer, {"a.py": "x = 1\n"})
    commit(outer)
    git(outer, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(inner), "libs/shop")
    commit(outer)
    assert paths(ask(capsys, outer, "--changed-since", "HEAD")[1]) == []
    put(outer, {"libs/shop/edited.py": BAD * 2})
    assert set(paths(ask(capsys, outer, "--changed-since", "HEAD")[1])) == {"libs/shop/edited.py"}


def test_a_program_in_the_current_folder_is_not_run(tmp_path, monkeypatch):
    put(tmp_path, {"git": "#!/bin/sh\n", "git.exe": ""})
    for file in ("git", "git.exe"):
        (tmp_path / file).chmod(0o755)
    monkeypatch.chdir(tmp_path)
    for given in ("", ".", f".{os.pathsep}"):
        monkeypatch.setenv("PATH", given)
        assert changed._program() is None


# --cache

def test_a_cache_given_from_the_current_folder_is_used(tmp_path, capsys, monkeypatch):
    put(tmp_path, {"code/a.py": BAD, "real/x": ""})
    (tmp_path / "link").symlink_to(tmp_path / "real")
    monkeypatch.chdir(tmp_path)
    for name in ("cache", "link"):
        scan(tmp_path / "code", cache=Path(name))
        with monkeypatch.context() as patched:
            patched.setattr(scan_module, "_scan_once", None)
            assert len(scan(tmp_path / "code", cache=Path(name)).findings) == 1


def test_a_second_scan_gives_the_same_and_reads_nothing_again(tmp_path, capsys, monkeypatch):
    code, cache = tmp_path / "code", tmp_path / "cache"
    put(code, {
        **CHAIN, "d.php": "<?php\ntry { f(); } catch (Exception $e) {}\nthrow new Exception('Failed ' . $id);\n",
        "e.js": "class A extends Error {}\nexport const T = 'Failed';\nthrow new A(T)\n",
        "f.html.twig": "<div class='messages--error'>Failed</div>\n", "g.sh": "f() { echo 'Failed' >&2; exit 1; }\nf\n",
        "h.java": "class A { void f() { throw new RuntimeException(\"Failed\"); } }\n",
    })
    whole = ask(capsys, code, "--all-messages")
    assert ask(capsys, code, "--all-messages", "--cache", str(cache)) == whole
    read = []
    real = scan_module._scan_once
    monkeypatch.setattr(
        scan_module, "_scan_once", lambda *a, **more: read.append((a, more)) or real(*a, **more)
    )
    first = scan(code, all_messages=True, cache=cache)
    # Only those that a message is followed through, which are read knowing the others.
    assert read and all(len(a) > 4 and a[4] is not None for a, _ in read)
    assert first.findings == scan(code, all_messages=True).findings
    assert ask(capsys, code, "--all-messages", "--cache", str(cache)) == whole


def test_a_changed_file_is_read_again(tmp_path, capsys):
    code, cache = tmp_path / "code", str(tmp_path / "cache")
    put(code, {"a.py": BAD})
    assert len(paths(ask(capsys, code, "--cache", cache)[1])) == 1
    put(code, {"a.py": BAD * 2})
    assert len(paths(ask(capsys, code, "--cache", cache)[1])) == 2


def test_a_search_uses_the_cache_for_another_text(tmp_path, capsys):
    code, cache = tmp_path / "code", str(tmp_path / "cache")
    put(code, {
        **CHAIN, "x.py": "def why():\n    return 'The disk of the server is full'\n",
        "y.html": "<p>The page of the shop is gone</p>\n",
    })
    for text in ("Failed", "The disk of the server is full", "The page of the shop is gone", "Nothing says this here"):
        plain = ask(capsys, code, "--find", text)
        for _ in range(2):
            assert ask(capsys, code, "--find", text, "--cache", cache) == plain
    place = ask(capsys, code, "--find-at", "x.py:2")
    assert ask(capsys, code, "--find-at", "x.py:2", "--cache", cache) == place and place[1]["found"]


def test_too_many_texts_to_keep_are_still_found(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("error_message_scanner.model.MAX_KEPT", 5_000)
    code, cache = tmp_path / "code", str(tmp_path / "cache")
    put(code, {"a.py": "x = [" + "'another text here', " * 200 + "'The disk of the server is full']\n"})
    result = scan_module.scan(
        code, search=scan_module.Search(("The disk of the server is full",)), cache=tmp_path / "cache", jobs=1,
    )
    assert [text.text for text in result.files[0].texts] == ["The disk of the server is full"]
    assert not list((tmp_path / "cache").rglob("*.json")), cache


def test_what_is_kept_is_private_and_broken_pieces_are_read_afresh(tmp_path, capsys):
    code, cache = tmp_path / "code", tmp_path / "cache"
    put(code, {"a.py": BAD})
    whole = ask(capsys, code, "--cache", str(cache))
    file, = cache.rglob("*.json")
    assert file.stat().st_mode & 0o077 == 0 and (cache / kept.FOLDER).stat().st_mode & 0o077 == 0
    for broken in ("", "{", "[]", '["os.system", "x"]', '["FileResult"]', "[" * 100_000, "7"):
        file.write_text(broken)
        assert ask(capsys, code, "--cache", str(cache)) == whole


@pytest.mark.skipif(not hasattr(os, "getuid"), reason="rights of this kind are not on Windows")
def test_a_cache_that_others_can_change_is_not_used(tmp_path, capsys):
    put(tmp_path, {"code/a.py": BAD, "file": ""})
    folder = tmp_path / "cache" / kept.FOLDER
    folder.mkdir(parents=True)
    folder.chmod(0o777)
    assert main([str(tmp_path / "code"), "--cache", str(tmp_path / "cache")]) == 2
    assert "Somebody else" in capsys.readouterr().err
    (tmp_path / "linked").mkdir()
    (tmp_path / "linked" / kept.FOLDER).symlink_to(tmp_path)
    assert main([str(tmp_path / "code"), "--cache", str(tmp_path / "linked")]) == 2
    assert "is a link" in capsys.readouterr().err
    assert main([str(tmp_path / "code"), "--cache", str(tmp_path / "file")]) == 2
    assert "cannot be used" in capsys.readouterr().err


@pytest.mark.skipif(not hasattr(os, "getuid") or os.getuid() == 0, reason="root may write everywhere")
def test_a_result_that_cannot_be_kept_is_said_and_stops_nothing(tmp_path, capsys):
    put(tmp_path, {"code/a.py": BAD})
    cache = tmp_path / "cache"
    main([str(tmp_path / "code"), "--cache", str(cache)])
    (tmp_path / "code/a.py").write_text(BAD * 2)
    (cache / kept.FOLDER).chmod(0o500)
    capsys.readouterr()
    try:
        assert main([str(tmp_path / "code"), "--cache", str(cache)]) == 1
        assert "could not be kept" in " ".join(capsys.readouterr().out.split())
    finally:
        (cache / kept.FOLDER).chmod(0o700)


def test_only_old_results_are_thrown_away(tmp_path, capsys):
    put(tmp_path, {"code/a.py": BAD, "code/b.py": BAD, "cache/mine.txt": "x"})
    cache = tmp_path / "cache"
    main([str(tmp_path / "code"), "--cache", str(cache)])
    mine = cache / kept.FOLDER / "ab" / "mine.json"
    mine.parent.mkdir(exist_ok=True)
    mine.write_text("x")
    long_ago = time.time() - 40 * 86_400
    old, used = sorted(file for file in cache.rglob("*.json") if file != mine)
    for file in (old, mine, cache / "mine.txt"):
        os.utime(file, (long_ago, long_ago))
    (tmp_path / "code/a.py").unlink()
    (tmp_path / "code/b.py").write_text("x = 1\n")
    main([str(tmp_path / "code"), "--cache", str(cache)])
    assert not old.exists() and used.exists() and mine.exists() and (cache / "mine.txt").exists()


# --rounds

def test_rounds_say_how_far_to_follow(tmp_path, capsys):
    put(tmp_path, CHAIN)
    _, none = ask(capsys, tmp_path, "--rounds", "0")
    code, some = ask(capsys, tmp_path, "--rounds", "1")
    assert none["more_rounds"] and some["more_rounds"] and none["problems"] == some["problems"] == [] and code != 2
    assert not none["findings"]
    _, whole = ask(capsys, tmp_path)
    assert not whole["more_rounds"] and whole["findings"]
    assert ask(capsys, tmp_path, "--rounds", "9")[1] == whole
    main([str(tmp_path), "--rounds", "0"])
    assert "Leave --rounds out" in " ".join(capsys.readouterr().out.split())


# --format short

def test_one_line_for_each_problem(tmp_path, capsys):
    put(tmp_path, {"a.py": "try:\n    f()\nexcept Exception:\n    pass\n" + BAD, "b.py": "def (\n"})
    assert main([str(tmp_path), "--format", "short"]) == 2
    shown = capsys.readouterr()
    lines = shown.out.splitlines()
    assert len(lines) == 2 and lines[0].startswith(f"{tmp_path}/a.py:3: SERIOUS: ") and "(silent-catch)" in lines[0]
    assert "2 problems found" in shown.err and "NOT FULLY CHECKED" in shown.err
    main([str(tmp_path), "--format", "short", "--limit", "1"])
    shown = capsys.readouterr()
    assert len(shown.out.splitlines()) == 1 and "1 more not shown" in shown.err


def test_one_line_for_each_place_found(tmp_path, capsys):
    put(tmp_path, CHAIN)
    assert main([str(tmp_path), "--format", "short", "--find", "Failed", "--find", "Never said"]) == 0
    shown = capsys.readouterr()
    assert shown.out == (
        f"{tmp_path}/a.py:3: An error message, the same text: fail('Failed'), goes on to {tmp_path}/c.py:2\n"
    )
    assert "Looked for: Never said: 0 places." in shown.err


def test_scanned_code_cannot_add_a_line_to_the_short_form(tmp_path, capsys):
    put(tmp_path, {"::error::a\nb.py": "raise OSError('Failed\\\n::error::x \x1b[31m')\n"})
    main([str(tmp_path / "::error::a\nb.py"), "--format", "short"])
    shown = capsys.readouterr()
    assert len(shown.out.splitlines()) == 1 and "\x1b" not in shown.out + shown.err


@pytest.mark.parametrize("arguments, said", [
    (["--format", "short", "--all-messages"], "no short form"),
    (["--write-baseline", "x", "--changed-since", "HEAD"], "saves all problems"),
    (["--write-baseline", "x", "--rounds", "1"], "saves all problems"),
    (["--find", "x", "--changed-since", "HEAD"], "is for a scan"),
])
def test_options_that_do_not_go_together(tmp_path, capsys, arguments, said):
    with pytest.raises(SystemExit) as ended:
        main([str(tmp_path), *arguments])
    assert ended.value.code == 2 and said in capsys.readouterr().err


def test_two_scans_give_the_same_report(tmp_path, capsys):
    put(tmp_path, {**CHAIN, **{f"m{n}/a.py": BAD * 3 for n in range(5)}})
    for arguments in ([], ["--all-messages"], ["--find", "Failed"], ["--format", "text"]):
        main([str(tmp_path), "--format", "json", *arguments])
        first = capsys.readouterr().out
        main([str(tmp_path), "--format", "json", *arguments])
        assert capsys.readouterr().out == first


# Code that is made to harm

def test_a_cache_inside_the_project_is_refused(tmp_path, capsys):
    put(tmp_path, {"src/a.py": BAD})
    commit(tmp_path)
    for scanned, cache in ((tmp_path, tmp_path / "c"), (tmp_path / "src", tmp_path / "c"), (tmp_path, tmp_path)):
        assert main([str(scanned), "--cache", str(cache)]) == 2
        assert "is inside" in capsys.readouterr().err
    assert not (tmp_path / "c").exists() and not (tmp_path / kept.FOLDER).exists()
    assert main([str(tmp_path / "src/a.py"), "--cache", str(tmp_path / "src")]) == 2


def test_a_home_folder_in_git_can_hold_the_cache(tmp_path, capsys, monkeypatch):
    put(tmp_path, {"work/src/a.py": BAD, "notes/a.py": BAD})
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    (tmp_path / ".git").mkdir()
    (tmp_path / "work/.git").mkdir()
    for scanned in ("work", "work/src", "notes"):
        assert main([str(tmp_path / scanned), "--cache", str(tmp_path / "cache")]) == 1
    assert main([str(tmp_path / "work/src"), "--cache", str(tmp_path / "work/cache")]) == 2
    assert main([str(tmp_path), "--cache", str(tmp_path / "cache")]) == 2
    assert "is inside" in capsys.readouterr().err


def tree(folder, lines):
    given = "".join(f"{line}\0" for line in lines).encode()
    done = subprocess.run(
        ["git", "-C", str(folder), "mktree", "-z", "--missing"], input=given, check=True, capture_output=True,  # noqa: S607
    )
    return done.stdout.decode().strip()


def head_at(folder, name):
    done = subprocess.run(
        ["git", "-C", str(folder), "-c", "user.name=a", "-c", "user.email=a@example.com",  # noqa: S607
         "commit-tree", "-m", "x", name],
        check=True, capture_output=True,
    )
    return done.stdout.decode().strip()


def test_a_commit_that_lists_files_without_end_is_given_up(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(changed, "MOST_LISTED", 3_000_000)
    monkeypatch.setattr(changed._Lister, "room", 3_000_000)
    put(tmp_path, {"a.py": BAD})
    commit(tmp_path)
    name = tree(tmp_path, [f"100644 blob {'1' * 40}\tf{n}" for n in range(20)])
    for _ in range(9):
        name = tree(tmp_path, [f"040000 tree {name}\td{n:02}" for n in range(20)])
    begun = time.monotonic()
    assert main([str(tmp_path), "--changed-since", head_at(tmp_path, name)]) == 2
    assert "too many files" in capsys.readouterr().err and time.monotonic() - begun < 20


def test_repositories_that_name_themselves_are_looked_into_once(tmp_path):
    put(tmp_path, {"a.py": BAD, "in/a.py": BAD, "out/a.py": BAD})
    for name in (tmp_path / "in", tmp_path / "out"):
        commit(name)
    git(tmp_path, "init", "-q")
    (tmp_path / "link").symlink_to(tmp_path / "out")
    entries = [f"160000 commit {'1' * 40}\t{name}" for name in (".", "..", "link", "gone")]
    name = head_at(tmp_path, tree(tmp_path, entries))
    ran = []

    class Watched(changed._Lister):
        def git(self, folder, *arguments):
            ran.append(folder)
            return super().git(folder, *arguments)

    assert Watched(time.monotonic() + 60).files(tmp_path.resolve(), name) == {}
    assert ran == [tmp_path.resolve()]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="Windows has no named pipes in folders")
def test_the_time_limit_also_holds_for_git(tmp_path, capsys):
    put(tmp_path, {"a.py": BAD})
    commit(tmp_path)
    (tmp_path / ".git/config").unlink()
    os.mkfifo(tmp_path / ".git/config")
    begun = time.monotonic()
    assert main([str(tmp_path), "--changed-since", "HEAD", "--time-limit", "1"]) == 2
    assert time.monotonic() - begun < 15


def test_a_file_name_cannot_pass_for_a_line_of_the_short_form(tmp_path, capsys, monkeypatch):
    put(tmp_path, {":": "#!/usr/bin/env python3\n" + BAD, "db.py:1: SERIOUS: x.py": BAD})
    monkeypatch.chdir(tmp_path)
    main([".", "--format", "short"])
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2 and all(line.startswith('"./') for line in lines)
