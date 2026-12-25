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
PACE_DOUBT = 0.15       # share of the work after which the measured pace counts for half
SKIP_DOUBT = 0.15       # the same for the share of steps that are skipped today
OVERDUE = 0.25          # expected extra wait per second that a step has been late
LATENESS_WINDOW = 8
PACE_FIT = 2.5          # how much a run at another pace loses in weight
NEARBY = 0.15           # a line that does not come may be missing today, so allow for the next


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
        self.usual_lateness = 0.0       # how far lines are out of order between earlier runs

    def compare_order(self, other):
        """Tests that run in parallel print in another order every time. Learn how far apart."""
        late, front = [], 0.0
        for _, mark in other.marks:
            i = self._index.get(mark)
            if i is not None:
                late.append(max(0.0, front - self._times[i]))
                front = max(front, self._times[i])
        if late:
            self.usual_lateness = sorted(late)[int(0.9 * len(late))]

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

    def _look_ahead(self):
        """Work still to come, size of the next step, and share of the steps skipped so far.

        Milestones behind the front that never came were skipped today. Unless lines come in
        a different order every time: then they are only late, and still count.
        """
        if self._ahead is None:
            reach = self._front - max(1.3 * sorted(self._lateness)[-2], self.usual_lateness)
            start = bisect_right(self._times, reach) if reach > 0 else 0
            ahead, step, near = self._tail, 0.0, self._front + NEARBY * self.total
            for i in range(start, len(self._times)):
                if self._unseen[i]:
                    ahead += self._cost[i]
                    if self._times[i] > self._front and self._times[i] - self._cost[i] <= near:
                        step += self._cost[i]
            missing = sum(self._unseen[:start])
            if self.total - self._tail <= near:
                step += self._tail
            self._ahead = (ahead, step,
                           missing / (missing + self.found) if missing else 0.0)
        return self._ahead

    def _pace(self, now, done, sure):
        """Milestones that never came: was their work skipped, or done under another name?
        Takes the answer that makes the pace of today most like the pace of then."""
        if now < 0.01 or done < 0.01:
            return 1.0, 1.0, 0.0
        pace = min(max(1.0, now / done), now / max(sure, 0.01))
        skipped = max(0.0, 1.0 - now / pace / done)
        # A pace that is far from normal is no accident, so it is trusted earlier.
        share = done / self.total
        doubt = PACE_DOUBT / (1.0 + (math.log(pace) / 0.3) ** 2)
        return pace ** (share / (share + doubt)), pace, skipped

    def remaining(self, now):
        """Returns (seconds left, measured pace, seconds that the current step is overdue)."""
        ahead, step, missing = self._look_ahead()
        done = self.total - ahead
        pace, raw, skipped = self._pace(self._last, done, self._sure)
        silent = now - self._last
        overdue = max(0.0, silent - step * pace)
        if overdue:
            pace, raw, skipped = self._pace(now, done + step, self._sure + step)
            left = pace * (ahead - step) + OVERDUE * overdue
        else:
            left = pace * ahead - silent
        share = done / self.total
        left *= 1.0 - min(skipped, missing) * share / (share + SKIP_DOUBT)
        return left, raw, overdue


def usable(runs):
    """Failed runs often stopped early. They count only when they went most of the way."""
    good = [r for r in runs if r.code == 0]
    if not good:
        return list(runs)
    typical = sorted(r.took for r in good)[len(good) // 2]
    return [r for r in runs if r.code == 0 or r.took >= 0.8 * typical]


def middle(pairs):
    """Weighted median, between the two nearest values. One odd run does not move it much."""
    pairs = sorted(pairs)
    half, below, last = sum(w for _, w in pairs) / 2, 0.0, None
    for value, weight in pairs:
        centre = below + weight / 2
        if centre >= half:
            if last is None:
                return value
            return last[0] + (value - last[0]) * (half - last[1]) / (centre - last[1])
        below += weight
        last = value, centre
    return last[0]


class Estimator:
    def __init__(self, runs):
        runs = usable(runs)
        self.references = [Reference(run, run.likeness * RECENCY ** age)
                           for age, run in enumerate(reversed(runs))]
        for one, other in zip(self.references, self.references[1:]):
            one.compare_order(other)
            other.compare_order(one)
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
            fit *= math.exp(-PACE_FIT * math.log(pace) ** 2)
            fit *= math.exp(-3 * overdue / r.total)
            answers.append((left, r.weight * fit + 1e-12, overdue, r))
        left = middle([(a[0], a[1]) for a in answers])
        usual = middle([(a[3].total, a[1]) for a in answers])
        weight = sum(a[1] for a in answers)
        # Late means: everything we know of is done, and still it goes on.
        work = middle([(a[0] - OVERDUE * a[2], a[1]) for a in answers])
        late = now > 1.03 * usual + 0.5 and work < 0.05 * usual
        spread = math.sqrt(sum(a[1] * (a[0] - left) ** 2 for a in answers) / weight)
        margin = 1.3 * spread + 0.1 * left + 0.25 * usual / (1 + len(answers))
        return Estimate(left, max(0.0, left - margin), left + margin, late, usual,
                        best / self.seen if self.seen else 0.0)
