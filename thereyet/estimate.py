"""How much time is left? Compares the milestones of this run with those of earlier runs.

Every earlier run gives its own answer: which of its work is still to come, at the pace of
today. The answers are then weighed by how well that run resembles the present one.
"""
import math
from bisect import bisect_right
from collections import deque, namedtuple

# remaining: best guess in seconds. low, high: likely range. late: the usual time is over.
# usual: how long the command normally takes. matched: share of the output that was recognised.
Estimate = namedtuple("Estimate", "remaining low high late usual matched")

RECENCY = 0.85          # weight of a run compared with the one after it
PACE_TRUST = 0.25       # share of the work after which the measured pace counts for half
OVERDUE = 0.25          # expected extra wait per second that a step has been late
LATENESS_WINDOW = 8


class Reference:
    """Position of the present run inside one earlier run."""

    def __init__(self, run, weight):
        self.total = max(run.took, 0.01)
        self.weight = weight
        self.marks = run.marks
        self._times = [t for t, _ in run.marks]
        self._index = {mark: i for i, (_, mark) in enumerate(run.marks)}
        self._cost = [t - before for t, before in zip(self._times, [0.0] + self._times[:-1])]
        self._tail = self.total - (self._times[-1] if self._times else 0.0)
        self._unseen = bytearray(b"\1" * len(self._times))
        self._front = 0.0               # time in the earlier run of the furthest milestone seen
        self._lateness = deque([0.0] * LATENESS_WINDOW, LATENESS_WINDOW)
        self._sure = 0.0                # work of the milestones that were seen
        self._last = 0.0                # when the last known milestone came, in this run
        self._ahead = None              # cached work ahead
        self.found = 0

    def see(self, mark, now):
        i = self._index.get(mark)
        if i is None or not self._unseen[i]:
            return
        self._unseen[i] = 0
        self.found += 1
        self._sure += self._cost[i]
        self._last = now
        self._ahead = None
        t = self._times[i]
        self._lateness.append(max(0.0, self._front - t))
        self._front = max(self._front, t)

    def _work_ahead(self):
        """Work still to come, and the size of the next step.

        Milestones behind the front that never came were skipped today. Unless lines come in
        a different order every time: then they are only late, and still count.
        """
        if self._ahead is None:
            reach = self._front - sorted(self._lateness)[-2]
            start = bisect_right(self._times, reach) if reach > 0 else 0
            ahead, step, behind = self._tail, None, 0.0
            for i in range(start, len(self._times)):
                if self._unseen[i]:
                    ahead += self._cost[i]
                    if step is None and self._times[i] > self._front:
                        step = self._cost[i]
            self._ahead = ahead, self._tail if step is None else step
        return self._ahead

    def remaining(self, now):
        """Returns (seconds left, pace, seconds that the current step is overdue)."""
        ahead, step = self._work_ahead()
        done = self.total - ahead
        # Between "all unseen work was skipped" and "all of it was done under another name"
        # take what makes the pace of today most like the pace of then.
        silent = now - self._last
        within = min(silent, step)
        slowest = now / max(self._sure + within, 0.01)
        fastest = now / max(done + within, 0.01)
        pace = min(max(1.0, fastest), slowest)
        share = (done + within) / self.total
        pace = math.exp(math.log(pace) * share / (share + PACE_TRUST))
        overdue = max(0.0, silent - step * pace)
        left = pace * max(0.0, ahead - min(silent / pace, step))
        return left + OVERDUE * overdue, pace, overdue


def usable(runs):
    """Failed runs often stopped early. They count only when they went most of the way."""
    good = [r for r in runs if r.code == 0]
    if not good:
        return list(runs)
    typical = sorted(r.took for r in good)[len(good) // 2]
    return [r for r in runs if r.code == 0 or r.took >= 0.8 * typical]


class Estimator:
    def __init__(self, runs):
        runs = usable(runs)
        self.references = [Reference(run, run.likeness * RECENCY ** age)
                           for age, run in enumerate(reversed(runs))]
        self.seen = 0

    def see(self, marks, now):
        for mark in marks:
            self.seen += 1
            for reference in self.references:
                reference.see(mark, now)

    def estimate(self, now):
        if not self.references:
            return None
        best = max(r.found for r in self.references)
        answers = []
        for r in self.references:
            left, pace, overdue = r.remaining(now)
            fit = ((r.found + 1) / (best + 1)) ** 2
            fit *= math.exp(-2 * math.log(pace) ** 2)
            fit *= math.exp(-3 * overdue / r.total)
            answers.append((left, r.weight * fit + 1e-12, overdue, r))
        weight = sum(a[1] for a in answers)
        left = sum(a[0] * a[1] for a in answers) / weight
        usual = sum(a[3].total * a[1] for a in answers) / weight
        late = all(a[2] > 0.1 * a[3].total for a in answers) and now > usual
        spread = math.sqrt(sum(a[1] * (a[0] - left) ** 2 for a in answers) / weight)
        margin = 1.3 * spread + 0.1 * left + 0.25 * usual / (1 + len(answers))
        return Estimate(left, max(0.0, left - margin), left + margin, late, usual,
                        best / self.seen if self.seen else 0.0)
