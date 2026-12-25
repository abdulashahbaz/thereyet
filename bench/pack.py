"""Turns the raw recordings into fingerprints and times, which are safe to publish.

    python bench/pack.py            bench/raw/*.jsonl  ->  bench/recordings/*.json.gz
"""
import base64
import gzip
import hashlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]

from thereyet.lines import Milestones, Stream   # noqa: E402

KEY = b"recordings of the benchmark"

# How far the tool itself says it is. ninja prints its own estimate of the time left.
OWN = {
    "ninja": ("left", re.compile(r"eta ((?:\d+:)?\d+:\d+)")),
    "pytest": ("percent", re.compile(r"\[\s*(\d+)%\]$")),
    "pytest-verbose": ("percent", re.compile(r"\[\s*(\d+)%\]$")),
    "pytest-parallel": ("percent", re.compile(r"\[\s*(\d+)%\]")),
    "training": ("part", re.compile(r"^Epoch (\d+)/(\d+)")),
    "ffmpeg": ("time", re.compile(r"\btime=(\d+):(\d+):([\d.]+)")),
}
DURATION = re.compile(r"Duration: (\d+):(\d+):([\d.]+)")


def own_progress(name, events):
    """[(seconds, "left", seconds left)] or [(seconds, "part", share done)]"""
    kind, pattern = OWN.get(name, (None, None))
    out, length = [], None
    for t, soft, text in events if kind else []:
        if kind == "time" and length is None and DURATION.search(text):
            h, m, s = DURATION.search(text).groups()
            length = int(h) * 3600 + int(m) * 60 + float(s)
        found = pattern.search(text)
        if not found:
            continue
        if kind == "left":
            seconds = 0
            for part in found.group(1).split(":"):
                seconds = seconds * 60 + int(part)
            out.append((t, "left", seconds))
        elif kind == "percent":
            out.append((t, "part", int(found.group(1)) / 100))
        elif kind == "part":
            out.append((t, "part", int(found.group(1)) / int(found.group(2))))
        elif length:
            h, m, s = found.groups()
            out.append((t, "part", (int(h) * 3600 + int(m) * 60 + float(s)) / length))
    return out


def short(text):
    return hashlib.blake2b(text.encode("utf-8", "replace"), digest_size=4, key=KEY).hexdigest()


def numbers_out(text):
    """The normalisation of github.com/Sorix/eta: every number is N, spaces are collapsed."""
    return " ".join(re.sub(r"\d+", "N", text).split())


def events_of(run):
    stream, out = Stream(40), []
    for t, data in run["chunks"]:
        out += [(t, soft, text) for text, soft in stream.feed(base64.b64decode(data))]
    return out + [(run["took"], soft, text) for text, soft in stream.finish()]


def pack(name, run):
    events = events_of(run)
    milestones = Milestones(KEY)
    marks = [(t, mark) for t, soft, text in events for mark in milestones.of(text, soft)]
    return {"label": run["label"], "took": run["took"], "exit": run["exit"],
            "lines": sum(not soft for _, soft, _ in events), "marks": marks,
            "hard": [(t, short(text), short(numbers_out(text))) for t, soft, text in events
                     if not soft][:5000],
            "own": own_progress(name, events)}


def main():
    (HERE / "recordings").mkdir(exist_ok=True)
    for path in sorted((HERE / "raw").glob("*.jsonl")):
        runs = [pack(path.stem, json.loads(line)) for line in path.read_text("utf-8").splitlines()]
        target = HERE / "recordings" / (path.stem + ".json.gz")
        with gzip.GzipFile(target, "wb", mtime=0) as out:
            out.write(json.dumps(runs, separators=(",", ":")).encode())
        print("%-18s %d runs, %6d lines, %7d bytes" % (
            path.stem, len(runs), runs[-1]["lines"], target.stat().st_size))


if __name__ == "__main__":
    main()
