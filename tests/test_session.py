"""What is said to the user."""
import pytest

from thereyet.bar import clock, rounded
from thereyet.history import History, Run
from thereyet.session import Session

ARGV, FOLDER = ["make"], "/project"


@pytest.fixture
def history(tmp_path):
    return History(tmp_path)


def play(session, steps, until=None):
    """steps: [(line, seconds it takes)]. Returns the time at the end."""
    now = 0.0
    for line, seconds in steps:
        session.on_lines(now, [(line, False)])
        now += seconds
        if until and now >= until:
            return until
    return now


STEPS = [("configure", 4), ("compile", 20), ("link", 6), ("test", 30)]


def remember(history, steps, times=3):
    for _ in range(times):
        session = Session(history, ARGV, FOLDER)
        session.end(0, play(session, steps), False)


def test_first_run_says_learning(history):
    view = Session(history, ARGV, FOLDER).view(12)
    assert view.share is None and "learning, 12 s so far" in view.text


def test_time_left_and_note_about_a_slow_day(history):
    remember(history, STEPS)
    session = Session(history, ARGV, FOLDER)
    now = play(session, STEPS, until=30)
    for _ in range(20):
        view = session.view(now)
    assert view.text == "30 s left" and view.share == pytest.approx(0.5, abs=0.02) and not view.note

    slow = Session(history, ARGV, FOLDER)
    now = play(slow, [(line, 2 * seconds) for line, seconds in STEPS], until=60)
    assert "slower than usual" in slow.view(now).note


def test_late_is_said_without_a_percentage(history):
    remember(history, STEPS)
    session = Session(history, ARGV, FOLDER)
    play(session, STEPS)
    view = session.view(75)
    assert view.late and "over the usual 1:00 min" in view.text


def test_similar_command_is_named_as_such(history):
    history.save(["pytest", "-k", "one", "tests"], FOLDER, Run(30, [], 0))
    view = Session(history, ["pytest", "-k", "two", "tests"], FOLDER).view(10)
    assert view.text == "maybe 20 s left" and "similar" in view.note


def test_cancelled_runs_are_not_remembered(history):
    session = Session(history, ARGV, FOLDER)
    session.end(0, play(session, STEPS), True)
    assert history.load(ARGV, FOLDER) == []


def test_the_slow_step_is_named(history):
    remember(history, STEPS)
    session = Session(history, ARGV, FOLDER)
    end = play(session, [(line, 50 if line == "compile" else s) for line, s in STEPS])
    assert session.slow_step(end) == (
        '30 s slower than usual, most of it after "compile": 50 s instead of 20 s')
    normal = Session(history, ARGV, FOLDER)
    assert normal.slow_step(play(normal, STEPS)) is None


def test_words_for_times():
    assert [clock(s) for s in (0.4, 48, 80, 7500)] == ["0 s", "48 s", "1:20 min", "2:05 h"]
    assert [rounded(s) for s in (0.2, 7.4, 23, 58, 312, 700)] == [1, 7, 25, 60, 310, 720]
