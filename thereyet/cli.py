"""The command `yet`."""
import os
import sys
import time

from . import __version__
from .bar import Bar, clock
from .command import NotFound, resolve
from .history import History, label
from .session import Session, compare

HELP = """yet: a progress bar for any command, learned from its earlier runs

  yet npm test                run it. The first time it learns, then there is a bar
  yet "make && make test"     a whole line goes in quotes

  yet --last                  where the time went in the last run in this folder
  yet --list                  what is remembered
  yet --forget npm test       forget one command in this folder
  yet --forget --all          forget everything
  yet --quiet npm test        learn, but show no bar
  yet --bell npm test         ring the terminal bell at the end
  yet --help, yet --version

Nothing of the output is ever stored, only keyed 24 bit fingerprints of lines and their times.
They are in %s"""


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    options = set()
    while len(argv) > 1 and argv[0] in ("--quiet", "--bell"):
        options.add(argv.pop(0))
    if not argv or argv[0] in ("--help", "-h"):
        from .history import data_folder
        return _say(HELP % data_folder())
    if argv[0] == "--version":
        return _say("yet " + __version__)
    if argv[0] in ("--list", "--last", "--forget"):
        try:
            history = History()
            return (_forget(history, argv[1:]) if argv[0] == "--forget" else
                    _list(history) if argv[0] == "--list" else _last(history))
        except OSError as error:
            print("yet: %s" % error, file=sys.stderr)
            return 1
    if argv[0] == "--":
        argv = argv[1:]
    elif argv[0].startswith("-"):
        print("yet: unknown option %s. Try yet --help" % argv[0], file=sys.stderr)
        return 2
    return _run(argv, options)


def _run(argv, options):
    try:
        resolved = resolve(argv)
    except NotFound as error:
        print(error, file=sys.stderr)
        return 127
    from .runner import Runner, system
    try:
        session = Session(History(), argv, os.getcwd())
    except Exception as error:          # whatever is wrong with the memory: just run the command
        session, reason = None, error

    def make_bar(terminal):
        if "--quiet" in options or session is None or os.environ.get("TERM") == "dumb":
            return None
        return Bar(terminal, session.view, color="NO_COLOR" not in os.environ,
                   taskbar=_knows_taskbar())

    runner = Runner(resolved, make_bar, session.on_lines if session else lambda *_: None)
    try:
        code, seconds = runner.run()
    except OSError as error:
        print("yet: cannot start %s: %s" % (argv[0], error), file=sys.stderr)
        return 126
    if "--bell" in options and sys.stderr.isatty():
        print(end="\a", file=sys.stderr, flush=True)
    if session:
        try:
            if runner.bar and code == 0:
                reason = session.slow_step(seconds)
                if reason:
                    print("yet: " + reason, file=sys.stderr, flush=True)
            session.end(code, seconds, runner.interrupted)
        except Exception as error:      # the command is done, its exit code must get through
            if sys.stderr.isatty():
                print("yet: could not remember this run: %s" % error, file=sys.stderr)
        if runner.trouble and os.environ.get("THEREYET_DEBUG"):
            print("yet: %r" % runner.trouble, file=sys.stderr)
    elif sys.stderr.isatty():
        print("yet: cannot remember runs: %s" % reason, file=sys.stderr)
    sys.stderr.flush()
    system.exit_like(code)


def _knows_taskbar():
    """Terminals that show progress in the taskbar or tab. Others may print the sequence."""
    return bool(os.environ.get("WT_SESSION") or os.environ.get("ConEmuANSI") == "ON"
                or os.environ.get("TERM_PROGRAM") in ("WezTerm", "ghostty"))


def _say(text):
    print(text)
    return 0


def _list(history):
    entries = history.entries()
    if not entries:
        return _say("Nothing is remembered yet.")
    for entry in entries:
        took = [r["took"] for r in entry["runs"] if r["exit"] == 0] or [r["took"] for r in entry["runs"]]
        print("%-32s %2d runs  usually %-10s %s" % (
            entry["command"], len(entry["runs"]), clock(sorted(took)[len(took) // 2]), entry["folder"]))
    size = sum(e["path"].stat().st_size for e in entries)
    return _say("\n%d command%s, %.0f KB in %s" % (
        len(entries), "" if len(entries) == 1 else "s", size / 1024, history.folder))


def _forget(history, argv):
    if not argv:
        print("yet: forget what? yet --forget npm test, or yet --forget --all", file=sys.stderr)
        return 2
    if argv == ["--all"]:
        count = history.forget()
    else:
        count = history.forget(history._path(argv, os.getcwd()))
    return _say("Forgot %d command%s." % (count, "" if count == 1 else "s"))


def _last(history):
    from .history import _runs
    here = os.path.normcase(os.getcwd())
    entry = next((e for e in history.entries() if os.path.normcase(e["folder"]) == here), None)
    if not entry:
        return _say("No command is remembered in this folder yet.")
    runs = _runs(entry, 1.0)
    run = runs[-1]
    earlier = [r for r in runs[:-1] if r.code == 0]
    ago = clock(max(0, time.time() - run.at))
    print("%s, %s ago: %s%s" % (entry["command"], ago, _fine(run.took),
                                "" if run.code == 0 else ", exit code %d" % run.code))
    if not earlier:
        return _say("There is no earlier run to compare it with.")
    usual = sorted(r.took for r in earlier)[len(earlier) // 2]
    off = run.took - usual
    print("usually %s, %s" % (_fine(usual), "so nothing special" if abs(off) < max(0.5, 0.05 * usual)
                              else "so %s %s" % (_fine(abs(off)), "slower" if off > 0 else "faster")))
    steps = [s for s in compare(run, earlier) if abs(s.now - s.usual) >= max(0.5, 0.03 * usual)]
    if steps:
        print("\n  when in the run          took        usually")
        for s in sorted(sorted(steps, key=lambda s: -abs(s.now - s.usual))[:6], key=lambda s: s.start):
            print("  %-22s   %-10s  %-10s %s" % (
                "%s to %s" % (_fine(s.start), _fine(s.end)), _fine(s.now), _fine(s.usual),
                "%+.1f s" % (s.now - s.usual)))
    return 0


def _fine(seconds):
    return "%.1f s" % seconds if seconds < 20 else clock(seconds)
