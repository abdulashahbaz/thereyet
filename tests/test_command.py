"""Words that mean something to cmd.exe must reach the program as words. All files are throwaway."""
import os
import subprocess
import sys

import pytest

from conftest import YET
from thereyet import command

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")

WORDS = ["a b", "100%", "%PATH%", "a&b", "&echo hacked", "x & echo hacked", "a|b", "a<b", "a>b", "a^b",
         "a^&b", "(x)", "a,b;c=d", "!x!", "%cd:~,1%&echo hacked", "end\\", "a b\\"]
HOSTILE = ["say \"hi\"", '" & echo hacked & "', '"&echo hacked', 'say \\"hi\\"', '\\\\" & echo hacked & \\"', '\\"']


@pytest.fixture(autouse=True)
def only_windows(monkeypatch):
    """Git brings programs called echo and mkdir, which would hide the built-in ones."""
    monkeypatch.setenv("PATH", os.path.join(os.environ.get("SystemRoot", ""), "System32"))


def yet(*words):
    return subprocess.run(YET + list(words), capture_output=True, text=True, timeout=20)


@pytest.mark.parametrize("ending", ["cmd", "bat"])
@pytest.mark.parametrize("word", WORDS + HOSTILE)
def test_batch_files(script, tmp_path, ending, word):
    python, path = script("import sys\nprint(ascii(sys.argv[1:]))")
    (tmp_path / "project" / ("tool." + ending)).write_text('@"%s" "%s" %%*\n' % (python, path))
    assert yet("tool", word, "end").stdout.strip() == ascii([word, "end"])


@pytest.mark.parametrize("word", WORDS + HOSTILE)
def test_scripts_run_with_their_own_program(script, monkeypatch, word):
    """The program for .py is made up here, because not every computer has one."""
    python, path = script("import sys\nprint(ascii(sys.argv[1:]))", "tool.py")
    monkeypatch.setenv("PATHEXT", ".EXE;.CMD;.PY")
    monkeypatch.setattr(command, "_opens_with", lambda extension: '"%s" "%%1" %%*' % python)
    line = command.resolve(["tool", word, "end"])
    assert "cmd.exe" not in line.lower()
    assert subprocess.run(line, capture_output=True, text=True).stdout.strip() == ascii([word, "end"])


def test_a_script_without_a_program_is_refused(tmp_path, monkeypatch):
    (tmp_path / "project" / "tool.zzz").write_text("")
    monkeypatch.setenv("PATHEXT", ".EXE;.ZZZ")
    for words in (["tool", "&echo hacked"], ["tool"]):
        result = yet(*words)
        assert result.returncode == 127 and result.stdout == "" and ".zzz" in result.stderr.lower()


@pytest.mark.parametrize("word", WORDS)
def test_built_ins_print_the_word(word):
    assert yet("echo", word).stdout.strip().strip('"') == word


@pytest.mark.parametrize("word", HOSTILE)
def test_built_ins_refuse_quotes(word):
    result = yet("echo", word)
    assert result.returncode == 127 and result.stdout == "" and "whole line" in result.stderr


@pytest.mark.parametrize("name", ["notes&old.txt", "a b.txt", "100%.txt", "a^b.txt", "a,b.txt", "a;b=c.txt", "%PATHEXT%.txt"])
def test_only_the_named_file_is_deleted(tmp_path, name):
    folder = tmp_path / "project"
    others = ["notes", "old.txt", "a", "b.txt", "c.txt", "100", "ab.txt"]
    for other in others + [name]:
        (folder / other).write_text("throwaway")
    assert yet("del", name).returncode == 0
    assert sorted(p.name for p in folder.iterdir()) == sorted(others)


@pytest.mark.parametrize("words", [("start", "a&echo hacked"), ("call", "x.cmd", "a&echo hacked"),
                                   ("if", "1==1", "echo", "a|b")])
def test_built_ins_that_read_a_line_twice_take_plain_words_only(words):
    result = yet(*words)
    assert result.returncode == 127 and result.stdout == "" and "whole line" in result.stderr


def test_whole_lines_still_work():
    assert yet("echo one&& echo two").stdout.split() == ["one", "two"]
    assert yet("echo one | findstr one && echo two").stdout.split() == ["one", "two"]
    assert yet("(echo bad&exit 1)&& echo two").stdout.split() == ["bad"]
