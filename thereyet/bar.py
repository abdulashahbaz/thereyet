"""The bar on the last row of the terminal.

The last row is taken out of the scrolling area, and the command is told that its terminal
is one row shorter. So the command never writes there and we never write anywhere else.
"""
from collections import namedtuple

SAVE, RESTORE = "\x1b7", "\x1b8"
FILL, REST, LATE, DIM, PLAIN = "38;5;43", "38;5;238", "38;5;214", "38;5;245", "0"

# share: 0 to 1, or None while learning. late: the usual time is over, so no share is claimed.
View = namedtuple("View", "share late text note")


def clock(seconds):
    """48 s, 1:20 min, 2:05 h"""
    seconds = max(0, int(round(seconds)))
    if seconds < 60:
        return "%d s" % seconds
    if seconds < 3600:
        return "%d:%02d min" % divmod(seconds, 60)
    return "%d:%02d h" % divmod(seconds // 60, 60)


def rounded(seconds):
    """Steps of 1 s, 5 s, 10 s and 1 min, because the guess is not better than that."""
    step = 1 if seconds < 20 else 5 if seconds < 60 else 10 if seconds < 600 else 60
    return max(1, int(round(seconds / step)) * step)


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
        width = self._terminal.cols - 1
        text = " %s " % view.text
        if view.share is not None and not view.late:
            text = " %3d%% %s" % (int(view.share * 100), text)
        note = view.note if len(text) + len(view.note) + 16 <= width else ""
        room = width - len(text) - len(note) - 5
        out = self._ink(DIM, " yet ")
        if room >= 8:
            if view.share is None:
                out += self._ink(REST, "\u2508" * room)
            else:
                full = room if view.late else int(room * 2 * view.share) / 2
                whole = int(full)
                line = "\u2501" * whole + ("\u2578" if full > whole else "")
                out += self._ink(LATE if view.late else FILL, line)
                rest = "\u2501" if self._color else "\u2508"      # without colour the shape must tell
                out += self._ink(REST, rest * (room - len(line)))
        out += self._ink(LATE if view.late else PLAIN, text[:width - 5])
        if self._taskbar:
            state = "3;0" if view.share is None else "4;100" if view.late else "1;%d" % (view.share * 100)
            out += "\x1b]9;4;%s\x07" % state
        return out + self._ink(DIM, note)

    def _ink(self, color, text):
        return "\x1b[%sm%s\x1b[0m" % (color, text) if self._color and color != PLAIN else text
