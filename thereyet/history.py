"""What is remembered between runs: when a run happened, how long it took, how it ended,
and the time of each milestone. Never a line of output.

One small JSON file per command and folder, in the data folder of the user.
"""
import base64
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

KEEP_RUNS = 10
KEEP_MARKS = 1200           # per run
VERSION = 1


def data_folder():
    if os.environ.get("THEREYET_HOME"):
        return Path(os.environ["THEREYET_HOME"])
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "thereyet"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/thereyet"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "thereyet"


def label(argv):
    """A name to show. Arguments can hold secrets, so only plain words are kept."""
    words = " ".join(argv).split() if len(argv) == 1 else list(argv)
    while len(words) > 1 and re.match(r"\w+=", words[0]):       # TOKEN=secret ./deploy
        words.pop(0)
    program = re.split(r"[\\/]", words[0])[-1][:30] if words else ""
    out = [program if re.fullmatch(r"[\w.+-]+", program) else "?"]
    for word in words[1:]:
        if re.search(r"[\\/]", word) and os.path.exists(word):
            word = re.split(r"[\\/]", word.rstrip("\\/"))[-1]
        plain = re.fullmatch(r"[A-Za-z][A-Za-z:._/-]{0,30}", word)
        if plain and len(out) < 4 and out[-1] != "...":
            out.append(word)
        elif out[-1] != "...":
            out.append("...")
    return " ".join(out)


class Run:
    """One earlier run. marks is a list of (seconds, fingerprint) in order of appearance."""

    __slots__ = ("at", "took", "code", "marks", "likeness")

    def __init__(self, took, marks, code=0, at=0.0, likeness=1.0):
        self.at, self.took, self.code, self.marks = at, took, code, marks
        self.likeness = likeness        # 1.0 for the same command, less for a similar one

    def to_json(self):
        packed = bytearray()
        for t, mark in thin_out(self.marks):
            packed += min(round(t * 100), 0xFFFFFF).to_bytes(3, "big") + mark.to_bytes(3, "big")
        return {"at": round(self.at), "took": round(self.took, 2), "exit": self.code,
                "marks": base64.b64encode(packed).decode()}

    @classmethod
    def from_json(cls, data, likeness=1.0):
        raw = base64.b64decode(data["marks"])
        marks = [(int.from_bytes(raw[i:i + 3], "big") / 100, int.from_bytes(raw[i + 3:i + 6], "big"))
                 for i in range(0, len(raw) - 5, 6)]
        return cls(float(data["took"]), marks, int(data["exit"]), float(data["at"]), likeness)


def thin_out(marks):
    """Drops milestones of very long logs. The choice depends on the fingerprint alone,
    so every run keeps the same ones."""
    bits = 0
    while len(marks) > KEEP_MARKS:
        bits += 1
        marks = [m for m in marks if m[1] & ((1 << bits) - 1) == 0]
    return marks


class History:
    def __init__(self, folder=None):
        self.folder = Path(folder) if folder else data_folder()
        self.secret = self._secret()

    def _secret(self):
        """A random key for this user. Fingerprints are useless on any other machine."""
        path = self.folder / "key"
        try:
            key = path.read_bytes()
            if len(key) == 32:
                return key
        except OSError:
            pass
        key = os.urandom(32)
        self.folder.mkdir(parents=True, exist_ok=True)
        _write(path, key)
        return key

    def _hash(self, text, size):
        return hashlib.blake2b(text.encode("utf-8", "replace"), digest_size=size,
                               key=self.secret).hexdigest()

    def _path(self, argv, cwd):
        return self.folder / (self._hash(json.dumps([list(argv), os.path.normcase(cwd)]), 12) + ".json")

    def _read(self, path):
        try:
            entry = json.loads(path.read_text("utf-8"))
            return entry if entry.get("version") == VERSION and isinstance(entry["runs"], list) else None
        except (OSError, ValueError, AttributeError, KeyError):
            return None

    def load(self, argv, cwd):
        """Earlier runs of this command, oldest first. Without any, runs of a similar one."""
        entry = self._read(self._path(argv, cwd))
        if entry and entry["runs"]:
            return _runs(entry, 1.0)
        mine, best, score = self._words(argv), None, 0.5
        for other in self.entries():
            if other["place"] == self._hash(os.path.normcase(cwd), 6) and other["words"][:1] == mine[:1]:
                theirs = other["words"]
                same = len(set(mine) & set(theirs)) / max(1, len(set(mine) | set(theirs)))
                if same >= score:
                    best, score = other, same
        return _runs(best, score) if best else []

    def _words(self, argv):
        return [self._hash(re.sub(r"\d+", "#", word), 3) for word in " ".join(argv).split()]

    def save(self, argv, cwd, run):
        path = self._path(argv, cwd)
        entry = self._read(path) or {
            "version": VERSION, "command": label(argv), "folder": cwd,
            "place": self._hash(os.path.normcase(cwd), 6), "words": self._words(argv), "runs": []}
        entry["runs"] = (entry["runs"] + [run.to_json()])[-KEEP_RUNS:]
        _write(path, json.dumps(entry, ensure_ascii=False).encode("utf-8"))

    def entries(self):
        found = []
        for path in self.folder.glob("*.json"):
            entry = self._read(path)
            if entry:
                entry["path"] = path
                found.append(entry)
        return sorted(found, key=lambda e: e["runs"][-1]["at"] if e["runs"] else 0, reverse=True)

    def forget(self, wanted=lambda entry: True):
        count = 0
        for entry in self.entries():
            if wanted(entry):
                entry["path"].unlink()
                count += 1
        return count


def _runs(entry, likeness):
    try:
        return [Run.from_json(r, likeness) for r in entry["runs"]]
    except (KeyError, ValueError, TypeError):
        return []


def _write(path, data):
    """Writes a new file next to the old one and swaps them, so a crash cannot leave half a file."""
    temporary = path.with_name("%s.%s.tmp" % (path.name, os.urandom(6).hex()))
    temporary.write_bytes(data)
    if os.name == "posix":
        temporary.chmod(0o600)
    for attempt in range(20):
        try:
            os.replace(temporary, path)
            return
        except PermissionError:     # Windows, while another run reads the file
            time.sleep(0.01)
    temporary.unlink()
