"""Turns the raw output of a command into milestones: small fingerprints that come back
in the next run even when numbers, times, paths and the order of lines change.

No text leaves this module. A milestone is 24 bits of a keyed hash.
"""
import hashlib
import re
from bisect import bisect_right

ANSI = re.compile(
    rb"\x1b(?:\[([0-?]*)[ -/]*([@-~])"        # CSI, for example a colour or a cursor move
    rb"|\][^\x07\x1b]*(?:\x07|\x1b\\)"        # OSC, for example a window title
    rb"|[PX^_][^\x1b]*\x1b\\"                 # DCS and friends
    rb"|([ -/]*[0-OQ-WYZ\\`-~]))"                     # short ones, for example "save cursor"
    rb"|(\r?\n|\r)")
MAX_ESCAPE = 4096

FULL_LINES = 10000      # after this many lines they are only counted, to stay cheap
MAX_LINE = 400


class Stream:
    """Follows one output channel. feed() returns the lines that were finished by this chunk.

    A line is "soft" when it is being painted over (spinners, live tables). How often such a
    line shows up depends on the clock and not on the work, so only its first sight counts.
    """

    def __init__(self, rows=24):
        self._rest = b""            # bytes of an escape sequence that has not ended yet
        self._line = bytearray()
        self._rows = self._row = rows
        self._up = 0                # how many rows above the newest one we are painting
        self._overwritten = False
        self._return = False
        self.lines = 0
        self.alternate = False      # a full screen program such as vim is running
        self.saved = False          # the program has parked the cursor and will come back to it
        self.disturbed = False      # the program cleared the screen or changed the scroll region
        self.partial = False        # the chunk ended in the middle of a character

    def feed(self, data):
        self.partial = _cuts_character(data)
        if self.lines > FULL_LINES:
            return self._count(data)
        data = self._rest + (b"\r" if self._return else b"") + data
        self._rest = b""
        self._return = data.endswith(b"\r")         # "\n" may follow in the next chunk
        if self._return:
            data = data[:-1]
        out, at = [], 0
        for m in ANSI.finditer(data):
            self._line += data[at:m.start()]
            at = m.end()
            params, final, short, newline = m.groups()
            if newline:
                self._end_line(newline, out)
            elif final:
                self._csi(params, final, out)
            elif short == b"7":
                self.saved = True
            elif short == b"8":
                self.saved = False
            elif short == b"c":
                self.disturbed = True
        tail = data[at:]
        cut = tail.rfind(b"\x1b")
        if cut >= 0 and len(tail) - cut < MAX_ESCAPE:
            tail, self._rest = tail[:cut], tail[cut:]
        self._line += tail
        if len(self._line) > 65536:
            del self._line[MAX_LINE * 4:]
        return out

    @property
    def settled(self):
        """True when something may be drawn without cutting an escape sequence in half."""
        return not self._rest and not self.partial and not self.saved

    def finish(self):
        out = []
        self._end_line(b"\n", out)
        return out

    def _count(self, data):
        self._rest = b""
        cut = data.rfind(b"\x1b")
        if cut >= 0 and not ANSI.match(data, cut):
            self._rest = data[cut:cut + 1]
        before = self.lines
        self.lines += data.count(b"\n")
        return [("lines printed %d" % n, False) for n in _grid_between(before, self.lines)]

    def _end_line(self, newline, out):
        soft = self._overwritten or self._up > 0 or newline == b"\r"
        text = bytes(self._line[:MAX_LINE * 4]).decode("utf-8", "replace").strip()
        self._line.clear()
        if newline == b"\r":
            self._overwritten = True
        else:
            self._overwritten = False
            self._up = max(0, self._up - 1)
            self._row = min(self._row + 1, self._rows)
            self.lines += 1
        if text:
            out.append((text[:MAX_LINE], soft))

    def _csi(self, params, final, out):
        if final in b"AF":                                   # cursor up
            self._end_piece(out)
            self._go_up(int(params) if params.isdigit() else 1)
        elif final in b"Hf":                                 # cursor to an absolute place
            self._end_piece(out)
            row = params.split(b";")[0]
            self._go_up(self._row - (int(row) if row.isdigit() else 1))
        elif final == b"C":                                  # cursor right, used for spaces
            self._line += b" "
        elif final == b"G" or (final == b"K" and params == b"2"):
            self._end_piece(out)
            self._overwritten = True
        elif final == b"r" or (final == b"J" and params in (b"", b"0", b"2", b"3")):
            self.disturbed = True
            if params == b"2":
                self._row, self._up = 1, 0
        elif final == b"s":
            self.saved = True
        elif final == b"u":
            self.saved = False
        elif final in b"hl" and params in (b"?1049", b"?1047", b"?47"):
            self.alternate = final == b"h"
            self.disturbed = True

    def _go_up(self, rows):
        self._row = max(1, self._row - rows)
        self._up = max(0, self._up + rows)

    def _end_piece(self, out):
        text = bytes(self._line[:MAX_LINE * 4]).decode("utf-8", "replace").strip()
        self._line.clear()
        if text:
            out.append((text[:MAX_LINE], True))


def _cuts_character(data):
    for back in range(1, min(4, len(data)) + 1):
        byte = data[-back]
        if byte < 0x80:
            return False
        if byte >= 0xC0:
            return back < (2 if byte < 0xE0 else 3 if byte < 0xF0 else 4)
    return False


# --- what counts as the same line -------------------------------------------------------

_UNITS = (r"(?:ms|msec|s|secs?|seconds?|m|mins?|minutes?|h|hrs?|hours?|us|\u00b5s|ns"
          r"|[kKMGT]?i?B|bytes?|[kKMGT]i?B/s|[kKMGT]?bits/s|it/s|s/it)")
VOLATILE = [
    # dates and clock times
    re.compile(r"(?:\d{4}[-/.]\d\d[-/.]\d\d|\d\d[/.]\d\d[/.]\d{4})(?:[T ,]+\d\d:\d\d(?::\d\d)?(?:[.,]\d+)?)?Z?"),
    re.compile(r"\d{1,3}:\d\d(?::\d\d)?(?:[.,]\d+)?"),
    # durations, sizes and speeds
    re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*\s?" + _UNITS + r"(?![\w/=])"),
    # hashes, ids, addresses
    re.compile(r"(?<![0-9a-zA-Z])(?:0x)?(?=[0-9a-fA-F-]*\d)(?=[0-9a-fA-F-]*[a-fA-F])[0-9a-fA-F-]{7,}(?![0-9a-zA-Z])"),
    re.compile(r"(?=[\w+=-]*\d)(?=[\w+=-]*[A-Za-z])[\w+=-]{24,}"),
]
# anything below a temporary folder
TEMPORARY = re.compile(r"(?i)(?<=[\\/]tmp[\\/])[^\s\"':;,)]+|(?<=[\\/]temp[\\/])[^\s\"':;,)]+")
NOISE = re.compile("[\u2800-\u28ff\u2588-\u258f\u2500-\u257f]+")       # spinners, drawn bars
REPEATS = re.compile(r"([^\w\s])\1+")
SPACE = re.compile(r"\s+")
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
COUNTER = re.compile(r"(?<![\w.,:-])(\d+)(?:\s?(/|of)\s?(\d+)|(?:\.\d+)?\s?(%))?(?![\w:-]|[.,]\d)")


def without_volatile(text):
    text = NOISE.sub(" ", text)
    text = TEMPORARY.sub("~", text)
    if NUMBER.search(text):
        for pattern in VOLATILE:
            text = pattern.sub("~", text)
    return SPACE.sub(" ", REPEATS.sub(r"\1", text)).strip()


def template(text):
    return NUMBER.sub("#", text)


def _grid():
    """1, 2, 3 ... 20 and then steps of 5 percent."""
    n = 1
    while n < 10 ** 12:
        yield n
        n = max(n + 1, int(n * 1.05))


GRID = list(_grid())
GRID_SET = frozenset(GRID)


def _grid_between(low, high):
    return GRID[bisect_right(GRID, low):bisect_right(GRID, high)]


class _Counter:
    __slots__ = ("last", "rises", "falls", "level")

    def __init__(self, value):
        self.last, self.rises, self.falls, self.level = value, 0, 0, None


class Milestones:
    """Turns lines into fingerprints. Every fingerprint is given out once per run."""

    def __init__(self, key):
        self._key = key
        self._counts = {}
        self._counters = {}
        self._given = set()

    def fingerprint(self, text):
        digest = hashlib.blake2b(text.encode("utf-8", "replace"), digest_size=3, key=self._key)
        return int.from_bytes(digest.digest(), "big")

    def of(self, text, soft):
        exact = without_volatile(text)
        shape = template(exact)
        if not any(c.isalnum() for c in exact) and len(exact) > 1:
            exact = shape = "-"
        found = []
        count = self._counts.get(shape, 0)
        if not soft:
            count += 1
            self._counts[shape] = count
            if count in GRID_SET:
                found.append("n%d %s" % (count, shape))
        elif not count:
            self._counts[shape] = 1
            found.append("n1 " + shape)
        if exact != shape:
            if not soft:
                found.append("= " + exact)
            for m in COUNTER.finditer(exact):
                found += self._counter(exact, m)
        fresh = []
        for item in found:
            mark = self.fingerprint(item)
            if mark not in self._given:
                self._given.add(mark)
                fresh.append(mark)
        return fresh

    def _counter(self, text, m):
        """Numbers that grow (12/340, 45%, frame= 1200) are milestones at fixed levels."""
        number, slash, total, percent = m.groups()
        value = int(number[:15])
        where = "%s|%s" % (template(text[max(0, m.start() - 16):m.start()]), slash or percent or "")
        if total:
            total = int(total[:15])
            if total < 5 or value > total:
                return []
            level = value * 50 // total
        elif percent:
            if value > 100:
                return []
            level = value // 2
        else:
            level = None
        c = self._counters.get(where)
        if c is None:
            self._counters[where] = _Counter(value)
            return []
        if value < c.last:
            c.falls += 1
            c.rises = 0
            c.level = None
        elif value > c.last:
            c.rises += 1
        low, c.last = c.last, value
        if c.rises < 3 or c.falls > 2:
            return []
        if level is not None:
            if level == c.level:
                return []
            c.level = level
            return ["%% %s %d" % (where, level)]
        return ["> %s %d" % (where, n) for n in _grid_between(low, value)[-6:]]
