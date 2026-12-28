"""Inside a terminal: colours, prompts and Ctrl+C work, and the bar leaves nothing behind."""
import json
import os
import re
import subprocess
import sys

import pytest

from conftest import YET

STEPS = """
import sys, time
print("\\x1b[32mgreen\\x1b[0m", flush=True)
for i in range(30):
    print("step", i, flush=True)
    time.sleep(0.05)
sys.exit(3)
"""


def test_screen_is_the_same_and_the_bar_is_gone(window, script):
    argv = script(STEPS)
    plain = window(argv)
    for _ in range(3):
        wrapped = window(YET + argv)
        assert wrapped.code == plain.code == 3
        assert wrapped.lines() == plain.lines()
    assert b"\x1b[32mgreen" in wrapped.output()


def test_learning_first_then_a_bar(window, script):
    argv = script(STEPS.replace("sys.exit(3)", ""))
    first, second = window(YET + argv), window(YET + argv)
    assert first.bars() and all("learning" in bar for bar in first.bars())
    assert any("left" in bar and "%" in bar for bar in second.bars())
    assert not any("learning" in bar for bar in second.bars())


def test_the_bar_follows_the_output_and_not_the_clock(window, script, tmp_path):
    """The first run downloads for 4 s, the second one skips that. A bar that only looks at the
    clock would say that a third is done and 4 s are left when the second run ends."""
    argv = script("import time, os\nprint('download', flush=True)\n"
                  "time.sleep(0.2 if os.path.exists('cache') else 4)\nprint('build', flush=True)\n"
                  "time.sleep(1.8)\nprint('done')")
    window(YET + argv)
    (tmp_path / "project" / "cache").write_text("")
    last = window(YET + argv).bars()[-1]
    assert int(re.search(r"(\d+)%", last).group(1)) > 55 and "1 s left" in last, last


def test_it_never_claims_99_percent_when_it_is_late(window, script):
    argv = script("import time, sys\nprint('go', flush=True)\n"
                  "time.sleep(4 if len(sys.stdin.readline()) > 2 else 1)")
    window(YET + argv, keys=[(b"go", b"\r")])
    late = window(YET + argv, keys=[(b"go", b"slow\r")]).bars()
    assert "over the usual" in late[-1] and "%" not in late[-1]


def test_programs_see_a_terminal(window, script):
    argv = script("import sys, os\n"
                  "print([s.isatty() for s in (sys.stdin, sys.stdout, sys.stderr)], *os.get_terminal_size())")
    assert window(YET + argv, 80, 20).lines() == ["[True, True, True] 80 19"]


def test_prompts_and_typing(window, script):
    argv = script("name = input('your name? ')\nprint('hello', name)")
    shown = window(YET + argv, keys=[(b"your name?", b"Ada\r")]).lines()
    assert shown == ["your name? Ada", "hello Ada"]


def test_hidden_input(window, script):
    argv = script("import getpass\nprint(len(getpass.getpass('password: ')))")
    shown = window(YET + argv, keys=[(b"password:", b"secret\r")])
    assert shown.lines()[-1] == "6" and b"secret" not in shown.output()


def test_ctrl_c_reaches_the_command(window, script, own_memory):
    argv = script("import time\nprint('ready', flush=True)\n"
                  "try:\n    time.sleep(30)\nexcept KeyboardInterrupt:\n    print('cleaned up')\n    raise SystemExit(9)")
    plain, result = (window(way + argv, keys=[(b"ready", b"\x03")]) for way in ([], YET))
    assert result.code == plain.code == 9 and result.took < 20
    # A terminal on macOS and Linux writes ^C itself, one on Windows does not: with and without yet the same.
    assert result.lines()[-1] == plain.lines()[-1] and plain.lines()[-1].endswith("cleaned up")
    assert not list(own_memory.glob("*.json")), "a cancelled run must not be remembered"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
@pytest.mark.parametrize("known", [False, True])
def test_ctrl_break_ends_the_command_and_cleans_the_window(window, script, own_memory, known):
    argv = script("import os, sys, time\nprint('ready', flush=True)\ntime.sleep(0.5 if os.path.exists('short') else 30)")
    if known:
        open("short", "w").close()
        window(YET + argv)
        os.remove("short")
    before = sorted(p.read_bytes() for p in own_memory.glob("*.json"))
    line = subprocess.list2cmdline(YET + argv)
    shown = window(["cmd.exe", "/d", "/q", "/k", "prompt $G"], keys=[
        (b">", line.encode() + b"\r"), (b"ready", b"\x1b[3;70;3;1;8;1_\x1b[3;70;3;0;8;1_"),
        (b"^C", b"echo typed %errorlevel%\r"), (b"typed -", b"exit\r")])
    assert shown.took < 25
    assert "typed -1073741510" in shown.lines(), "the exit code that Windows gives for Ctrl+Break"
    assert not [l for l in shown.lines() if l.startswith("yet ") or "^[" in l]
    assert sorted(p.read_bytes() for p in own_memory.glob("*.json")) == before


def test_file_stays_clean_while_the_bar_is_shown(window, script, tmp_path):
    argv = script(STEPS.replace("sys.exit(3)", "")) + [">", "log.txt"]
    line = " ".join('"%s"' % word if word != ">" else word for word in YET + argv)
    for _ in range(2):
        result = window([line])
    assert result.bars()
    text = (tmp_path / "project" / "log.txt").read_text()
    assert text.split() == ["\x1b[32mgreen\x1b[0m"] + [w for i in range(30) for w in ("step", str(i))]


def line_of(*parts):
    """One line for the shell: lists are the words of a program, texts stay as they are."""
    return [" ".join(p if isinstance(p, str) else " ".join('"%s"' % w for w in p) for p in parts)]


@pytest.mark.skipif(sys.platform != "win32", reason="the reader uses the Windows keyboard")
def test_keys_belong_to_the_pager(window, script):
    command = script("import time\nfor i in range(12): print('row', i, flush=True); time.sleep(0.2)")
    pager = script("import msvcrt, sys, time\nprint('ready', file=sys.stderr, flush=True)\nkeys, end = '', time.time() + 2\n"
                   "while time.time() < end:\n    if msvcrt.kbhit(): keys += msvcrt.getwch()\n    time.sleep(0.01)\n"
                   "print('keys', keys, len(sys.stdin.read().split()))", "pager.py")
    for before in ([], YET):
        shown = window(line_of(before + command, "|", pager), keys=[(b"ready", c) for c in (b"a", b"b", b"c")])
        assert "keys abc 24" in shown.lines(), before


def test_a_slow_pager_gets_every_byte(window, script, tmp_path):
    """Once with the keyboard, once with input from a file, which leaves room for a bar."""
    job = script("import os\nos.write(1, b'0123456789' * 3000)")
    reader = script("import os, time\nn = 0\nwhile True:\n    data = os.read(0, 1024)\n    if not data: break\n"
                    "    n += len(data); time.sleep(1.4 if n < 3000 else 0)\nprint('got', n)", "reader.py")
    (tmp_path / "project" / "input").write_text("x")
    for source in ("", "< input"):
        assert "got 30000" in window(line_of(YET + job, source, "|", reader)).lines()


@pytest.mark.parametrize("quiet, rows", [([], 29), (["--quiet"], 30)])
def test_a_new_size_reaches_the_command(window, script, quiet, rows):
    argv = script("import os, time\nold = os.get_terminal_size()\nprint('ready', flush=True)\n"
                  "end = time.time() + 5\nwhile os.get_terminal_size() == old and time.time() < end: time.sleep(0.05)\n"
                  "time.sleep(0.3)\nprint('now', *os.get_terminal_size())")
    shown = window(YET + quiet + argv, 80, 20, resize=(b"ready", 100, 30))
    assert b"now 100 %d" % rows in shown.output()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_the_window_gets_its_settings_back(window, script):
    argv = script("import ctypes, subprocess, sys\nk = ctypes.WinDLL('kernel32'); k.GetStdHandle.restype = ctypes.c_void_p\n"
                  "def modes():\n    m = [ctypes.c_ulong(), ctypes.c_ulong()]\n"
                  "    for h, x in zip((-10, -11), m): k.GetConsoleMode(ctypes.c_void_p(k.GetStdHandle(h)), ctypes.byref(x))\n"
                  "    return [x.value for x in m]\n"
                  "before = modes(); subprocess.run([sys.executable, '-m', 'thereyet', sys.executable, '-c', 'print(1)'])\n"
                  "print('same' if modes() == before and all(before) else 'changed', before, modes())")
    assert window(argv).lines()[-1].startswith("same")


def test_full_screen_programs_are_left_alone(window, script):
    argv = script("import time\nprint('\\x1b[?1049h\\x1b[2J\\x1b[Hfull screen', flush=True)\n"
                  "time.sleep(1.5)\nprint('\\x1b[?1049l', end='')\nprint('back')")
    result = window(YET + argv)
    assert result.lines()[-1] == "back"


@pytest.mark.parametrize("rows", [3, 5])
def test_tiny_windows_get_no_bar(window, script, rows):
    result = window(YET + script(STEPS), 80, rows)
    assert result.code == 3 and not result.bars()


def test_quiet_learns_without_a_bar(window, script, own_memory):
    result = window(YET[:3] + ["--quiet"] + script(STEPS))
    assert not result.bars()
    entry = json.loads(next(own_memory.glob("*.json")).read_text("utf-8"))
    assert len(entry["runs"]) == 1


def test_the_bar_can_be_read_without_colour(window, script, monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    argv = script(STEPS.replace("sys.exit(3)", ""))
    window(YET + argv)
    result = window(YET + argv)
    middle = next(bar for bar in result.bars() if re.search(r" [4-6]\d%", bar))
    line = middle[4:].split("  ")[0].strip()
    assert 0.3 < line.count("\u2501") / len(line) < 0.7, middle
    assert b"38;5" not in result.output()


def test_bell_at_the_end(window, script):
    def rings(options):
        shown = window(YET[:3] + options + script("print('done')")).output()
        # Windows sends the title of the window whenever it likes, and that ends with a bell too.
        return b"\x07" in re.sub(rb"\x1b\][^\x07]*\x07", b"", shown).split(b"done")[-1]
    assert not rings([]) and rings(["--bell"])
