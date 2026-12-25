"""From the words after `yet` to something the system can start."""
import os
import subprocess
import sys

BUILT_IN = frozenset("assoc call copy del dir echo erase for if md mkdir mklink move rd ren "
                     "rename rmdir set start type ver vol".split())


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
        if argv[0].lower() in BUILT_IN:
            return _shell(subprocess.list2cmdline(argv))
        raise NotFound(_not_found(argv[0]))
    if path.lower().endswith((".cmd", ".bat")):
        return batch_line(path, argv[1:])
    if path.lower().endswith((".exe", ".com")):
        return subprocess.list2cmdline([path] + list(argv[1:]))
    return _shell(subprocess.list2cmdline([path] + list(argv[1:])))


def _shell(line):
    if sys.platform == "win32":
        return '"%s" /d /s /c "%s"' % (os.environ.get("COMSPEC", "cmd.exe"), line)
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


def batch_line(path, args):
    """Batch files are read by cmd.exe, which has its own rules for quotes and %."""
    line = '"%s" /e:ON /v:OFF /d /c ""%s"' % (os.environ.get("COMSPEC", "cmd.exe"), path)
    for arg in args:
        if "\n" in arg or "\r" in arg:
            raise NotFound("yet: a batch file cannot take an argument with a line break")
        plain = arg and all(c.isalnum() or c in "#$*+-./:?@\\_=" for c in arg)
        if not plain:
            quoted = arg.replace("%", "%%cd:~,%").replace('"', '""')
            tail = len(quoted) - len(quoted.rstrip("\\"))
            arg = '"%s%s"' % (quoted, "\\" * tail)
        line += " " + arg
    return line + '"'
