import pytest

from thereyet.lines import FULL_LINES, Milestones, Stream, template, without_volatile


def shape(text):
    return template(without_volatile(text))


@pytest.mark.parametrize("one, other", [
    ("  ok parses 17 things (12 ms)", "  ok parses 17 things (1.3 s)"),
    ("2026-12-25 10:11:12,345 INFO start", "2027-01-02 09:00:01,001 INFO start"),
    ("added 312 packages in 14s", "added 9 packages in 2m"),
    ("HEAD is now at 9f2c1ab33 fix", "HEAD is now at 0b77aa121 fix"),
    ("wrote /tmp/tmpa8f3/x.txt", "wrote /tmp/tmpzz91/x.txt"),
    (r"in C:\Users\a\AppData\Local\Temp\pip-1x\y", r"in C:\Users\a\AppData\Local\Temp\pip-77\z"),
    ("[=====>      ] 3 MB", "[==>         ] 1.2 MB"),
    ("\u280b building", "\u2839 building"),
])
def test_lines_that_mean_the_same(one, other):
    assert shape(one) == shape(other)


@pytest.mark.parametrize("one, other", [
    ("Compiling foo", "Compiling bar"), ("PASS a.test.js", "FAIL a.test.js")])
def test_lines_that_differ(one, other):
    assert shape(one) != shape(other)


def lines(*chunks, rows=24):
    stream, out = Stream(rows), []
    for chunk in chunks:
        out += stream.feed(chunk)
    return out + stream.finish()


def test_any_cut_gives_the_same_lines():
    data = "\x1b[32mgreen \u2713\x1b[0m\r\n\x1b]0;title\x07two\nthree".encode()
    whole = lines(data)
    assert whole == [("green \u2713", False), ("two", False), ("three", False)]
    for cut in range(1, len(data)):
        assert lines(data[:cut], data[cut:]) == whole


def test_painted_lines_are_soft():
    assert lines(b"10%\r20%\rdone\n") == [("10%", True), ("20%", True), ("done", True)]
    table = b"a: 1\nb: 1\n\x1b[2Aa: 2\nb: 2\nnew\n"
    assert lines(table) == [("a: 1", False), ("b: 1", False), ("a: 2", True), ("b: 2", True), ("new", False)]


def test_nothing_is_drawn_inside_a_sequence_or_a_character():
    stream = Stream()
    for data, settled in ((b"abc", True), (b"\x1b[3", False), (b"1m", True), (b"\xe2\x9c", False),
                          (b"\x93", True), (b"\x1b7", False), (b"\x1b8", True)):
        stream.feed(data)
        assert stream.settled is settled, data


def test_each_milestone_comes_once_and_repeats_are_thinned():
    marks = Milestones(b"key")
    found = [m for _ in range(10000) for m in marks.of("ok", False)]
    assert len(found) == len(set(found)) < 160


def test_counters_meet_at_the_same_levels():
    def run(total, step):
        marks, out = Milestones(b"key"), {}
        for i in range(0, total + 1, step):
            for mark in marks.of("frame= %d fps=%d" % (i, i % 7), True):
                out[mark] = i
        return out
    fast, slow = run(3000, 50), run(3000, 7)
    shared = [(fast[m], slow[m]) for m in fast if m in slow and fast[m] > 500]
    assert len(shared) > 15
    assert all(abs(a - b) <= 60 for a, b in shared)


def test_very_long_output_is_only_counted():
    stream, marks, found = Stream(), Milestones(b"key"), 0
    for i in range(FULL_LINES * 10 // 100):
        for text, soft in stream.feed(b"".join(b"line %d of a log\n" % (i * 100 + k) for k in range(100))):
            found += len(marks.of(text, soft))
    assert stream.lines == FULL_LINES * 10
    late = stream.feed(b"x\n" * FULL_LINES * 3)
    assert late and all(text.startswith("lines printed") for text, _ in late)


def test_the_key_changes_every_fingerprint():
    assert Milestones(b"one").of("hello", False) != Milestones(b"two").of("hello", False)
