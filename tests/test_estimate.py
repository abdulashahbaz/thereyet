"""Made up runs with a known truth. The real commands are in bench/."""
import random

import pytest

from thereyet.estimate import Estimator
from thereyet.history import Run

TOTAL = 100.0


def job(steps, pace=1.0, code=0):
    """steps: [(name, seconds)], each prints its name when it is done."""
    now, marks = 0.0, []
    for name, seconds in steps:
        now += seconds * pace
        marks.append((now, name))
    return Run(now, marks, code)


STEPS = [(i, 100.0 * (1 + i % 7) / 157) for i in range(40)]


def left(before, now, at):
    e = Estimator(before)
    for t, mark in now.marks:
        if t <= at:
            e.see([mark], t)
    return e.estimate(at)


def off(before, now, share):
    """Error of the time left, in percent of the run."""
    at = share * now.took
    return 100 * abs(left(before, now, at).remaining - (now.took - at)) / now.took


def test_the_same_again():
    for share in (0.1, 0.25, 0.5, 0.75, 0.9):
        assert off([job(STEPS)] * 3, job(STEPS), share) < 3


@pytest.mark.parametrize("pace", [0.4, 0.7, 1.5, 3.0])
def test_slower_and_faster_machines(pace):
    before, now = [job(STEPS)] * 3, job(STEPS, pace)
    assert off(before, now, 0.5) < 16
    assert off(before, now, 0.75) < 6


def test_a_big_step_is_skipped():
    slow = [(0, 5.0), (1, 60.0)] + [(i, 1.0) for i in range(2, 37)]
    warm = [(0, 5.0)] + slow[2:]
    assert off([job(slow)] * 3, job(warm), 0.4) < 12


def test_lines_got_new_names():
    """Every third line changed its text, the work did not."""
    renamed = [(name if name % 3 else name + 1000, s) for name, s in STEPS]
    assert off([job(STEPS)] * 3, job(renamed), 0.5) < 6


def test_random_order():
    rng = random.Random(1)

    def shuffled():
        steps = STEPS[:]
        rng.shuffle(steps)
        return job(steps)
    before = [shuffled() for _ in range(4)]
    errors = [off(before, shuffled(), share) for share in (0.25, 0.5, 0.75) for _ in range(5)]
    assert sum(errors) / len(errors) < 12


def test_more_work_than_before():
    longer = [step for i, step in enumerate(STEPS) for step in ([step] if i % 4 else [step, (1000 + i, step[1])])]
    assert off([job(STEPS)] * 3, job(longer), 0.5) < 15


def test_without_output_the_ruled_out_runs_do_not_count():
    """Two kinds of runs, 5 s and 30 s. After 10 s it can only be the long kind."""
    before = [Run(t, []) for t in (5, 30, 5, 30, 5)]
    assert left(before, Run(30, []), 10).remaining == pytest.approx(20, abs=4)


def test_earlier_runs_that_disagree():
    """With and without a cache. The lines tell which one it is."""
    cold = [("download %d" % i, 4.0) for i in range(20)] + [("build", 20.0)]
    warm = [("cached", 1.0), ("build", 20.0)]
    before = [job(cold), job(warm), job(cold), job(warm)]
    assert off(before, job(cold), 0.5) < 5
    assert off(before, job(warm), 0.5) < 15


def test_early_failures_do_not_count_as_short_runs():
    before = [job(STEPS), Run(2, [(1, 0)], code=1), Run(2, [(1, 0)], code=1)]
    assert off(before, job(STEPS), 0.25) < 3


def test_a_suite_that_always_fails_is_still_learned():
    assert off([job(STEPS, code=1)] * 2, job(STEPS), 0.5) < 3


def test_late_is_said_only_when_it_is_late():
    before = [Run(10, []), Run(11, []), Run(10, [])]
    assert not left(before, Run(99, []), 9).late
    assert left(before, Run(99, []), 14).late


def test_the_range_is_wider_with_one_earlier_run():
    one, many = left([job(STEPS)], job(STEPS), 30), left([job(STEPS)] * 6, job(STEPS), 30)
    assert one.high - one.low > many.high - many.low
    assert one.low <= 70 <= one.high


def test_nothing_known():
    assert Estimator([]).estimate(3) is None
