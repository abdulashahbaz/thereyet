import json
import subprocess
import sys
import threading

import pytest

from conftest import YET
from thereyet.history import KEEP_MARKS, KEEP_RUNS, History, Run, label

SECRETS = ["hunter2-is-my-password", "AKIAIOSFODNN7EXAMPLE", "maria@example.com", "4111-1111-1111-1111",
           "Verbindung", "zu", "db.internal.example"]


def test_no_piece_of_the_output_is_stored(script, own_memory):
    """The promise of the README. Runs a command that prints secrets, then reads every byte we wrote."""
    text = "\\n".join(["password: " + s for s in SECRETS] + ["%d%% " + SECRETS[4]])
    argv = script("import sys\nprint('%s')\nsys.stderr.write('%s')" % (text, text))
    for _ in range(3):
        subprocess.run(YET + argv + ["--token=" + SECRETS[1], SECRETS[0]], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=True)
    stored = b"".join(p.name.encode() + p.read_bytes() for p in own_memory.rglob("*") if p.is_file())
    assert len(stored) > 200
    for word in SECRETS + ["password", "--token"]:
        if word != "zu":                    # two letters can come up in any random text
            assert word.encode() not in stored, word


def test_fingerprints_are_stable_and_short():
    """24 bits are enough to tell lines apart, and too few to search for a long unknown text."""
    from thereyet.lines import Milestones
    marks = Milestones(b"k" * 32)
    true = marks.fingerprint("n1 password: hunter2")
    same = sum(marks.fingerprint("n1 password: guess%d" % i) == true for i in range(200000))
    assert marks.fingerprint("n1 password: hunter2") == true < 1 << 24 and same < 5


def test_labels_keep_known_words_only():
    assert label(["npm", "run", "build"]) == "npm run build"
    assert label(["npm ci && npm run build"]) == "npm ci ..."
    assert label([r"C:\tools\python.exe", "-m", "pytest", "--key", "abc"]) == "python -m pytest ..."
    assert label(["npm", "run", "swordfish"]) == "npm run ..."
    assert label(["mysql", "-psecret", "db"]) == "..."
    assert label(["TOKEN=abc ./deploy now"]) == label([""]) == label([" "]) == "..."


@pytest.mark.parametrize("line", ["vault login swordfish", "ssh admin.example.com", "curl https://intra.corp/x"])
def test_no_word_of_an_unknown_command_is_stored(tmp_path, line):
    for argv in (line.split(), [line]):
        History(tmp_path / "memory").save(argv, "/x", Run(3, [(1, 5)], 0))
    stored = b"".join(p.name.encode() + p.read_bytes() for p in (tmp_path / "memory").iterdir()).lower()
    for word in line.split() + ["swordfish", "example", "intra", "corp", "https"]:
        if word in line:
            assert word.encode() not in stored, word


def test_round_trip_and_limits(tmp_path):
    history = History(tmp_path)
    marks = [(i / 100, (i * 7919) & 0xFFFFFF) for i in range(20000)]
    for i in range(KEEP_RUNS + 3):
        history.save(["a"], "/x", Run(200.0 + i, marks, 0, i))
    runs = history.load(["a"], "/x")
    assert [r.took for r in runs] == [200.0 + i for i in range(3, KEEP_RUNS + 3)]
    assert KEEP_MARKS / 3 < len(runs[0].marks) <= KEEP_MARKS
    assert set(runs[0].marks) <= set(marks)
    assert history._path(["a"], "/x").stat().st_size < 120000


def test_command_and_folder_are_kept_apart_but_similar_ones_help(tmp_path):
    history = History(tmp_path)
    history.save(["pytest", "tests/a", "--seed=1"], "/x", Run(10, [], 0))
    assert history.load(["pytest", "tests/a", "--seed=1"], "/y") == []
    assert history.load(["npm", "test"], "/x") == []
    similar = history.load(["pytest", "tests/a", "--seed=2"], "/x")
    assert [r.took for r in similar] == [10] and similar[0].likeness == 1.0 or similar[0].likeness < 1


def test_damaged_files_are_ignored(tmp_path):
    history = History(tmp_path)
    history.save(["a"], "/x", Run(1, [(0.5, 7)], 0))
    path = history._path(["a"], "/x")
    for junk in (b"", b"{", b"[]", b'{"version": 1, "runs": 5}', b"\xff\xfe"):
        path.write_bytes(junk)
        assert History(tmp_path).load(["a"], "/x") == []
        history.entries()
    history.save(["a"], "/x", Run(2, [], 0))
    assert [r.took for r in history.load(["a"], "/x")] == [2]


def test_two_runs_at_once(tmp_path):
    history = History(tmp_path)

    def work():
        for i in range(20):
            history.save(["a"], "/x", Run(1, [(0.1, i)], 0))
            assert history.load(["a"], "/x")

    threads = [threading.Thread(target=work) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert history.load(["a"], "/x") and not list(tmp_path.glob("*.tmp"))


def test_runs_side_by_side_are_all_remembered(script, own_memory):
    argv = script("import time\nprint('a', flush=True)\ntime.sleep(1)")
    for running in [subprocess.Popen(YET + argv, stdout=subprocess.DEVNULL) for _ in range(8)]:
        assert running.wait(30) == 0
    entry, = own_memory.glob("*.json")
    assert len(json.loads(entry.read_text("utf-8"))["runs"]) == 8


def test_forget_all_leaves_nothing(tmp_path):
    history = History(tmp_path / "memory")
    history.save(["a"], "/x", Run(1, [], 0))
    (tmp_path / "memory" / ("0" * 24 + ".json")).write_text("{")       # damaged, but ours
    foreign = [tmp_path / "memory" / name for name in ("package.json", "my key", "notes.tmp")]
    for path in foreign:
        path.write_text("not ours")
    during = History(tmp_path / "memory")
    assert during.secret and history.forget() == 1
    assert sorted((tmp_path / "memory").iterdir()) == sorted(foreign)
    during.save(["a"], "/x", Run(1, [], 0))         # a run that was still going on
    assert len(list((tmp_path / "memory").glob("*.json"))) == 1


def test_list_last_and_forget(script):
    argv = script("import time\nprint('a', flush=True)\ntime.sleep(0.4)\nprint('b')")
    for _ in range(2):
        subprocess.run(YET + argv, stdout=subprocess.DEVNULL, check=True)

    def yet(*words):
        return subprocess.run(YET + list(words), capture_output=True, text=True).stdout

    assert "2 runs" in yet("--list")
    assert "usually" in yet("--last")
    assert "Forgot 0" in yet("--forget", sys.executable, "other.py")
    assert "Forgot 1" in yet("--forget", *argv)
    assert "Nothing is remembered" in yet("--list")
