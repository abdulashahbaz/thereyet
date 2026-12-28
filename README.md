# thereyet

**A progress bar for any command, learned from its earlier runs.**

![Two real runs of the same command, one above the other. The first says "learning", the second shows a bar with the time left](docs/demo.gif)

Two real runs of this project's own tests. pytest counts tests, and the last few are the slow ones.

Put `yet` in front of a slow command. The first run teaches it how the command goes. From the
second run on you see how far it is and how long it still takes.

    pip install git+https://github.com/abdulashahbaz/thereyet

(or `pipx install`, or `uv tool install`, with the same address). Python 3.9 or newer, no other
dependencies, nothing to configure.

    yet npm test
    yet pytest -v
    yet "npm ci && npm run build"      # a whole line goes in quotes
    yet --last                         # where did the time go, compared with other days?

The command does not notice. Its output, colours, prompts, exit code and Ctrl+C stay as they are.
When the output goes to a file or a pipe, not one byte is added to it. (In a terminal, one line at the end
says where the time was lost, if a run was much slower than usual.) `python bench/overhead.py` compares 14
commands with and without `yet` in pipes and in a terminal, 40 of 40 checks were the same, and so were
colours, typing at a prompt, a hidden password and Ctrl+C.

## How good is the guess?

**Good from the middle of a run on, no better than a timer in the first quarter.** That is the short
answer, and this is the long one. 26 real commands (npm, jest, pytest, mypy, pip, ffmpeg, git ...) were
recorded eight or nine times each: on a cold and on a warm cache, with fewer tests, with a computer slowed
down to one or two cores. 17 of them were used for tuning. The other 9 were scored once, at the end,
after the method had been frozen. Every run is predicted from the ones before it.

Error of the time left on those 9, in percent of the whole run, average of 70 runs (smaller is better):

| | after 25% | after 50% | after 75% |
|---|---|---|---|
| **yet** | 44.5 | **31.4** | **27.6** |
| average of the earlier runs minus time passed | 49.1 | 47.5 | 43.9 |
| median of the earlier runs minus time passed | **42.9** | 41.0 | 36.3 |
| matching like [Sorix/eta](https://github.com/Sorix/eta) | 52.1 | 47.5 | 40.3 |
| matching like [cenkalti/pb](https://github.com/cenkalti/pb) | 76.9 | 77.4 | 84.5 |

    python bench/score.py            # these numbers, about 3 seconds, needs nothing but Python
    python bench/score.py --each     # every command on its own

The averages are high because of a few bad misses. Over all three points together the typical error (median)
is 16% for `yet`, 23% for the average and 20% for the median of earlier runs.

Where it is **not** better:

- **In the first quarter.** Too few lines have come by. On ordinary runs, where nothing was slowed down
  or changed, the plain median is clearly better there (27.9 against 38.6), and over the whole run it is
  just as good (27.2 against 27.0).
- **Compared with the median, the lead may be luck.** It is 5.6 points over all, but with only 9 commands the
  95% interval goes from 13.2 points better to 1.7 worse. The lead over the average is safe (4.0 to 22.2 points).
- **Commands that print next to nothing.** `deno cache` was worse than both timers (25 against 14).
  `babel` and `git clone` were about even. Of the 17 tuning commands, a silent script and `tar` were not better.
- **When there is suddenly nothing to do.** An unchanged `sphinx` build took 2 s and not 10, and everybody was
  far off, `yet` too.

The 17 tuning commands look better (21.2 against 39.3 for the average and 32.5 for the median), as tuning
commands always do. When a range is shown, the true time was inside it in 80% of the cases.

## How it works

A timer that shows "average minus elapsed" is wrong as soon as something is different today: the
machine is busy, the cache is warm, a step is skipped, there are more tests. So `yet` looks at
**what the command prints** and finds the same place in the earlier runs.

1. **Lines become milestones.** Times, sizes, hashes, dates and temporary paths are taken out of
   each line, so `ok parses 17 files (12 ms)` is the same line tomorrow. Lines that repeat are
   numbered ("the 40th line of this kind"). Percentages and counters such as `12/340` are milestones
   too. Lines that are painted over (spinners, live tables) count once, because how often they appear
   depends on the clock and not on the work.
2. **Every earlier run gives its own answer.** Which of its work is still to come? How fast are we
   today compared with then? Were steps left out, or did their lines only get new names? Are lines
   out of order because tests run in parallel? How far they usually are out of order is learned as well.
3. **The answers are weighed.** Runs that resemble today's run count more: the same lines, the same
   speed, recent, and no step that should have come long ago. The result is the weighted median, so
   one strange run does little harm. When the answers are far apart you see a range ("20 to 45 s
   left") and not a false number.

It says what it does not know. The first run says "learning". A command with new arguments goes by
its nearest relative in the same folder and says so. When everything known is done and the command
still runs, the bar turns amber and says "12 s over the usual 1:10 min". It never waits at 99 percent.

The bar has the last row of the terminal for itself. The command is told that the window is one row
shorter and runs in a pseudo terminal, so it behaves as always.

### What is stored

No output, ever. A run is kept as fingerprints of 24 bits with a time next to each. They are made
with a random key that never leaves your computer. Next to them stand the folder, the name of the
program and up to three plain words such as `run build`. Everything that looks like an option, a value
or an address becomes `...` there, and is only kept as a fingerprint to find similar commands. [A test](tests/test_history.py) runs a command that prints
passwords and then reads every byte that was written. (Somebody who has this folder with the key could
still test a guess: "was this very line printed?") The last ten runs of each command are kept, up
to about 100 KB, in `%LOCALAPPDATA%\thereyet`, `~/Library/Application Support/thereyet` or
`~/.local/share/thereyet`.

    yet --list                  # what is remembered
    yet --forget npm test       # forget one command in this folder
    yet --forget --all

There is no network access, no account and no telemetry in the code.

## Limits

- **Only Windows 11 with Python 3.12 was tested.** The macOS and Linux part is written and has tests, but it
  has never run, and neither have other versions of Python. The first run of the test workflow will tell.
- All recordings come from one Windows computer that was busy with other work at the time, so "the same"
  run could take twice as long. Most commands took 3 to 60 seconds. Runs of many minutes are hardly tested.
- The first run has no bar. There is nothing to learn from.
- A command that prints nothing until the end gets the plain "usual time minus elapsed".
- It costs time: 0.2 to 0.5 s per run (`python bench/overhead.py`, medians, measured twice). A program that
  does nothing took 0.19 s longer in a terminal, and 9,000 lines at once 0.25 to 0.30 s. In a pipe it was
  0.15 to 0.17 s and 0.43 to 0.47 s. So it is not for commands that take a second.
- After one earlier run the range is wide ("16 to 35 s left"). It gets narrower with every run.
- Each command is learned per folder. Another branch with other tests is the same command to it.
- In Git Bash windows (mintty) on Windows there is no bar, because Python sees no terminal there.
- What you type ahead for the next prompt goes to the running command and is lost with it.
- A server that the command leaves in the background loses its terminal when the command ends.
- `sudo` may ask for the password again, because it sees a new terminal. Ctrl+Z does nothing.
- Full screen programs (`vim`, `htop`) work, but there is no point.

## Compared with others

The idea is not new. Two small projects had it before, and the benchmark above runs their way of
matching as well (rewritten from their source, so the numbers are mine and not theirs). Read in December 2026:

| | for which commands | where the time left comes from | output and terminal |
|---|---|---|---|
| **thereyet** | any | up to ten earlier runs, matched by the output | unchanged, the command keeps a terminal, also on Windows |
| [Sorix/eta](https://github.com/Sorix/eta) | any | earlier runs, the newest one is matched by the output | visible; macOS and Linux; calls itself "in alpha-test", built from source |
| [cenkalti/pb](https://github.com/cenkalti/pb) | any | the last run, matched by the output | hidden behind the bar, opens in a pager at the end |
| [aioobe/eta](https://github.com/aioobe/eta) | when you know the target value and a command that prints how far it is | speed of the present run | not touched |
| [progress](https://github.com/Xfennec/progress) | `cp`, `mv`, `dd`, `tar`, `gzip` and others that read files | position in the open file | not touched; Linux, FreeBSD, macOS |
| [ProgressLine](https://github.com/kattouf/ProgressLine) | any | shows activity, no time left | read from a pipe and folded into one line; macOS and Linux |

Some tools count their own work, and [ninja](https://ninja-build.org/manual.html) even predicts its
remaining time since 1.12. `yet` is for everything else, and for lines that run five tools one after
the other.

## Why Python?

`yet` needs a pseudo terminal, on every system, with one line to install. Python has one in its
standard library for macOS and Linux and can call the one of Windows through `ctypes`, so this is one
small package without compiled parts. Node would need a native add-on for it, and a Go or Rust
program a binary for every system.

## License

MIT. The pictures use the fonts IBM Plex Mono and Bricolage Grotesque, both under the SIL Open Font
License ([docs/source/fonts](docs/source/fonts)).
