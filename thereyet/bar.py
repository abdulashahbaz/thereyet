"""The bar on the last row of the terminal.

The last row is taken out of the scrolling area, and the command is told that its terminal
is one row shorter. So the command never writes there and we never write anywhere else.
"""
import math
import os
import re
import shutil

SAVE, RESTORE = "\x1b7", "\x1b8"
RED_FREE = {"fill": "38;5;43", "rest": "38;5;240", "late": "38;5;214", "text": "0", "dim": "38;5;245"}


def clock(seconds):
    seconds = max(0, int(round(seconds)))
    if seconds < 60:
        return "%d s" % seconds
    if seconds < 3600:
        return "%d:%02d min" % divmod(seconds, 60)
    return "%d:%02d h" % divmod(seconds // 60, 60)


def rounded(seconds):
    """No false precision: 47 s, 1:20 min (not 1:23), 12 min."""
    if seconds < 20:
        return max(1, int(round(seconds)))
    if seconds < 60:
        return int(round(seconds / 5.0)) * 5
    if seconds < 600:
        return int(round(seconds / 10.0)) * 10
    return int(round(seconds / 60.0)) * 60


class Bar:
    def __init__(self, terminal, describe, color=True, taskbar=False):
        """describe(seconds) gives a View, or None while there is nothing to show."""
        self._terminal = terminal
        self._describe = describe
        self._color = color
        self._taskbar = taskbar
        self._reserved = False
        self._shown = None
        self._stream = None
        self._pending = False
        self._reserve()

    # --- the row ---------------------------------------------------------------------

    def _reserve(self):
        t = self._terminal
        if t.rows < 6 or t.cols < 24:
            return
        self._reserved = True
        t.reserved = 1
        # Move the text up by one row if the cursor stands on the last row, then fence it off.
        self._write("\x1bD\x1b[1A" + SAVE + "\x1b[1;%dr" % (t.rows - 1) + RESTORE)

    def _write(self, text):
        self._terminal.write(text.encode("utf-8"))

    def resize(self, cols, rows):
        t = self._terminal
        was = self._reserved
        t.cols, t.rows = cols, rows
        self._reserved, t.reserved = False, 0
        if was and rows >= 6 and cols >= 24:
            self._reserved, t.reserved = True, 1
            self._write(SAVE + "\x1b[1;%dr" % (rows - 1) + RESTORE)
        self._shown = None

    def after_output(self, stream):
        """Called right after output of the command went to the screen."""
        self._stream = stream
        if stream.disturbed and self._reserved:
            stream.disturbed = False
            self._pending = True
        if self._pending and stream.settled and not stream.alternate:
            self._pending = False
            row = "\x1b[1;%dr" % (self._terminal.rows - 1)
            self._write(SAVE + row + RESTORE)
            self._draw(self._shown)

    def tick(self, seconds):
        if not self._reserved:
            return
        stream = self._stream
        if stream and (stream.alternate or not stream.settled):
            return
        view = self._describe(seconds)
        if view is not None:
            text = self._render(view)
            if text != self._shown:
                self._draw(text)

    def _draw(self, text):
        self._shown = text
        if text:
            self._write(SAVE + "\x1b[%d;1H\x1b[0m%s\x1b[0m\x1b[K" % (self._terminal.rows, text) + RESTORE)

    def remove(self):
        if self._reserved:
            self._reserved = False
            self._write(SAVE + "\x1b[r\x1b[%d;1H\x1b[0m\x1b[K" % self._terminal.rows + RESTORE
                        + ("\x1b]9;4;0;0\x07" if self._taskbar else ""))
            self._terminal.reserved = 0

    def _render(self, view):
        return view
