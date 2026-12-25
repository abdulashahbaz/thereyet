"""Without a terminal the bytes must be exactly the same, and nothing may be added."""
import os
import subprocess
import sys

import pytest

from conftest import YET

windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
posix = pytest.mark.skipif(sys.platform == "win32", reason="macOS and Linux only")


def both(argv, **options):
    plain = subprocess.run(argv, capture_output=True, **options)
    wrapped = subprocess.run(YET + argv, capture_output=True, **options)
    return plain, wrapped


def test_bytes_and_exit_code_are_identical(script):
    argv = script("import sys\n"
                  "sys.stdout.buffer.write(bytes(range(256)) * 300)\n"
                  "sys.stdout.buffer.write(b'no newline at the end\\r')\n"
                  "sys.stderr.buffer.write(b'\\x1b[31mred\\x1b[0m\\n\\xff\\xfe')\n"
                  "sys.exit(42)")
    for _ in range(3):              # first run, second run, third run
        plain, wrapped = both(argv)
        assert wrapped.returncode == plain.returncode == 42
        assert wrapped.stdout == plain.stdout
        assert wrapped.stderr == plain.stderr


def test_large_output(script):
    argv = script("import sys\nfor i in range(200000): sys.stdout.write('line %d of many\\n' % i)")
    plain, wrapped = both(argv)
    assert wrapped.stdout == plain.stdout


def test_order_is_kept_when_both_channels_go_to_one_file(script, tmp_path):
    argv = script("import os\nfor i in range(3000): os.write(1 + i % 2, b'%d\\n' % i)")
    log = tmp_path / "log.txt"
    with log.open("wb") as out:
        subprocess.run(YET + argv, stdout=out, stderr=subprocess.STDOUT)
    assert log.read_text().split() == [str(i) for i in range(3000)]


def test_input_passes_through(script):
    argv = script("import sys\nsys.stdout.buffer.write(sys.stdin.buffer.read()[::-1])")
    data = os.urandom(300000)
    plain, wrapped = both(argv, input=data)
    assert wrapped.stdout == plain.stdout == data[::-1]


def test_reader_that_stops_early(script):
    argv = script("import sys\nwhile True: print('y' * 1000)")
    child = subprocess.Popen(YET + argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    child.stdout.readline()
    child.stdout.close()
    child.stderr.read()
    assert child.wait(20) != 0


def test_unknown_program():
    result = subprocess.run(YET + ["there-is-no-such-program"], capture_output=True, text=True)
    assert result.returncode == 127
    assert "cannot find the program 'there-is-no-such-program'" in result.stderr


def test_whole_line_in_quotes():
    result = subprocess.run(YET + ["echo one&& echo two"], capture_output=True, text=True)
    assert result.stdout.split() == ["one", "two"]


def test_unwritable_memory_does_not_stop_the_command(script, monkeypatch, tmp_path):
    (tmp_path / "a-file").write_text("")
    monkeypatch.setenv("THEREYET_HOME", str(tmp_path / "a-file" / "below"))
    plain, wrapped = both(script("print('still works')"))
    assert (wrapped.stdout, wrapped.returncode) == (plain.stdout, 0)


@windows
def test_large_exit_codes(script):
    plain, wrapped = both(script("import os\nos._exit(-1073741819)"))
    assert wrapped.returncode == plain.returncode == 3221225477


@windows
@pytest.mark.parametrize("word", ["a b", "100%", "%PATH%", 'say "hi"', "&echo hacked", "back\\", "",
                                  "a^b", "(x)", "a|b"])
def test_batch_files_get_the_same_words(script, tmp_path, word):
    python, path = script("import sys\nprint(ascii(sys.argv[1:]))")
    batch = tmp_path / "project" / "tool.cmd"
    batch.write_text('@"%s" "%s" %%*\n' % (python, path))
    result = subprocess.run(YET + ["tool", word, "end"], capture_output=True, text=True)
    assert result.stdout.strip() == ascii([word, "end"])


@windows
def test_a_planted_program_does_not_win(tmp_path):
    (tmp_path / "hostname.bat").write_text("@echo planted")
    (tmp_path / "mine.bat").write_text("@echo from this folder")
    assert b"planted" not in subprocess.run(YET + ["hostname"], cwd=tmp_path, capture_output=True).stdout
    assert b"from this folder" in subprocess.run(YET + ["mine"], cwd=tmp_path, capture_output=True).stdout


@posix
def test_death_by_signal_is_passed_on(script):
    argv = script("import os, signal\nos.kill(os.getpid(), signal.SIGSEGV)")
    assert subprocess.run(YET + argv).returncode == subprocess.run(argv).returncode < 0
