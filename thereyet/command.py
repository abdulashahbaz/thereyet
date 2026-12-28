"""From the words after `yet` to something the system can start.

On Windows only cmd.exe can run batch files and commands such as del. It reads & | < > ^ % in the
words again, so every word is made harmless, or the command is not started at all.
"""
import os
import re
import subprocess
import sys

BUILT_IN = frozenset("assoc copy del dir echo erase md mkdir mklink move rd ren "
                     "rename rmdir set type ver vol".split())
TWICE = frozenset("call for if start".split())       # these read their words a second time


class NotFound(Exception):
    pass


def resolve(argv):
    """A list for Popen on macOS and Linux, a command line for CreateProcess on Windows."""
    if len(argv) == 1 and len(argv[0].split()) > 1 and not os.path.exists(argv[0]):
        return _shell(argv[0])
    if sys.platform != "win32":
        import shutil                   # slow to load, and Windows does not need it
        if not shutil.which(argv[0]):
            raise NotFound(_not_found(argv[0]))
        return list(argv)
    path = _find_on_windows(argv[0])
    if path is None:
        if argv[0].lower() in BUILT_IN | TWICE:
            return _built_in(argv)
        raise NotFound(_not_found(argv[0]))
    if path.lower().endswith((".cmd", ".bat")):
        return batch_line(path, argv[1:])
    if path.lower().endswith((".exe", ".com")):
        return subprocess.list2cmdline([path] + list(argv[1:]))
    return _script(path, argv[1:])


def _built_in(argv):
    line = argv[0]
    for arg in argv[1:]:
        plain = arg and all(c.isalnum() or c in "#$*+-./:?@\\_~" for c in arg)
        # Inside quotes only % and the quote itself mean something, and a quote cannot be hidden.
        if not plain and (argv[0].lower() in TWICE or re.search('["\\r\\n]', arg)):
            raise NotFound("yet: cannot pass %r safely to %r, which is a part of cmd.exe\n"
                           "     Write the whole line in quotes, as you would type it in cmd.exe: "
                           "yet \"%s ...\"" % (arg, argv[0], argv[0]))
        line += " " + (arg if plain else '"%s"' % arg.replace("%", LITERAL_PERCENT))
    return '%s /e:ON /v:OFF /d /s /c "%s"' % (_cmd(), line)


def _script(path, args):
    """Starts the program that Windows would take for this kind of file, without cmd.exe."""
    extension = os.path.splitext(path)[1]
    opens = re.match(r'\s*(?:"([^"]+\.exe)"|(\S+\.exe))(?=\s|$)(.*)', _opens_with(extension) or "", re.I)
    if not opens or not re.search("%[1lL]", opens.group(3)) or args and "%*" not in opens.group(3):
        raise NotFound("yet: Windows does not say how to start %s files with arguments\n"
                       "     Name the program as well, for example: yet python script.py" % extension)
    words = {"%*": subprocess.list2cmdline(args)}
    rest = re.sub(r'"%[1lL]"|%[1lL]|%\*', lambda m: words.get(m.group(), '"%s"' % path), opens.group(3))
    return '"%s"%s' % (opens.group(1) or opens.group(2), rest)


def _opens_with(extension):
    """For .py this is something like: "C:\\Windows\\py.exe" "%L" %*"""
    import ctypes
    from ctypes import wintypes
    ask, no_dialog, open_command = ctypes.WinDLL("shlwapi").AssocQueryStringW, 0x400, 1
    text, size = ctypes.create_unicode_buffer(2048), wintypes.DWORD(2048)
    failed = ask(no_dialog, open_command, ctypes.c_wchar_p(extension), None, text, ctypes.byref(size))
    return None if failed else os.path.expandvars(text.value)


def _cmd():
    return '"%s"' % os.environ.get("COMSPEC", "cmd.exe")


def _shell(line):
    if sys.platform == "win32":
        return '%s /d /s /c "%s"' % (_cmd(), line)
    return [os.environ.get("SHELL") or "/bin/sh", "-c", line]


def _not_found(name):
    return ("yet: cannot find the program '%s'\n"
            "     Is it an alias or a function of your shell? Those exist only inside the shell.\n"
            "     Is it a line with && or a pipe? Put it in quotes: yet \"make && make test\""
            % name)


def _find_on_windows(name):
    extensions = [e for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if e]
    if name.lower().endswith(tuple(e.lower() for e in extensions)):
        extensions = [""] + extensions
    if os.path.dirname(name):
        folders = [""]
    else:
        # This folder comes last: a git.exe that somebody put into a project must not win.
        folders = [f for f in os.environ.get("PATH", "").split(os.pathsep) if f] + [os.curdir]
    for folder in folders:
        for extension in extensions:
            path = os.path.join(folder, name + extension)
            if os.path.isfile(path):
                return os.path.abspath(path)
    return None


LITERAL_PERCENT = "%%cd:~,%"      # a percent sign and then nothing: no variable can start here


def batch_line(path, args):
    """Batch files are read by cmd.exe, which has its own rules for quotes and %."""
    line = '%s /e:ON /v:OFF /d /c ""%s"' % (_cmd(), path.replace("%", LITERAL_PERCENT))
    for arg in args:
        if "\n" in arg or "\r" in arg:
            raise NotFound("yet: a batch file cannot take an argument with a line break")
        plain = arg and all(c.isalnum() or c in "#$*+-./:?@\\_=" for c in arg)
        if not plain:
            # A program reads \\" as a backslash and a quote, but \" as a quote alone.
            quoted = re.sub(r'(\\*)"', r'\1\1""', arg).replace("%", LITERAL_PERCENT)
            tail = len(quoted) - len(quoted.rstrip("\\"))
            arg = '"%s%s"' % (quoted, "\\" * tail)
        line += " " + arg
    return line + '"'
