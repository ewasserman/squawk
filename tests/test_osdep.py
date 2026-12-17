"""Tests for what squawk does differently on Windows: owner-only files,
asking whether a process is alive, and stopping on a signal."""

import asyncio
import os
import subprocess
import sys
from pathlib import Path

from osutil import WINDOWS, ask_to_stop, open_to_others, stoppable
from squawk.osdep import (
    is_owner_only,
    make_private_dir,
    named_pipe_exists,
    process_is_alive,
    restrict_to_owner,
    user_name,
)


def test_a_file_open_to_others_is_owner_only_once_restricted(tmp_path: Path) -> None:
    path = str(tmp_path / "secret")
    with open(path, "w") as f:
        f.write("x")
    open_to_others(path)
    assert not is_owner_only(path)
    restrict_to_owner(path)
    assert is_owner_only(path)
    # Its owner can still read and write it.
    with open(path, "a") as f:
        f.write("y")
    with open(path) as f:
        assert f.read() == "xy"


def test_a_private_folder_protects_what_is_created_in_it(tmp_path: Path) -> None:
    loose = str(tmp_path / "loose")
    os.mkdir(loose)
    open_to_others(loose)
    folder = os.path.join(loose, "a", "private")
    make_private_dir(folder)
    assert is_owner_only(folder)
    inside = os.path.join(folder, "file")
    with open(inside, "w") as f:
        f.write("x")
    below = os.path.join(folder, "below")
    os.mkdir(below)
    if WINDOWS:
        # Windows hands the folder's access list down to what is made in it.
        # Elsewhere nobody else gets into the folder to begin with.
        assert is_owner_only(inside)
        assert is_owner_only(below)


def test_make_private_dir_leaves_an_existing_folder_as_it_is(tmp_path: Path) -> None:
    folder = str(tmp_path / "shared")
    os.mkdir(folder)
    open_to_others(folder)
    make_private_dir(folder)
    assert not is_owner_only(folder)


def test_asking_whether_a_process_is_alive_does_not_end_it() -> None:
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        assert process_is_alive(child.pid)
        # On Windows, `os.kill(pid, 0)` would have ended it.
        assert child.poll() is None
        assert process_is_alive(child.pid)
    finally:
        child.kill()
        child.wait()
    assert not process_is_alive(child.pid)
    assert process_is_alive(os.getpid())


def test_a_child_asked_to_stop_runs_its_stop_handler() -> None:
    code = (
        "import asyncio, sys\n"
        "from squawk.osdep import on_stop_signals\n"
        "async def main():\n"
        "    stop = asyncio.Event()\n"
        "    forget = on_stop_signals(stop.set)\n"
        "    print('ready', flush=True)\n"
        "    await stop.wait()\n"
        "    forget()\n"
        "    print('stopped cleanly', flush=True)\n"
        "asyncio.run(main())\n"
    )
    child = subprocess.Popen(
        [sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, **stoppable()
    )
    try:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == "ready"
        ask_to_stop(child)
        assert child.stdout.readline().strip() == "stopped cleanly"
        assert child.wait(10) == 0
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        if child.stdout is not None:
            child.stdout.close()


async def test_stop_signals_can_be_forgotten_twice() -> None:
    forget = None
    try:
        from squawk.osdep import on_stop_signals

        forget = on_stop_signals(lambda: None)
    finally:
        if forget is not None:
            forget()
            forget()
    await asyncio.sleep(0)


def test_the_user_name_is_text_and_a_missing_pipe_does_not_exist() -> None:
    assert isinstance(user_name(), str)
    assert not named_pipe_exists("\\\\.\\pipe\\squawk-test-no-such-pipe")


def test_output_that_is_not_a_console_takes_any_text() -> None:
    code = (
        "from squawk.osdep import use_utf8_stdio\n"
        "use_utf8_stdio()\n"
        "print('caf\\u00e9 \\u65e5\\u672c')\n"
    )
    # Without the variables that would choose Python's encoding for it.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")}
    command = [sys.executable, "-c", code]
    piped = subprocess.run(command, capture_output=True, env=env, check=False)
    assert piped.returncode == 0, piped.stderr
    if WINDOWS:
        # UTF-8 and a plain line end, not the code page and "\\r\\n".
        assert piped.stdout == "caf\u00e9 \u65e5\u672c\n".encode()
    # The null device counts as a terminal on Windows, but is no console.
    nowhere = subprocess.run(
        command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env, check=False
    )
    assert nowhere.returncode == 0, nowhere.stderr
