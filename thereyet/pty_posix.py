"""Child process and terminal on macOS and Linux."""
import fcntl
import os
import pty
import signal
import stat
import struct
import subprocess
import termios
import tty


class Child:
    """Starts the command. Channels that are a terminal for us become a pseudo terminal for
    the child, all others become a pipe (or stay what they are, in the case of the input)."""

    def __init__(self, argv, terminal, out_is_tty, err_is_tty, same_target):
        self._master = None
        self.sources = []           # (file descriptor to read, file descriptor to copy it to)
        slave = None
        options = {}
        if terminal:
            self._master, slave = pty.openpty()
            if terminal.saved_modes:
                termios.tcsetattr(slave, termios.TCSANOW, terminal.saved_modes)
            self.resize(*terminal.child_size())
            options["start_new_session"] = True
            options["preexec_fn"] = lambda: fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
            if terminal.has_input:
                options["stdin"] = slave
            self.sources.append((self._master, None))
        close_later = []

        def pipe_to(target):
            read_end, write_end = os.pipe()
            close_later.append(write_end)
            self.sources.append((read_end, target))
            return write_end

        options["stdout"] = slave if out_is_tty else pipe_to(1)
        if err_is_tty:
            options["stderr"] = slave
        else:
            options["stderr"] = options["stdout"] if same_target else pipe_to(2)
        try:
            self._process = subprocess.Popen(argv, **options)
        finally:
            for fd in close_later + ([slave] if slave is not None else []):
                os.close(fd)

    @staticmethod
    def read(source):
        try:
            return os.read(source, 65536)
        except OSError:             # Linux says EIO when the last program has let go
            return b""

    @staticmethod
    def close_source(source):
        os.close(source)

    def write_input(self, data):
        while data:
            data = data[os.write(self._master, data):]

    def interrupt(self, number):
        """Ctrl+C was pressed while our own input is not a terminal."""
        if self._master is not None:
            self.write_input(b"\x03")

    def resize(self, cols, rows):
        fcntl.ioctl(self._master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def send_signal(self, number):
        self._process.send_signal(number)

    def wait(self):
        return self._process.wait()

    def finish_output(self):
        """Nothing to do: reading ends by itself when the child is gone."""


class Terminal:
    """The real terminal, on the outside."""

    def __init__(self, has_input, fd):
        self.has_input = has_input
        self._fd = fd
        self.saved_modes = termios.tcgetattr(0) if has_input else None
        self.reserved = 0
        self.cols, self.rows = self.size()

    @staticmethod
    def usable(fd):
        """Not when we run in the background: touching the terminal would stop us."""
        try:
            return os.tcgetpgrp(fd) == os.getpgrp()
        except OSError:
            return False

    def size(self):
        try:
            size = os.get_terminal_size(self._fd)
            return size.columns or 80, size.lines or 24
        except OSError:
            return 80, 24

    def child_size(self):
        return self.cols, self.rows - self.reserved

    def enter(self):
        if self.saved_modes:
            tty.setraw(0, termios.TCSANOW)

    def leave(self):
        if self.saved_modes:
            termios.tcsetattr(0, termios.TCSADRAIN, self.saved_modes)

    def write(self, data):
        while data:
            data = data[os.write(self._fd, data):]

    def read_input(self):
        try:
            return os.read(0, 4096)
        except OSError:
            return b""

    def answer(self, data):
        return data, b""


def is_terminal(fd):
    try:
        return os.isatty(fd)
    except OSError:
        return False


def is_pipe(fd):
    try:
        mode = os.fstat(fd).st_mode
    except OSError:
        return False
    return stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode)


def same_target():
    """True for `command > log 2>&1`: then both channels must share one pipe to keep their order."""
    try:
        return os.path.samestat(os.fstat(1), os.fstat(2))
    except OSError:
        return False


def write_output(target, data):
    while data:
        data = data[os.write(target, data):]


def exit_like(code):
    """Ends this process the way the child ended, also when it was killed by a signal."""
    if code < 0:
        try:
            import resource
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            signal.signal(-code, signal.SIG_DFL)
            os.kill(os.getpid(), -code)
        except (OSError, ValueError):
            pass
        code = 128 - code
    os._exit(code)


def was_cancelled(code):
    return code in (-signal.SIGINT, -signal.SIGTERM, -signal.SIGHUP, -signal.SIGKILL,
                    -signal.SIGPIPE, 130, 143)
