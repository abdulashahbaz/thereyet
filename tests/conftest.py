import os
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from thereyet.command import resolve            # noqa: E402
from thereyet.runner import system              # noqa: E402

if sys.platform == "win32":
    # A test runner started in the background may have Ctrl+C switched off, and children inherit it.
    import ctypes
    ctypes.WinDLL("kernel32").SetConsoleCtrlHandler(None, False)

YET = [sys.executable, "-m", "thereyet"]


@pytest.fixture(autouse=True)
def own_memory(tmp_path, monkeypatch):
    """Every test has its own empty history and never touches the real one."""
    monkeypatch.setenv("THEREYET_HOME", str(tmp_path / "memory"))
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    monkeypatch.setenv("PYTHONUTF8", "1")
    for name in ("WT_SESSION", "ConEmuANSI", "TERM_PROGRAM", "NO_COLOR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")
    folder = tmp_path / "project"
    folder.mkdir()
    monkeypatch.chdir(folder)
    return tmp_path / "memory"


class Window:
    """A terminal window without a screen: starts a command line and remembers what it printed."""
    has_input = True
    saved_modes = None

    def __init__(self, argv, cols=80, rows=20, keys=(), resize=None):
        self.size = cols, rows
        self.pieces = []
        started = time.monotonic()
        self.child = system.Child(resolve(argv), self, True, True, False)
        source = self.child.sources[0][0]

        def read():
            while True:
                data = self.child.read(source)
                if not data:
                    return
                self.pieces.append((time.monotonic() - started, data))
                if b"\x1b[6n" in data:
                    self.child.write_input(b"\x1b[1;1R")

        def press():
            for wanted, data in keys:           # wait for a text on the screen, then type
                while wanted not in self.output():
                    time.sleep(0.02)
                time.sleep(0.1)
                self.child.write_input(data)

            if resize:                          # (when this text is on the screen, columns, rows)
                while resize[0] not in self.output():
                    time.sleep(0.02)
                self.child.resize(*resize[1:])

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        threading.Thread(target=press, daemon=True).start()
        guard = threading.Timer(60, self.child.send_signal, (15,))
        guard.daemon = True
        guard.start()
        self.code = self.child.wait()
        guard.cancel()
        self.took = time.monotonic() - started
        self.child.finish_output()
        reader.join(5)

    def child_size(self):
        return self.size

    def output(self):
        return b"".join(data for _, data in self.pieces)

    def _emulate(self, visit=None):
        import pyte
        screen = pyte.HistoryScreen(*self.size, history=9999, ratio=0.5)
        stream = pyte.ByteStream(screen)
        for _, data in self.pieces:
            stream.feed(data)
            if visit:
                visit(screen)
        return screen

    def lines(self):
        """Everything that can be read in the end, with what was scrolled away."""
        screen = self._emulate()
        above = ["".join(line[x].data for x in range(self.size[0])) for line in screen.history.top]
        return [line.rstrip() for line in above + list(screen.display) if line.strip()]

    def bars(self):
        """What stood on the last row while the command was running."""
        seen = []
        self._emulate(lambda screen: seen.append(screen.display[-1].strip()))
        return [s for i, s in enumerate(seen) if s.startswith("yet ") and (not i or seen[i - 1] != s)]


@pytest.fixture
def window():
    return Window


@pytest.fixture
def script(tmp_path):
    def write(text, name="job.py"):
        path = tmp_path / "project" / name
        path.write_text(text, "utf-8")
        return [sys.executable, str(path)]
    return write
