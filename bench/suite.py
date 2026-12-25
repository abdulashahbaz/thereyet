"""The commands of the benchmark and what is different from run to run.

FINAL is the third of the commands that nobody looked at while the method was being tuned.
"""
import hashlib
import os
import shutil
import stat
import subprocess
import sys
from collections import namedtuple
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = Path(os.environ.get("THEREYET_BENCH") or HERE / "work")
WINDOWS = sys.platform == "win32"
PY = str(WORK / ("pv/Scripts/python.exe" if WINDOWS else "pv/bin/python"))
BIN = str(Path(PY).parent)
ENV = {
    "npm_config_cache": str(WORK / "npm-cache"), "npm_config_audit": "false",
    "npm_config_fund": "false", "npm_config_update_notifier": "false", "npm_config_package_lock": "true",
    "PIP_CACHE_DIR": str(WORK / "pip-cache"), "PIP_DISABLE_PIP_VERSION_CHECK": "1",
    "DENO_DIR": str(WORK / "deno-cache"), "ZIG_GLOBAL_CACHE_DIR": str(WORK / "zig-cache"),
    "NINJA_STATUS": "[%f/%t %P eta %W] ", "PATH": BIN + os.pathsep + os.environ["PATH"],
    "GIT_TERMINAL_PROMPT": "0", "OPENBLAS_NUM_THREADS": "1",
}
REPOS = ["expressjs/express", "pallets/click", "pallets/flask", "iamkun/dayjs", "facebook/zstd",
         "validatorjs/validator.js"]

Command = namedtuple("Command", "folder argv runs before_all before_each after_all",
                     defaults=(None, None, None))


def remove(*names):
    def act():
        for name in names:
            path = WORK / name
            assert WORK in path.parents
            if path.is_dir():
                shutil.rmtree(path, onerror=_writable)
            elif path.exists():
                path.unlink()
    return act


def _writable(function, path, error):
    os.chmod(path, stat.S_IWRITE)
    function(path)


def hide(folder, pattern, every):
    """Fewer tests: puts every n-th file aside."""
    def act():
        aside = WORK / "aside"
        aside.mkdir(exist_ok=True)
        for path in sorted((WORK / folder).glob(pattern))[::every]:
            path.rename(aside / path.name)
    return act


def show(folder):
    """The files put aside come back."""
    def act():
        aside = WORK / "aside"
        for path in aside.glob("*") if aside.exists() else []:
            path.rename(WORK / folder / path.name)
    return act


def write(name, text):
    return lambda: (WORK / name).write_text(text, "utf-8")


def both(*actions):
    def act():
        for action in actions:
            if action:
                action()
    return act


def environment(**values):
    return lambda: os.environ.update(values)


def touch(folder, pattern, every):
    """Edits every n-th source file, so that only those are built again."""
    def act():
        for path in sorted((WORK / folder).glob(pattern))[::every]:
            os.utime(path)
    return act


def make_clip(name, seconds):
    def act():
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=1280x720:rate=30:duration=%d" % seconds, "-vf",
                        "noise=alls=12:allf=t", "-c:v", "libx264", "-preset", "ultrafast",
                        "-crf", "20", str(WORK / name)], check=True)
    return act


def plan(*steps):
    """Each step is a label, or (label, preparation, number of cores)."""
    return [(s, None, 0) if isinstance(s, str) else (tuple(s) + (None, 0))[:3] for s in steps]


SLOW = ("slow machine", None, 2)
CRAWL = ("very slow machine", None, 1)


def cached(*folders):
    cold = ("cold cache", remove(*folders))
    return plan(cold, "usual", "usual", SLOW, "usual", cold, "usual", SLOW, "usual")


def edited(change, undo):
    return plan("usual", "usual", SLOW, ("changed", change), ("usual", undo), CRAWL,
                ("changed", change), ("usual", undo), "usual")


STEADY = plan("usual", "usual", SLOW, "usual", "usual", CRAWL, "usual", SLOW, "usual")
npx = lambda *words: ["npx", "--no-install"] + list(words)          # noqa: E731

COMMANDS = {
    "npm-ci": Command(WORK / "express", ["npm", "ci"], cached("npm-cache")),
    "npm-test": Command(WORK / "express", ["npm", "test"],
                        edited(hide("express/test", "[a-r]*.js", 3), show("express/test"))),
    "eslint": Command(WORK / "dayjs", npx("eslint", "--rule=linebreak-style:0", "src", "test",
                                          "build"), STEADY),
    "pipeline": Command(WORK / "express", ["npm ci && npm run lint && npm test"],
                        cached("npm-cache")),
    # One test of the time zones depends on the zone of the computer, so that file is left out.
    "jest": Command(WORK / "dayjs", npx("jest", "--coverage=false", "--cacheDirectory",
                                        str(WORK / "jest-cache"), "--testPathIgnorePatterns",
                                        "plugin.timezone"), plan(
        ("cold cache", remove("jest-cache")), "usual",
        "usual", SLOW, ("changed", hide("dayjs/test/plugin", "*.test.js", 3)),
        ("usual", show("dayjs/test/plugin")), SLOW, "usual", "usual")),
    "rollup-build": Command(WORK / "dayjs", npx("cross-env", "BABEL_ENV=build", "node",
                                                "build"), plan(     # one core would take 10 minutes
        "usual", "usual", SLOW, "usual", "usual", "usual", SLOW, "usual")),
    "validator-test": Command(WORK / "validator.js", ["npm", "test"],
                              edited(hide("validator.js/test/validators", "*.test.js", 2),
                                     show("validator.js/test/validators"))),
    "babel-build": Command(WORK / "validator.js", ["npm", "run", "build"], STEADY),
    "pytest": Command(WORK / "click", [PY, "-m", "pytest"], plan(
        "usual", "usual", SLOW,
        ("broken, stops early", write("click/tests/test_aaa.py", "import nothing_like_this\n")),
        ("usual", remove("click/tests/test_aaa.py")), CRAWL,
        ("changed", hide("click/tests", "test_[c-n]*.py", 3)),
        ("usual", show("click/tests")), "usual")),
    "pytest-verbose": Command(WORK / "flask", [PY, "-m", "pytest", "-v"],
                              edited(hide("flask/tests", "test_[b-z]*.py", 4),
                                     show("flask/tests"))),
    "pytest-parallel": Command(WORK / "click", [PY, "-m", "pytest", "-n", "4", "-v"], STEADY),
    "pip-install": Command(WORK, [PY, "-m", "pip", "install", "--target", "piptarget", "django",
                                  "sqlalchemy", "rich", "httpx", "pandas", "pygments"],
                           cached("pip-cache"), before_each=remove("piptarget")),
    "mypy": Command(WORK / "flask", [PY, "-m", "mypy", "--platform", "linux", "--no-incremental",
                                     "--no-warn-unused-ignores", "src/flask"], STEADY),
    "pylint": Command(WORK / "click", [PY, "-m", "pylint", "--exit-zero", "src/click"], STEADY),
    "sphinx": Command(WORK / "click", [PY, "-m", "sphinx", "-b", "html", "docs", "../sphinx-out"],
                      plan("usual", "usual", SLOW, ("unchanged", lambda: None), "usual", CRAWL,
                           ("unchanged", lambda: None), "usual", "usual")),
    "ninja": Command(WORK, [str(Path(BIN) / "cmake"), "--build", "zstd-out"], plan(
        ("full build", both(remove("zig-cache"), touch("zstd", "lib/**/*.c", 1))),
        ("full build", both(remove("zig-cache"), touch("zstd", "lib/**/*.c", 1))),
        ("half of the files", both(remove("zig-cache"), touch("zstd", "lib/**/*.c", 2))),
        ("full build", both(remove("zig-cache"), touch("zstd", "lib/**/*.c", 1))),
        ("slow machine", both(remove("zig-cache"), touch("zstd", "lib/**/*.c", 1)), 2),
        ("full build", both(remove("zig-cache"), touch("zstd", "lib/**/*.c", 1))),
        ("half of the files", both(remove("zig-cache"), touch("zstd", "lib/**/*.c", 2))),
        ("full build", both(remove("zig-cache"), touch("zstd", "lib/**/*.c", 1)))),
        before_all=lambda: configure_zstd()),
    "ffmpeg": Command(WORK, ["ffmpeg", "-y", "-i", "clip.mp4", "-c:v", "libx264", "-preset",
                             "slow", "encoded.mp4"], plan(
        ("usual", make_clip("clip.mp4", 20)), "usual", ("slow machine", None, 6),
        ("longer clip", make_clip("clip.mp4", 28)), ("usual", make_clip("clip.mp4", 20)),
        ("very slow machine", None, 4), "usual", ("longer clip", make_clip("clip.mp4", 28)),
        ("usual", make_clip("clip.mp4", 20)))),
    "export-script": Command(WORK, [PY, str(HERE / "clips.py"), "clip2.mp4", "clips"], plan(
        "usual", "usual", ("slow machine", None, 6), "usual", ("longer clip", make_clip("clip2.mp4", 9)),
        ("usual", make_clip("clip2.mp4", 6)), ("very slow machine", None, 4), "usual", "usual"),
        before_all=lambda: ((WORK / "clips").mkdir(exist_ok=True), make_clip("clip2.mp4", 6)())),
    "tar": Command(WORK, ["tar", "-cJvf", "backup.tar.xz", "zstd", "flask", "click"], edited(
        lambda: (WORK / "zstd/tests").rename(WORK / "tests-aside"),
        lambda: (WORK / "tests-aside").rename(WORK / "zstd/tests"))),
    "git-clone": Command(WORK, ["git", "clone", "--progress", "https://github.com/pallets/flask",
                                "cloned"], STEADY, before_each=remove("cloned")),
    "git-repack": Command(WORK / "zstd", ["git", "repack", "-a", "-d", "-f", "--window=500",
                                             "--depth=100", "--threads=2"], STEADY),
    "training": Command(WORK, [PY, str(HERE / "train.py")], plan(
        ("usual", environment(ROWS="150000")), "usual", SLOW, "usual",
        ("more data", environment(ROWS="210000")),
        ("usual", environment(ROWS="150000")), CRAWL, "usual", "usual")),
    "compileall": Command(WORK, [PY, "-m", "compileall", "-f", "pv/Lib/site-packages"
                                 if WINDOWS else "pv/lib"], STEADY),
    "deno-cache": Command(WORK, ["deno", "cache", "--node-modules-dir=none", "npm:express@5",
                                 "npm:webpack@5", "npm:vite@6", "npm:typescript@5", "npm:eslint@9"],
                          STEADY, before_each=remove("deno-cache")),
    "copy": Command(WORK, ["xcopy", "express", "copied", "/E", "/I", "/Y", "/D"] if WINDOWS else
                    ["cp", "-rv", "express", "copied"], plan(
        "usual", "usual", SLOW, "usual", ("mostly there already", lambda: shutil.copytree(
            WORK / "express/node_modules", WORK / "copied/node_modules")),
        "usual", CRAWL, "usual", "usual"), before_each=None),
    "silent": Command(WORK, [PY, "-c", "print(sum(i * i % 7 for i in range(60_000_000)))"], STEADY),
}


def _final():
    """Chosen by the hash of the name before any result was seen."""
    names = sorted(COMMANDS, key=lambda n: hashlib.sha256(n.encode()).hexdigest())
    return sorted(names[:-(-len(names) // 3)])


FINAL = _final()


def _full_sphinx_and_copy():
    """These two start from an empty target, except in the runs that say otherwise."""
    for name, target, keep in (("sphinx", "sphinx-out", "unchanged"), ("copy", "copied", "mostly")):
        command = COMMANDS[name]
        runs = []
        for label, prepare, count in command.runs:
            if label.startswith(keep):
                before = prepare if name == "sphinx" else both(remove(target), prepare)
            else:
                before = remove(target)
            runs.append((label, before, count))
        COMMANDS[name] = command._replace(runs=runs)


_full_sphinx_and_copy()


def configure_zstd():
    if (WORK / "zstd-out/build.ninja").exists():
        return
    for tool in ("cc", "ar", "ranlib"):
        script = WORK / ("zig-%s.cmd" % tool if WINDOWS else "zig-" + tool)
        script.write_text(('@"%s" -m ziglang %s %%*\n' if WINDOWS else
                           '#!/bin/sh\nexec "%s" -m ziglang %s "$@"\n') % (PY, tool), "utf-8")
        script.chmod(0o755)
    suffix = ".cmd" if WINDOWS else ""
    subprocess.run([str(Path(BIN) / "cmake"), "-G", "Ninja", "-S", "zstd/build/cmake", "-B", "zstd-out",
                    "-DCMAKE_C_COMPILER=" + (WORK / ("zig-cc" + suffix)).as_posix(),
                    "-DCMAKE_AR=" + (WORK / ("zig-ar" + suffix)).as_posix(),
                    "-DCMAKE_RANLIB=" + (WORK / ("zig-ranlib" + suffix)).as_posix(),
                    "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_C_FLAGS=-g0", "-DZSTD_BUILD_SHARED=OFF",
                    "-DZSTD_BUILD_PROGRAMS=OFF", "-DZSTD_LEGACY_SUPPORT=1", "-DZSTD_BUILD_TESTS=OFF"],
                   check=True, cwd=WORK)


def setup():
    WORK.mkdir(parents=True, exist_ok=True)

    def do(*words, folder=WORK):
        print("$", *words)
        subprocess.run(words, check=True, cwd=folder, shell=WINDOWS)

    for repo in REPOS:
        if not (WORK / repo.split("/")[1]).exists():
            do("git", "clone", "-q", "--depth", "300", "https://github.com/" + repo)
    if not Path(PY).exists():
        do(sys.executable, "-m", "venv", "pv")
    do(PY, "-m", "pip", "install", "-q", "pytest", "pytest-xdist", "mypy", "sphinx", "ninja",
       "cmake", "ziglang", "numpy", "pylint", "-e", "./click", "-e", "./flask",
       "asgiref", "pallets-sphinx-themes", "sphinxcontrib-log-cabinet", "sphinx-tabs", "myst-parser")
    for folder in ("express", "dayjs", "validator.js"):
        do("npm", "install", "--no-audit", "--no-fund", "--ignore-scripts", folder=WORK / folder)
    do("npm", "install", "--package-lock-only", "--package-lock=true", folder=WORK / "express")


if __name__ == "__main__":
    print("tuned on:", ", ".join(sorted(set(COMMANDS) - set(FINAL))))
    print("final set:", ", ".join(FINAL))
