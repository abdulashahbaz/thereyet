import subprocess
import sys
import threading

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


def test_labels_leave_out_what_could_be_a_secret():
    assert label(["npm", "run", "build"]) == "npm run build"
    assert label([r"C:\tools\python.exe", "train.py", "--key", "abc"]) == "python.exe train.py ..."
    assert label(["mysql", "-psecret", "db"]) == "mysql ..."
    assert label(["python", __file__]) == "python test_history.py"
    assert label(["curl", "https://user:pw@host/x?token=1"]) == "curl ..."
    assert label(["TOKEN=abc ./deploy now"]) == "deploy now"
    assert label(["TOKEN=abc"]) == "?"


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
