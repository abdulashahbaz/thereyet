"""Records real runs of a command inside a pseudo terminal, for the animation in the README.

    python docs/source/record.py OUT.json RUNS FOLDER -- yet "npm ci && npm test"

Every run is written down as pictures of the screen, ten per second, exactly as it was shown.
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from conftest import Window                     # noqa: E402

COLS, ROWS, FPS = 92, 10, 10


def rows_of(screen):
    """[[text, colour, bold, reverse], ...] for every row."""
    out = []
    for y in range(ROWS):
        spans = []
        for x in range(COLS):
            c = screen.buffer[y][x]
            style = [c.fg, c.bold, c.reverse]
            if spans and spans[-1][1:] == style:
                spans[-1][0] += c.data
            else:
                spans.append([c.data] + style)
        out.append(spans)
    return out


def pictures(window):
    import pyte
    screen = pyte.Screen(COLS, ROWS)
    stream = pyte.ByteStream(screen)
    frames, pieces = [], list(window.pieces)
    for n in range(int(window.took * FPS) + 2):
        while pieces and pieces[0][0] <= n / FPS:
            stream.feed(pieces.pop(0)[1])
        frames.append(rows_of(screen))
    for _, data in pieces:
        stream.feed(data)
    return frames + [rows_of(screen)]


def main():
    out, runs, folder = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    argv = sys.argv[sys.argv.index("--") + 1:]
    if argv[0] == "yet":
        argv = [sys.executable, "-m", "thereyet"] + argv[1:]
    out = str(Path(out).resolve())
    os.environ.update(PYTHONPATH=str(ROOT), PYTHONUTF8="1", TERM="xterm-256color",
                      THEREYET_HOME=tempfile.mkdtemp())
    os.chdir(folder)
    result = []
    for number in range(runs):
        window = Window(argv, COLS, ROWS)
        print("run %d: %.1f s, exit %d" % (number + 1, window.took, window.code), flush=True)
        result.append({"took": window.took, "exit": window.code, "frames": pictures(window)})
        time.sleep(1)
    Path(out).write_text(json.dumps(result), "utf-8")


if __name__ == "__main__":
    main()
