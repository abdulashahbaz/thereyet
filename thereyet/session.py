"""One run of one command: learns from it, and says how far it is."""
import threading

from .bar import View, clock, rounded
from .estimate import Estimator
from .history import Run
from .lines import Milestones


class Session:
    def __init__(self, history, argv, cwd):
        self._history, self._argv, self._cwd = history, argv, cwd
        self._lock = threading.Lock()
        self._milestones = Milestones(history.secret)
        self._runs = history.load(argv, cwd)
        self._estimator = Estimator(self._runs)
        self._similar = bool(self._runs) and self._runs[0].likeness < 1
        self._marks = []
        self._texts = []            # only in memory, to name a slow step at the end
        self._share = 0.0

    def on_lines(self, seconds, lines):
        with self._lock:
            for text, soft in lines:
                marks = self._milestones.of(text, soft)
                self._marks += [(seconds, mark) for mark in marks]
                self._texts += [text] * len(marks)
                self._estimator.see(marks, seconds)

    def view(self, seconds):
        if seconds < 0.4:
            return None
        with self._lock:
            guess = self._estimator.estimate(seconds)
        if guess is None:
            return View(None, False, "learning, %s so far" % clock(seconds),
                        "next time you see how long it takes ")
        if guess.late:
            return View(1.0, True, "%s over the usual %s" % (
                clock(seconds - guess.usual), clock(guess.usual)), "")
        share = seconds / (seconds + max(guess.remaining, 0.2))
        if share > self._share or share < self._share - 0.03:       # small steps back look nervous
            self._share += (share - self._share) * 0.5
        if self._similar and not guess.matched:
            return View(self._share, False, "maybe %s left" % clock(rounded(guess.remaining)),
                        "going by a similar command ")
        low, high = rounded(guess.low), rounded(guess.high)
        if high > 1.5 * low and high - low > 3:
            text = "%s to %s left" % (low if high < 60 and low < 60 else clock(low), clock(high))
        else:
            text = "%s left" % clock(rounded(guess.remaining))
        off = seconds + guess.remaining - guess.usual
        note = ""
        if abs(off) > max(3, 0.15 * guess.usual):
            note = "%s %s than usual " % (clock(rounded(abs(off))), "slower" if off > 0 else "faster")
        return View(self._share, False, text, note)

    def end(self, code, seconds, interrupted):
        """Remembers the run. A run that was cancelled says nothing about the usual time."""
        if interrupted or (seconds < 0.3 and not self._marks):
            return
        self._history.save(self._argv, self._cwd, Run(seconds, self._marks, code, _now()))

    def slow_step(self, seconds):
        """For a run that took much longer than usual: where was the time lost?"""
        with self._lock:
            guess = self._estimator.estimate(seconds)
        if guess is None or self._similar:
            return None
        lost = seconds - guess.usual
        if lost < 5 or lost < 0.25 * guess.usual:
            return None
        steps = compare(Run(seconds, self._marks), [r for r in self._runs if r.code == 0])
        if not steps or steps[0].now - steps[0].usual < 0.5 * lost:
            return "%s slower than usual, spread over the whole run" % clock(lost)
        step = steps[0]
        after = "" if step.index is None else ' after "%s"' % self._texts[step.index][:60]
        return "%s slower than usual, most of it%s: %s instead of %s" % (
            clock(lost), after, clock(step.now), clock(step.usual))


class Step:
    """The time between two milestones that this run shares with an earlier one."""
    __slots__ = ("start", "end", "usual", "index")

    def __init__(self, start, end, usual, index):
        self.start, self.end, self.usual, self.index = start, end, usual, index

    @property
    def now(self):
        return self.end - self.start


def compare(run, earlier):
    """Steps of this run next to the most typical earlier run, biggest loss first."""
    if not earlier:
        return []
    typical = sorted(earlier, key=lambda r: r.took)[len(earlier) // 2]
    when = {mark: t for t, mark in typical.marks}
    steps, before, then, index = [], 0.0, 0.0, None
    for i, (t, mark) in enumerate(run.marks):
        if when.get(mark, -1) >= then:
            steps.append(Step(before, t, when[mark] - then, index))
            before, then, index = t, when[mark], i
    steps.append(Step(before, run.took, typical.took - then, index))
    return sorted(steps, key=lambda s: s.usual - s.now)


def _now():
    import time
    return time.time()
