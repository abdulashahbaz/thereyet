# Contributing

    pip install -e .[test]
    python -m pytest -q

Rules of the house:

- The command comes first. Output, order, exit code, colours, prompts and Ctrl+C must stay as they
  are without `yet`. A change that touches `runner.py`, `bar.py` or `pty_*.py` needs a test for that.
- No text of the output may reach the disk. `tests/test_history.py` checks it.
- No dependencies at run time.
- A better estimate is welcome when `python bench/score.py --tuning` gets better. Please do not tune
  on the final set.

A bar that was badly wrong is the most useful bug report. Say which command it was, how many runs
came before, and what `yet --last` prints. That output holds no text of your command's output.
