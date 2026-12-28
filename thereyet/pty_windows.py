"""A Windows pseudo console (ConPTY) through ctypes, so that nothing has to be installed.

The child believes it talks to a console window: colours, prompts and Ctrl+C work as usual.
"""
import codecs
import ctypes
import os
import re
import signal
from ctypes import wintypes as w

k32 = ctypes.WinDLL("kernel32", use_last_error=True)

HPCON = w.HANDLE
INHERIT_CURSOR = 1
EXTENDED_STARTUPINFO_PRESENT = 0x00080000
ATTRIBUTE_PSEUDOCONSOLE = 0x00020016
STARTF_USESTDHANDLES = 0x00000100
STD_INPUT, STD_OUTPUT, STD_ERROR = -10, -11, -12
INFINITE = 0xFFFFFFFF
FILE_TYPE_PIPE = 3
RESIZE = re.compile(rb"\x1b\[8;\d+;\d+t")


class COORD(ctypes.Structure):
    _fields_ = [("X", ctypes.c_short), ("Y", ctypes.c_short)]


class SMALL_RECT(ctypes.Structure):
    _fields_ = [("Left", ctypes.c_short), ("Top", ctypes.c_short),
                ("Right", ctypes.c_short), ("Bottom", ctypes.c_short)]


class SCREEN_INFO(ctypes.Structure):
    _fields_ = [("Size", COORD), ("Cursor", COORD), ("Attributes", w.WORD),
                ("Window", SMALL_RECT), ("MaxSize", COORD)]


class STARTUPINFO(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("lpReserved", w.LPWSTR), ("lpDesktop", w.LPWSTR),
                ("lpTitle", w.LPWSTR), ("dwX", w.DWORD), ("dwY", w.DWORD),
                ("dwXSize", w.DWORD), ("dwYSize", w.DWORD), ("dwXCountChars", w.DWORD),
                ("dwYCountChars", w.DWORD), ("dwFillAttribute", w.DWORD),
                ("dwFlags", w.DWORD), ("wShowWindow", w.WORD), ("cbReserved2", w.WORD),
                ("lpReserved2", ctypes.c_void_p), ("hStdInput", w.HANDLE),
                ("hStdOutput", w.HANDLE), ("hStdError", w.HANDLE)]


class STARTUPINFOEX(ctypes.Structure):
    _fields_ = [("StartupInfo", STARTUPINFO), ("lpAttributeList", ctypes.c_void_p)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", w.HANDLE), ("hThread", w.HANDLE),
                ("dwProcessId", w.DWORD), ("dwThreadId", w.DWORD)]


k32.CreatePseudoConsole.argtypes = [COORD, w.HANDLE, w.HANDLE, w.DWORD, ctypes.POINTER(HPCON)]
k32.CreatePseudoConsole.restype = ctypes.c_long
k32.ResizePseudoConsole.argtypes = [HPCON, COORD]
k32.ResizePseudoConsole.restype = ctypes.c_long
k32.ClosePseudoConsole.argtypes = [HPCON]
k32.ClosePseudoConsole.restype = None
k32.InitializeProcThreadAttributeList.argtypes = [
    ctypes.c_void_p, w.DWORD, w.DWORD, ctypes.POINTER(ctypes.c_size_t)]
k32.UpdateProcThreadAttribute.argtypes = [
    ctypes.c_void_p, w.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t,
    ctypes.c_void_p, ctypes.c_void_p]
k32.CreateProcessW.argtypes = [
    w.LPCWSTR, w.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, w.BOOL, w.DWORD,
    ctypes.c_void_p, w.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(PROCESS_INFORMATION)]
k32.GetStdHandle.argtypes = [w.DWORD]
k32.GetStdHandle.restype = w.HANDLE
k32.GetConsoleMode.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]
k32.SetConsoleMode.argtypes = [w.HANDLE, w.DWORD]
k32.GetConsoleScreenBufferInfo.argtypes = [w.HANDLE, ctypes.POINTER(SCREEN_INFO)]
k32.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
k32.GetExitCodeProcess.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]
k32.CreatePipe.argtypes = [ctypes.POINTER(w.HANDLE), ctypes.POINTER(w.HANDLE),
                           ctypes.c_void_p, w.DWORD]
k32.ReadFile.argtypes = [w.HANDLE, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD),
                         ctypes.c_void_p]
k32.WriteFile.argtypes = [w.HANDLE, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD),
                          ctypes.c_void_p]
k32.CloseHandle.argtypes = [w.HANDLE]
k32.GetFileType.argtypes = [w.HANDLE]
k32.FlushConsoleInputBuffer.argtypes = [w.HANDLE]
k32.TerminateProcess.argtypes = [w.HANDLE, w.UINT]
k32.WriteConsoleW.argtypes = [w.HANDLE, w.LPCWSTR, w.DWORD, ctypes.POINTER(w.DWORD),
                              ctypes.c_void_p]
k32.GetConsoleTitleW.argtypes = [w.LPWSTR, w.DWORD]
k32.SetConsoleTitleW.argtypes = [w.LPCWSTR]


def _check(ok):
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())


def make_pipe():
    read_end, write_end = w.HANDLE(), w.HANDLE()
    _check(k32.CreatePipe(ctypes.byref(read_end), ctypes.byref(write_end), None, 0))
    return read_end.value, write_end.value


def read_handle(handle):
    buffer = ctypes.create_string_buffer(65536)
    n = w.DWORD()
    if not k32.ReadFile(handle, buffer, 65536, ctypes.byref(n), None):
        return b""
    return buffer.raw[:n.value]


def write_handle(handle, data):
    while data:
        n = w.DWORD()
        if not k32.WriteFile(handle, data, len(data), ctypes.byref(n), None):
            raise BrokenPipeError("the reader of our output has gone")
        data = data[n.value:]


class Process:
    """Runs one command line, inside a new pseudo console when a size is given.

    A standard handle that is None becomes the console of the child.
    """

    def __init__(self, cmdline, size=None, handles=(None, None, None), inherit_cursor=False,
                 cwd=None):
        self._console = None
        self.output = self._input = None
        attributes = None
        if size:
            in_read, self._input = make_pipe()
            self.output, out_write = make_pipe()
            self._console = HPCON()
            hr = k32.CreatePseudoConsole(COORD(*size), in_read, out_write,
                                         INHERIT_CURSOR if inherit_cursor else 0,
                                         ctypes.byref(self._console))
            k32.CloseHandle(in_read)
            k32.CloseHandle(out_write)
            if hr != 0:
                raise OSError("CreatePseudoConsole failed: 0x%08x" % (hr & 0xFFFFFFFF))
            length = ctypes.c_size_t()
            k32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(length))
            attributes = ctypes.create_string_buffer(length.value)
            _check(k32.InitializeProcThreadAttributeList(attributes, 1, 0, ctypes.byref(length)))
            _check(k32.UpdateProcThreadAttribute(
                attributes, 0, ATTRIBUTE_PSEUDOCONSOLE, self._console, ctypes.sizeof(HPCON),
                None, None))
        si = STARTUPINFOEX()
        si.StartupInfo.cb = ctypes.sizeof(si if size else STARTUPINFO)
        si.lpAttributeList = ctypes.cast(attributes, ctypes.c_void_p)
        # Always set: otherwise a child in the pseudo console would get our redirected handles.
        si.StartupInfo.dwFlags = STARTF_USESTDHANDLES
        for name, handle in zip(("hStdInput", "hStdOutput", "hStdError"), handles):
            if handle is not None:
                os.set_handle_inheritable(handle, True)
                setattr(si.StartupInfo, name, handle)
        pi = PROCESS_INFORMATION()
        ok = k32.CreateProcessW(None, ctypes.create_unicode_buffer(cmdline), None, None,
                                any(h is not None for h in handles),
                                EXTENDED_STARTUPINFO_PRESENT if size else 0,
                                None, cwd, ctypes.byref(si), ctypes.byref(pi))
        if not ok:
            error = ctypes.WinError(ctypes.get_last_error())
            if size:
                k32.ClosePseudoConsole(self._console)
            raise error
        k32.CloseHandle(pi.hThread)
        self._process = pi.hProcess
        self.pid = pi.dwProcessId

    def write_input(self, data):
        write_handle(self._input, data)

    def resize(self, cols, rows):
        k32.ResizePseudoConsole(self._console, COORD(cols, rows))

    def wait(self):
        k32.WaitForSingleObject(self._process, INFINITE)
        code = w.DWORD()
        k32.GetExitCodeProcess(self._process, ctypes.byref(code))
        return code.value

    def terminate(self):
        k32.TerminateProcess(self._process, 1)

    def close_console(self):
        """Flushes the rest of the output. Reading ends after it."""
        if self._console:
            k32.ClosePseudoConsole(self._console)
            self._console = None


CTRL_BREAK = b"\x1b[3;70;3;1;8;1_\x1b[3;70;3;0;8;1_"      # key records: pressed, let go


class Child:
    """Starts the command. Channels that are a terminal for us become a pseudo console for
    the child, all others become a pipe (or stay what they are, in the case of the input)."""

    def __init__(self, cmdline, terminal, out_is_tty, err_is_tty, same_target):
        self.sources = []           # (handle to read, handle to copy it to)
        write_ends = []

        def pipe_to(target):
            read_end, write_end = make_pipe()
            write_ends.append(write_end)
            self.sources.append((read_end, k32.GetStdHandle(target)))
            return write_end

        given = None if terminal and terminal.has_input else k32.GetStdHandle(STD_INPUT)
        out = None if out_is_tty else pipe_to(STD_OUTPUT)
        if err_is_tty and not terminal:
            err = k32.GetStdHandle(STD_ERROR)
        else:
            err = None if err_is_tty else (out if same_target else pipe_to(STD_ERROR))
        try:
            self._process = Process(cmdline, terminal and terminal.child_size(), (given, out, err),
                                    inherit_cursor=bool(terminal))
        finally:
            for handle in write_ends:
                k32.CloseHandle(handle)
        self._terminal = terminal
        if terminal:
            self.sources.append((self._process.output, None))
        self.resize = self._process.resize
        self.write_input = self._process.write_input
        self.wait = self._process.wait
        self.finish_output = self._process.close_console
        self.read = read_handle
        self.close_source = k32.CloseHandle

    def interrupt(self, number):
        """Ctrl+Break, or Ctrl+C while our own input is not a console. A command in our own
        console has already got it from Windows."""
        if self._terminal:
            self.write_input(CTRL_BREAK if number == signal.SIGBREAK else b"\x03")

    def send_signal(self, number):
        self._process.terminate()


ENABLE_VT_INPUT = 0x0200
ENABLE_EXTENDED_FLAGS = 0x0080
ENABLE_PROCESSED_OUTPUT, ENABLE_WRAP, ENABLE_VT_OUTPUT, NO_AUTO_RETURN = 1, 2, 4, 8


class Terminal:
    """The real console, on the outside."""

    def __init__(self, has_input, fd):
        self.has_input = has_input
        self._out = k32.GetStdHandle(STD_OUTPUT if fd == 1 else STD_ERROR)
        self._in = k32.GetStdHandle(STD_INPUT)
        self._decode = codecs.getincrementaldecoder("utf-8")("replace").decode
        self._saved = []
        self._title = ctypes.create_unicode_buffer(1024)
        k32.GetConsoleTitleW(self._title, 1024)
        self._answered = False
        self.reserved = 0
        self.cols, self.rows = self.size()

    @staticmethod
    def usable(fd):
        return True

    def _info(self):
        info = SCREEN_INFO()
        k32.GetConsoleScreenBufferInfo(self._out, ctypes.byref(info))
        return info

    def size(self):
        window = self._info().Window
        return window.Right - window.Left + 1, window.Bottom - window.Top + 1

    def child_size(self):
        return self.cols, self.rows - self.reserved

    def enter(self):
        self._set_mode(self._out, ENABLE_PROCESSED_OUTPUT | ENABLE_WRAP | ENABLE_VT_OUTPUT
                       | NO_AUTO_RETURN)
        if self.has_input:
            self._set_mode(self._in, ENABLE_VT_INPUT | ENABLE_EXTENDED_FLAGS)

    def _set_mode(self, handle, mode):
        old = w.DWORD()
        if k32.GetConsoleMode(handle, ctypes.byref(old)):
            self._saved.append((handle, old.value))
            k32.SetConsoleMode(handle, mode)

    def leave(self):
        if self.has_input:
            # The pseudo console switches these on in the outer console: key records, focus events.
            self.write(b"\x1b[?9001l\x1b[?1004l")
            # A key let go after Ctrl+C is still waiting as a record, and the shell would show it.
            k32.FlushConsoleInputBuffer(self._in)
        for handle, mode in reversed(self._saved):
            k32.SetConsoleMode(handle, mode)
        if self._title.value:
            k32.SetConsoleTitleW(self._title.value)

    def write(self, data):
        text = self._decode(data)
        while text:
            part, text = text[:8000], text[8000:]
            n = w.DWORD()
            k32.WriteConsoleW(self._out, part, len(part.encode("utf-16-le")) // 2,
                              ctypes.byref(n), None)

    def read_input(self):
        return read_handle(self._in)

    def answer(self, data):
        """The pseudo console asks once where the cursor is. We know it, the console need not
        be asked. And after every change of its size it wants to give the real window the same
        size. That is one row less, because of the bar, so the window would shrink each time."""
        data = RESIZE.sub(b"", data)
        if self._answered or b"\x1b[6n" not in data:
            return data, b""
        self._answered = True
        info = self._info()
        row = min(info.Cursor.Y - info.Window.Top + 1, self.rows - self.reserved)
        return data.replace(b"\x1b[6n", b"", 1), b"\x1b[%d;%dR" % (row, info.Cursor.X + 1)


def is_terminal(fd):
    """os.isatty() is also true for NUL, so ask for the console mode instead."""
    handle = k32.GetStdHandle((STD_INPUT, STD_OUTPUT, STD_ERROR)[fd])
    return bool(k32.GetConsoleMode(handle, ctypes.byref(w.DWORD())))


def is_pipe(fd):
    return k32.GetFileType(k32.GetStdHandle((STD_INPUT, STD_OUTPUT, STD_ERROR)[fd])) == FILE_TYPE_PIPE


def same_target():
    """True for `command > log 2>&1`: then both channels must share one pipe to keep their order."""
    out, err = k32.GetStdHandle(STD_OUTPUT), k32.GetStdHandle(STD_ERROR)
    if out == err:
        return True
    try:
        return bool(ctypes.WinDLL("kernelbase").CompareObjectHandles(w.HANDLE(out), w.HANDLE(err)))
    except (AttributeError, OSError):
        return False


write_output = write_handle


def exit_like(code):
    os._exit(code - (1 << 32) if code >= 1 << 31 else code)


def was_cancelled(code):
    return code == 0xC000013A       # STATUS_CONTROL_C_EXIT
