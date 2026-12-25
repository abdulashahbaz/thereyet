"""Runs the command and stays out of its way.

One thread per channel copies bytes the moment they arrive and only then looks at them.
Everything that fails on our side (history, bar, estimate) is dropped; the command goes on.
"""
import re
import signal
import sys
import threading
import time

from .lines import Stream

if sys.platform == "win32":
    from . import pty_windows as system
else:
    from . import pty_posix as system

TICK = 0.1
CTRL_C = re.compile(rb"\x03|\x1b\[67;\d*;3;1;")      # plain, or as a Windows key record


class Runner:
    def __init__(self, resolved, make_bar, on_lines):
        """make_bar(terminal) gives the bar, on_lines(seconds, lines) is called with new lines."""
        self._resolved = resolved
        self._make_bar = make_bar
        self._on_lines = on_lines
        self._lock = threading.Lock()
        self._last_output = 0.0
        self._resized = False
        self._child = None
        self.interrupted = False
        self.bar = None
        self.trouble = None         # the last mistake on our side, shown with THEREYET_DEBUG

    def run(self):
        """Returns (exit code, seconds)."""
        in_tty, out_tty, err_tty = (system.is_terminal(fd) for fd in (0, 1, 2))
        screen = 2 if err_tty else 1 if out_tty else None
        self._terminal = None
        if screen is not None and system.Terminal.usable(screen):
            self._terminal = system.Terminal(in_tty, screen)
        elif screen is not None:
            out_tty = err_tty = False
        self._handle_signals()
        if self._terminal:
            self._terminal.enter()
            self.bar = self._make_bar(self._terminal)
        self.started = time.monotonic()
        try:
            child = self._child = system.Child(
                self._resolved, self._terminal, out_tty, err_tty, system.same_target())
            readers = [threading.Thread(target=self._copy, args=source, daemon=True)
                       for source in child.sources]
            if self._terminal and self._terminal.has_input:
                threading.Thread(target=self._forward_input, daemon=True).start()
            for reader in readers:
                reader.start()
            code = self._wait(child)
            took = time.monotonic() - self.started
            child.finish_output()
            self._drain(readers)
        finally:
            with self._lock:
                if self.bar:
                    self.bar.remove()
                if self._terminal:
                    self._terminal.leave()
        if system.was_cancelled(code):
            self.interrupted = True
        return code, took

    def _handle_signals(self):
        def interrupt(number, frame):
            self.interrupted = True
            if self._child:
                self._child.interrupt()

        def pass_on(number, frame):
            self.interrupted = True
            if self._child:
                self._child.send_signal(number)

        signal.signal(signal.SIGINT, interrupt)
        signal.signal(signal.SIGTERM, pass_on)
        if hasattr(signal, "SIGHUP"):
            signal.signal(signal.SIGHUP, pass_on)
        if hasattr(signal, "SIGWINCH"):
            signal.signal(signal.SIGWINCH, lambda number, frame: setattr(self, "_resized", True))

    def _wait(self, child):
        result = []
        done = threading.Event()

        def wait():
            result.append(child.wait())
            done.set()

        threading.Thread(target=wait, daemon=True).start()
        while not done.wait(TICK):
            if self.bar:
                with self._lock:
                    self._ours(self._follow_size, child)
                    self._ours(self.bar.tick, time.monotonic() - self.started)
        return result[0]

    def _ours(self, function, *args):
        """A mistake in the bar or in the learning must never cost the user the command."""
        try:
            return function(*args)
        except Exception as error:
            self.trouble = error

    def _follow_size(self, child):
        if self._resized or sys.platform == "win32":
            self._resized = False
            size = self._terminal.size()
            if size != (self._terminal.cols, self._terminal.rows):
                self.bar.resize(*size)
                child.resize(*self._terminal.child_size())

    def _drain(self, readers):
        """Waits for the end of the output. A program left behind in the background may keep
        the channel open for ever, so silence counts as the end."""
        patience = 0.1 if self._terminal else 1.0
        self._last_output = max(self._last_output, time.monotonic())
        for reader in readers:
            while reader.is_alive() and time.monotonic() - self._last_output < patience:
                reader.join(0.005)

    def _copy(self, source, target):
        stream = Stream(self._terminal.child_size()[1] if target is None else 24)
        while True:
            data = self._child.read(source)
            if not data:
                break
            self._last_output = now = time.monotonic()
            try:
                if target is None:
                    self._to_screen(data, stream, now - self.started)
                else:
                    system.write_output(target, data)
                    self._ours(self._learn, now - self.started, stream, data)
            except OSError:             # whoever read our output has gone, so tell the command
                self._child.close_source(source)
                break
        self._ours(self._on_lines, time.monotonic() - self.started, stream.finish())

    def _to_screen(self, data, stream, seconds):
        with self._lock:
            data, answer = self._terminal.answer(data)
            if answer:
                self._child.write_input(answer)
            self._terminal.write(data)
            self._ours(self._learn, seconds, stream, data)
            if self.bar:
                self._ours(self.bar.after_output, stream)

    def _learn(self, seconds, stream, data):
        lines = stream.feed(data)
        if lines:
            self._on_lines(seconds, lines)

    def _forward_input(self):
        while True:
            data = self._terminal.read_input()
            if not data:
                break
            if CTRL_C.search(data):
                self.interrupted = True
            try:
                self._child.write_input(data)
            except OSError:
                break

