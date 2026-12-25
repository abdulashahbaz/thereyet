# thereyet

**A progress bar for any command, learned from its earlier runs.**

![Two real runs of the same command. The first says "learning", the second shows a bar with the time left](docs/demo.gif)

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
When the output goes to a file or a pipe, not one byte is added to it.

## How good is the guess?

@@NUMBERS@@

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

- **Only Windows 11 was tested by hand.** The macOS and Linux part is written and has tests, but it
  has not run on a real machine yet. The first run of the test workflow will tell.
- The first run has no bar. There is nothing to learn from.
- A command that prints nothing until the end gets the plain "usual time minus elapsed".
- It costs time: @@COST@@
- Each command is learned per folder. Another branch with other tests is the same command to it.
- In Git Bash windows (mintty) on Windows there is no bar, because Python sees no terminal there.
- What you type ahead for the next prompt goes to the running command and is lost with it.
- A server that the command leaves in the background loses its terminal when the command ends.
- `sudo` may ask for the password again, because it sees a new terminal. Ctrl+Z does nothing.
- Full screen programs (`vim`, `htop`) work, but there is no point.

## Compared with others

The idea is not new. Two small projects had it before, and the benchmark above runs their way of
matching as well (rewritten from their source, so the numbers are mine and not theirs).

| | for which commands | where the time left comes from | output and terminal |
|---|---|---|---|
| **thereyet** | any | up to ten earlier runs, matched by the output | unchanged, the command keeps a terminal, also on Windows |
| [Sorix/eta](https://github.com/Sorix/eta) | any | earlier runs, the newest one is matched by the output | visible, but the command writes to pipes; macOS and Linux; "alpha", built from source |
| [cenkalti/pb](https://github.com/cenkalti/pb) | any | the last run, matched by the output | hidden behind the bar, opens in a pager at the end |
| [aioobe/eta](https://github.com/aioobe/eta) | when you know the target value and a second command that prints the progress | speed of the present run | not touched |
| [progress](https://github.com/Xfennec/progress) | `cp`, `mv`, `dd`, `tar`, `gzip` and others that read files | position in the open file | not touched; Linux, FreeBSD, macOS |
| [ProgressLine](https://github.com/kattouf/ProgressLine) | any | shows activity, no time left | folded into one line; macOS and Linux |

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
