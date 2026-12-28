"""Inside a terminal: colours, prompts and Ctrl+C work, and the bar leaves nothing behind."""
import json
import re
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
    result = window(YET + argv, keys=[(b"ready", b"\x03")])
    assert result.code == 9 and result.took < 20
    assert result.lines()[-1] == "cleaned up"
    assert not list(own_memory.glob("*.json")), "a cancelled run must not be remembered"


def test_file_stays_clean_while_the_bar_is_shown(window, script, tmp_path):
    argv = script(STEPS.replace("sys.exit(3)", "")) + [">", "log.txt"]
    line = " ".join('"%s"' % word if word != ">" else word for word in YET + argv)
    for _ in range(2):
        result = window([line])
    assert result.bars()
    text = (tmp_path / "project" / "log.txt").read_text()
    assert text.split() == ["\x1b[32mgreen\x1b[0m"] + [w for i in range(30) for w in ("step", str(i))]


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


def test_bell_at_the_end(window, script):
    def rings(options):
        shown = window(YET[:3] + options + script("print('done')")).output()
        # Windows sends the title of the window whenever it likes, and that ends with a bell too.
        return b"\x07" in re.sub(rb"\x1b\][^\x07]*\x07", b"", shown).split(b"done")[-1]
    assert not rings([]) and rings(["--bell"])
