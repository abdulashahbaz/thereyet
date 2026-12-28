"""What does it cost, and is the command really left alone?

    python bench/overhead.py          (needs pyte: pip install pyte)

1. Runs commands directly and through yet, and compares output and exit code: byte by byte in
   pipes, and what can be read on the screen in a terminal. Short programs with colours, typing
   and Ctrl+C are compared cell by cell, with the colour of every character.
2. Measures the added time at the start, and for a command that prints a lot.
Run it in any git repository with some history. Commands that are not installed are skipped.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "tests")]
os.environ["PYTHONPATH"] = str(HERE.parent)
os.environ["PYTHONUTF8"] = "1"

PY = sys.executable
YET = [PY, "-m", "thereyet"]
LONG = "for i in range(%d): print('line', i, 'of a log that never ends, with some more text in it')"
SAME = [
    ["git", "--no-pager", "log", "--stat", "-n", "300"],
    ["git", "--no-pager", "-c", "color.ui=always", "log", "-p", "-n", "20"],
    ["git", "no-such-command"],
    ["npm", "help", "install"] if sys.platform != "win32" else ["npm", "--help"],
    ["node", "-e", "console.log(process.versions.node); console.error('x'); process.exitCode = 5"],
    ["ffmpeg", "-hide_banner", "-codecs"],
    ["tar", "--help"],
    [PY, "-m", "this"],
    [PY, "-m", "tokenize", os.__file__],
    [PY, "-m", "pip", "--help"],
    [PY, "-c", LONG % 20000],
    [PY, "-c", "import sys; print(sys.stdin.read()[::-1]); sys.exit(77)"],
    [PY, "-c", "raise ValueError('no')"],
    [PY, "-c", "import sys\nfor i in range(300): print(i, file=[sys.stdout, sys.stderr][i % 2], flush=True)"],
]
WAIT = "import time; print('ready', flush=True)\n"
# (what it is, program, keys: when this text is on the screen, type that)
BY_HAND = [
    ("16, 256 and 16 million colours", "for i in range(8):\n"
     "    print('\\x1b[%dma\\x1b[1mb\\x1b[0m\\x1b[38;5;%dmc\\x1b[48;2;9;%d;99md\\x1b[0m' % (31 + i % 6, 40 + i, i * 30))", []),
    ("a question", "print('hello', input('\\x1b[33myour name?\\x1b[0m '))", [(b"name?", b"Ada\r")]),
    ("a hidden password", "import getpass; print(len(getpass.getpass('word: ')))", [(b"word:", b"abc\r")]),
    ("Ctrl+C that is caught", WAIT + "try: time.sleep(20)\n"
     "except KeyboardInterrupt: print('cleaned up'); raise SystemExit(9)", [(b"ready", b"\x03")]),
    ("Ctrl+C that ends the program", WAIT + "time.sleep(20)", [(b"ready", b"\x03")]),
]


def in_pipes(argv, together):
    done = subprocess.run(argv, input=b"some\ninput\n", stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT if together else subprocess.PIPE)
    return done.returncode, done.stdout, done.stderr


def compare():
    from conftest import Window
    good = bad = 0
    for argv in SAME:
        program = shutil.which(argv[0])
        if not program:
            print("  not installed: %s" % argv[0])
            continue
        argv = [program] + argv[1:]
        checks = {"apart": lambda a: in_pipes(a, False), "together": lambda a: in_pipes(a, True)}
        if "stdin" not in argv[-1]:
            def screen(a):
                window = Window(a, 100, 30)
                return window.code, window.lines()
            checks["terminal"] = screen
        for name, run in checks.items():
            if name == "terminal" and "range(20000)" in argv[-1]:
                continue                # the emulator that reads the screen is too slow for this
            same = run(argv) == run(YET + argv) == run(YET + argv)
            good, bad = good + same, bad + (not same)
            if not same:
                print("  DIFFERENT (%s): %s" % (name, " ".join(["..."] + argv[1:])[:90]))
    print("same output and same exit code: %d of %d checks" % (good, good + bad))
    for title, program, keys in BY_HAND:
        def cells(prefix):
            window = Window(prefix + [PY, "-c", program], 100, 30, keys)
            screen = window._emulate()
            return window.code, [[(c.data, c.fg, c.bg, c.bold) for c in (screen.buffer[y][x] for x in range(100))]
                                 for y in range(29)]
        code, plain = cells([])
        wrapped = [cells(YET) for _ in range(3)]
        print("  %-9s exit code %-10d %s" % (
            "same" if all(w == (code, plain) for w in wrapped) else "DIFFERENT", code, title))


def seconds(argv):
    started = time.perf_counter()
    subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
    return time.perf_counter() - started


def in_terminal(argv):
    from conftest import Window
    return Window(argv, 100, 30).took


def cost(title, argv, clock, times):
    direct, through = [], []
    clock(YET + argv)                   # the first run has nothing to compare with
    for _ in range(times):              # by turns, so that a busy moment hits both
        direct.append(clock(argv))
        through.append(clock(YET + argv))
    print("%-42s %6.0f ms alone, %6.0f ms with yet, %+5.0f ms" % (
        title, 1000 * median(direct), 1000 * median(through),
        1000 * median(b - a for a, b in zip(direct, through))))


def main():
    os.environ["TERM"] = "xterm-256color"
    memory = os.environ["THEREYET_HOME"] = tempfile.mkdtemp()
    try:
        compare()
        print("\nadded time, medians")
        for place, clock in (("pipe", seconds), ("terminal", in_terminal)):
            cost("a program that does nothing, " + place, [PY, "-c", "pass"], clock, 21)
            cost("9,000 lines at once, " + place, [PY, "-c", LONG % 9000], clock, 11)
            cost("100,000 lines at once, " + place, [PY, "-c", LONG % 100000], clock, 5)
    finally:
        shutil.rmtree(memory, ignore_errors=True)


if __name__ == "__main__":
    main()
