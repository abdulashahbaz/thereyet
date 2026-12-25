"""Runs the commands of suite.py again and again and records when each piece of output came.

    python bench/record.py setup            fetch the projects (about 1.5 GB, takes minutes)
    python bench/record.py all              all commands, about an hour
    python bench/record.py NAME [NAME...]   some of them

Recordings go to bench/raw (they hold real output, so they are not in the repository).
pack.py turns them into fingerprints, score.py compares the methods.
"""
import base64
import ctypes
import json
import os
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]

from thereyet.command import resolve            # noqa: E402
from thereyet.runner import system              # noqa: E402

RAW = HERE / "raw"


class Screen:
    """Stands in for a real terminal of 120 x 40."""
    has_input = True
    saved_modes = None

    def child_size(self):
        return 120, 40


def record(argv, limit=600):
    chunks = []
    started = time.monotonic()
    child = system.Child(resolve(argv), Screen(), True, True, False)
    source = child.sources[0][0]

    def copy():
        while True:
            data = child.read(source)
            if not data:
                return
            chunks.append((round(time.monotonic() - started, 3), base64.b64encode(data).decode()))
            if b"\x1b[6n" in data:
                child.write_input(b"\x1b[1;1R")

    reader = threading.Thread(target=copy, daemon=True)
    reader.start()
    guard = threading.Timer(limit, child.send_signal, (15,))
    guard.daemon = True
    guard.start()
    code = child.wait()
    took = time.monotonic() - started
    guard.cancel()
    child.finish_output()
    reader.join(5)
    return {"took": round(took, 3), "exit": code, "chunks": chunks}


class cores:
    """Lets the command run on a few cores only: a slow machine that disturbs nobody else."""

    def __init__(self, count):
        self.count = count

    def __enter__(self):
        if self.count:
            every = os.cpu_count()
            self._set(range(every - self.count, every))

    def __exit__(self, *error):
        if self.count:
            self._set(range(os.cpu_count()))

    @staticmethod
    def _set(which):
        if hasattr(os, "sched_setaffinity"):
            os.sched_setaffinity(0, which)
        elif sys.platform == "win32":
            kernel = ctypes.WinDLL("kernel32")
            kernel.GetCurrentProcess.restype = ctypes.c_void_p
            kernel.SetProcessAffinityMask.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
            kernel.SetProcessAffinityMask(kernel.GetCurrentProcess(), sum(1 << n for n in which))


def main():
    import suite
    wanted = sys.argv[1:]
    if wanted == ["setup"]:
        return suite.setup()
    if not wanted:
        return print(__doc__)
    RAW.mkdir(exist_ok=True)
    if wanted == ["all"]:
        wanted = list(suite.COMMANDS)
    os.environ.update(suite.ENV)
    for name in wanted:
        command = suite.COMMANDS[name]
        path = RAW / (name + ".jsonl")
        path.write_text("", "utf-8")
        os.chdir(command.folder)
        if command.before_all:
            command.before_all()
        try:
            for number, (label, prepare, count) in enumerate(command.runs):
                if prepare:
                    prepare()
                if command.before_each:
                    command.before_each()
                with cores(count):
                    result = record(command.argv)
                result["label"] = label
                with path.open("a", encoding="utf-8") as out:
                    out.write(json.dumps(result) + "\n")
                print("%-16s %d %-28s %7.1f s  exit %d" % (name, number + 1, label, result["took"],
                                                        result["exit"]), flush=True)
        finally:
            if command.after_all:
                command.after_all()


if __name__ == "__main__":
    main()
