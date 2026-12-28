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
from contextlib import contextmanager
from pathlib import Path

KEEP_RUNS = 10
KEEP_MARKS = 1200           # per run
VERSION = 1
OURS = re.compile(r"([0-9a-f]{24}\.json|key)(\.[0-9a-f]{12}\.tmp)?")      # never delete anything else


def data_folder():
    if os.environ.get("THEREYET_HOME"):
        return Path(os.environ["THEREYET_HOME"])
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "thereyet"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/thereyet"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "thereyet"


PROGRAMS = frozenset("""bun bundle cargo cmake composer ctest deno docker dotnet eslint ffmpeg git go
    gradle gradlew jest make meson mvn mypy ninja node npm npx nox pip pip3 pnpm podman poetry pylint
    pytest python python3 rake rollup ruff sphinx-build tar tox tsc uv vite vitest webpack yarn""".split())
WORDS = frozenset("""add all bench build check ci clean clone compile compose coverage dev docs exec fetch
    fmt format gc install lint package publish pull push release repack restore run start sync test tests
    typecheck update upgrade up verify watch -m""".split())


def label(argv):
    """A name to show. Any word can be a secret or a private name, also the name of a program.
    So only words from the lists above are written down, everything else becomes "..."."""
    words = " ".join(argv).split() if len(argv) == 1 else list(argv)
    program = re.sub(r"\.(exe|cmd|bat)$", "", re.split(r"[\\/]", words[0])[-1].lower()) if words else ""
    out = [program] if program in PROGRAMS else []
    for word in words[1:] if out else []:
        if word not in WORDS and word not in PROGRAMS:
            break
        out.append(word)
    return " ".join(out if out and len(out) == len(words) else out + ["..."])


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
        self._key = None

    @property
    def secret(self):
        """A random key for this user. Fingerprints are useless on any other machine."""
        if self._key is None:
            self._key = self._stored_key()
        if self._key is None:
            self.folder.mkdir(parents=True, exist_ok=True)
            with _alone(self.folder):           # two first runs at once must agree on one key
                self._key = self._stored_key()
                if self._key is None:
                    self._key = os.urandom(32)
                    _write(self.folder / "key", self._key)
        return self._key

    def _stored_key(self):
        try:
            key = (self.folder / "key").read_bytes()
        except FileNotFoundError:
            return None
        return key if len(key) == 32 else None

    def _hash(self, text, size):
        return hashlib.blake2b(text.encode("utf-8", "replace"), digest_size=size,
                               key=self.secret).hexdigest()

    def _path(self, argv, cwd):
        return self.folder / (self._hash(json.dumps([list(argv), os.path.normcase(cwd)]), 12) + ".json")

    def _read(self, path):
        try:
            entry = json.loads(path.read_text("utf-8"))
            if entry["version"] != VERSION or not entry["runs"]:
                return None
            for name in ("command", "folder", "place"):
                entry[name] + ""
            entry["words"][:1] + [""]
            for run in entry["runs"]:
                if not 0 <= run["took"] < 1e9 or not 0 <= run["at"] < 1e12:
                    return None
                Run.from_json(run)
            return entry
        except (OSError, ValueError, TypeError, AttributeError, KeyError, OverflowError):
            return None             # damaged, or from another version: as if it were not there

    def load(self, argv, cwd):
        """Earlier runs of this command, oldest first. Without any, runs of a similar one."""
        entry = self._read(self._path(argv, cwd))
        if entry:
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
        with _alone(self.folder):
            if self._stored_key() != self.secret:       # everything was forgotten during this run
                return
            before = self._read(path)
            entry = {"version": VERSION, "command": label(argv), "folder": cwd,
                     "place": self._hash(os.path.normcase(cwd), 6), "words": self._words(argv),
                     "runs": ((before["runs"] if before else []) + [run.to_json()])[-KEEP_RUNS:]}
            _write(path, json.dumps(entry, ensure_ascii=False).encode("utf-8"))

    def entries(self):
        found = []
        for path in self.folder.glob("*.json"):
            entry = self._read(path)
            if entry:
                entry["path"] = path
                found.append(entry)
        return sorted(found, key=lambda e: e["runs"][-1]["at"], reverse=True)

    def forget(self, path=None):
        """One command, or without a path everything: damaged files and the key as well."""
        if not self.folder.is_dir():
            return 0
        with _alone(self.folder):
            entries = [e["path"] for e in self.entries()]
            if path:
                found = [path] if path in entries else []
                gone = found
            else:
                found = entries
                gone = [p for p in self.folder.iterdir() if OURS.fullmatch(p.name)]
            for old in gone:
                old.unlink()
        if not path:
            try:
                (self.folder / "lock").unlink()
            except OSError:         # another run holds it, and it is empty anyway
                pass
        return len(found)


def _runs(entry, likeness):
    return [Run.from_json(r, likeness) for r in entry["runs"]]


@contextmanager
def _alone(folder, patience=5.0):
    """Only one process at a time reads and writes back. The system lets go of the lock when a
    process dies. If it cannot be had we go on without it: at worst one run is not remembered."""
    with open(folder / "lock", "ab") as file:
        for _ in range(int(patience / 0.02)):
            try:
                if os.name == "nt":
                    import msvcrt
                    file.seek(0)
                    msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                time.sleep(0.02)
        yield                       # closing the file gives the lock back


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
