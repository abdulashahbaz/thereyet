"""How wrong is the time left? Replays the recordings and compares the methods.

    python bench/score.py              the final set, the table of the README
    python bench/score.py --tuning     the commands that were used while tuning
    python bench/score.py --each       one line per command as well

Every run is predicted from the runs before it, as in real use, when a quarter, half and three
quarters of it are over. The error is the difference between predicted and true time left, as
a share of the whole run: 10 means 6 seconds off in a run of a minute.
"""
import gzip
import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean, median

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]

from thereyet.estimate import Estimator         # noqa: E402
from thereyet.history import KEEP_RUNS, Run     # noqa: E402

POINTS = (0.25, 0.5, 0.75)


def average(name, before, now, at):
    """The simple method: average of the earlier durations minus the time that has passed."""
    return max(0.0, mean(r["took"] for r in before) - at)


def last_run(name, before, now, at):
    return max(0.0, before[-1]["took"] - at)


def eta_method(name, before, now, at):
    """Matching of github.com/Sorix/eta (progress/*.go), rewritten from its source: newest run,
    first match after the last one, exact line first and then with the numbers taken out."""
    weight, total, summed = 1.0, 0.0, 0.0
    for run in reversed(before[-10:]):
        summed += run["took"] * weight
        total += weight
        weight *= 0.7
    expected = summed / total
    reference = before[-1]
    exact, loose = defaultdict(list), defaultdict(list)
    for i, (_, a, b) in enumerate(reference["hard"]):
        exact[a].append(i)
        loose[b].append(i)
    position, confirmed, shift = -1, 0.0, 0.0
    for t, a, b in now["hard"]:
        if t > at:
            break
        found = next((i for i in exact.get(a, ()) if i > position), None)
        if found is None:
            found = next((i for i in loose.get(b, ()) if i > position), None)
        if found is not None:
            position = found
            confirmed = min(1.0, reference["hard"][found][0] / reference["took"]) * expected
            shift = confirmed - t
    return max(0.0, expected - max(confirmed, at + shift))


def pb_method(name, before, now, at):
    """Matching of github.com/cenkalti/pb, rewritten from its source: the n-th time that a line
    comes is looked up in the last run. It shows a position, the time left is what follows."""
    seen, where = defaultdict(list), 0.0
    for t, a, _ in before[-1]["hard"]:
        seen[a].append(t)
    count = defaultdict(int)
    for t, a, _ in now["hard"]:
        if t > at:
            break
        count[a] += 1
        if count[a] <= len(seen.get(a, ())):
            where = seen[a][count[a] - 1]
    return max(0.0, before[-1]["took"] - where)


def own_bar(name, before, now, at):
    """What the tool itself says. A percentage is stretched evenly over the time so far."""
    said = [(t, kind, value) for t, kind, value in now["own"] if t <= at]
    if not said:
        return None
    t, kind, value = said[-1]
    if kind == "left":
        return max(0.0, value - (at - t))
    return at * (1 - value) / value if value > 0 else None


def ours(name, before, now, at):
    return estimate(before, now, at).remaining


def estimate(before, now, at):
    estimator = Estimator([Run.from_json(Run(r["took"], r["marks"], r["exit"]).to_json())
                           for r in before[-KEEP_RUNS:]])
    for t, mark in now["marks"]:
        if t > at:
            break
        estimator.see([mark], t)
    return estimator.estimate(at)


METHODS = [("yet", ours), ("average - passed", average), ("last run - passed", last_run),
           ("matching of Sorix/eta", eta_method), ("matching of cenkalti/pb", pb_method),
           ("bar of the tool", own_bar)]


def load(names):
    for name in names:
        path = HERE / "recordings" / (name + ".json.gz")
        if path.exists():
            yield name, json.loads(gzip.decompress(path.read_bytes()))


def errors_of(name, runs, methods):
    """{method: [(point, label, error in percent, error in seconds)]}"""
    out = defaultdict(list)
    for i, now in enumerate(runs):
        good = [r for r in runs[:i] if r["exit"] == 0]
        if not good or now["exit"] != 0:
            continue
        for point in POINTS:
            at = point * now["took"]
            for title, method in methods:
                # The simple methods see successful runs only. Ours gets all of them, as in use.
                left = method(name, runs[:i] if method is ours else good, now, at)
                if left is not None:
                    off = abs(left - (now["took"] - at))
                    out[title].append((point, now["label"], 100 * off / now["took"], off))
    return out


def row(title, errors):
    cells = []
    for point in POINTS:
        values = [e[2] for e in errors if e[0] == point]
        cells.append("%6.1f" % mean(values) if values else "     -")
    values = sorted(e[2] for e in errors)
    return "%-26s %s   %6.1f   %6.1f   %6.1f" % (
        title, " ".join(cells), mean(values), median(values), values[int(0.9 * len(values))])


HEAD = "%-26s %6s %6s %6s   %6s   %6s   %6s" % ("error in % of the run", "at 25%", "at 50%",
                                              "at 75%", "mean", "median", "p90")


def main():
    import suite
    names = suite.FINAL
    if "--tuning" in sys.argv:
        names = sorted(set(suite.COMMANDS) - set(suite.FINAL))
    everything, better, worse = defaultdict(list), [], []
    hits = total = 0
    for name, runs in load(names):
        errors = errors_of(name, runs, METHODS)
        for title, values in errors.items():
            everything[title] += values
        mine, simple = (mean(e[2] for e in errors[t]) for t in ("yet", "average - passed"))
        (better if mine < simple else worse).append(name)
        for i, now in enumerate(runs):
            if now["exit"] == 0 and i:
                for point in POINTS:
                    e = estimate(runs[:i], now, point * now["took"])
                    hits += e.low <= (1 - point) * now["took"] <= e.high
                    total += 1
        if "--each" in sys.argv:
            print("\n%s, %d runs, %.0f to %.0f s, %d lines" % (
                name, len(runs), min(r["took"] for r in runs), max(r["took"] for r in runs),
                runs[-1]["lines"]))
            print(HEAD)
            for title, _ in METHODS:
                if errors[title]:
                    print(row(title, errors[title]))
    print("\n%d commands, %d predictions" % (len(better) + len(worse), len(everything["yet"])))
    print(HEAD)
    for title, _ in METHODS:
        if everything[title]:
            print(row(title, everything[title]))
    own = [n for n, runs in load(names) if any(r["own"] for r in runs)]
    if own:
        print("\nOnly the commands with a bar of their own (%s)" % ", ".join(own))
        subset = defaultdict(list)
        for name, runs in load(own):
            for title, values in errors_of(name, runs, METHODS).items():
                subset[title] += values
        for title, _ in METHODS:
            print(row(title, subset[title]))
    print("\nbetter than the simple method on %d of %d commands%s" % (
        len(better), len(better) + len(worse), ", not on " + ", ".join(worse) if worse else ""))
    print("the range that is shown held the true time in %.0f%% of the cases" % (100 * hits / total))


if __name__ == "__main__":
    main()
