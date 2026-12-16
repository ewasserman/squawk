"""Tests for the desktop notification shown when a message has no session
to go to, with stand-ins for `notify-send` and `osascript`."""

import json
import os
import sys
import time
from pathlib import Path

import pytest

from squawk.inbox import desktop_notify


def stand_in(directory: Path, name: str) -> tuple[str, Path]:
    """Writes a program that saves its arguments as JSON. Returns its path
    and the path of the file it writes."""
    saved = directory / f"{name}-args.json"
    path = directory / name
    path.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        f"saved = {str(saved)!r}\n"
        "json.dump(sys.argv[1:], open(saved + '.tmp', 'w'))\n"
        "os.replace(saved + '.tmp', saved)\n",
        encoding="utf-8",
    )
    path.chmod(0o755)
    return str(path), saved


def wait_for_args(saved: Path, timeout: float = 10.0) -> list[str]:
    deadline = time.monotonic() + timeout
    while not saved.exists():
        assert time.monotonic() < deadline, "the notification program was not run"
        time.sleep(0.02)
    args = json.loads(saved.read_text(encoding="utf-8"))
    assert isinstance(args, list)
    return args


def test_linux_passes_the_title_and_text_to_notify_send_as_arguments(tmp_path: Path) -> None:
    program, saved = stand_in(tmp_path, "notify-send")
    desktop_notify("squawk: message from bob", "hello there", platform="linux", notify_send=program)
    assert wait_for_args(saved) == [
        "--app-name=squawk",
        "--",
        "squawk: message from bob",
        "hello there",
    ]


def test_linux_text_starting_with_a_dash_comes_after_the_end_of_options(tmp_path: Path) -> None:
    program, saved = stand_in(tmp_path, "notify-send")
    desktop_notify("-t 1", "--urgency=critical", platform="linux", notify_send=program)
    args = wait_for_args(saved)
    assert args[args.index("--") + 1 :] == ["-t 1", "--urgency=critical"]


def test_linux_escapes_the_characters_that_make_a_tag_in_the_text(tmp_path: Path) -> None:
    program, saved = stand_in(tmp_path, "notify-send")
    desktop_notify(
        "squawk: message from bob",
        'see <a href="http://example.com">this</a> & that',
        platform="linux",
        notify_send=program,
    )
    assert wait_for_args(saved)[-1] == (
        'see &lt;a href="http://example.com"&gt;this&lt;/a&gt; &amp; that'
    )


def test_linux_finds_notify_send_on_the_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, saved = stand_in(tmp_path, "notify-send")
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    desktop_notify("title", "text", platform="linux")
    assert wait_for_args(saved)[-2:] == ["title", "text"]


def test_does_nothing_when_the_program_is_missing(tmp_path: Path) -> None:
    missing = str(tmp_path / "missing")
    desktop_notify("title", "text", platform="linux", notify_send=missing)
    desktop_notify("title", "text", platform="darwin", osascript=missing)
    assert list(tmp_path.iterdir()) == []


def test_does_nothing_when_the_program_cannot_be_started(tmp_path: Path) -> None:
    # Executable, but its interpreter does not exist.
    broken = tmp_path / "notify-send"
    broken.write_text("#!/nonexistent/interpreter\n", encoding="utf-8")
    broken.chmod(0o755)
    desktop_notify("title", "text", platform="linux", notify_send=str(broken))


def test_macos_still_passes_the_title_and_text_to_osascript(tmp_path: Path) -> None:
    program, saved = stand_in(tmp_path, "osascript")
    # A notify-send next to it must not be used on macOS.
    other, other_saved = stand_in(tmp_path, "notify-send")
    desktop_notify(
        "squawk: message from bob",
        "<hello> & -there",
        platform="darwin",
        osascript=program,
        notify_send=other,
    )
    args = wait_for_args(saved)
    assert args[0] == "-e"
    assert "display notification (item 2 of argv) with title (item 1 of argv)" in args[1]
    assert args[2:] == ["squawk: message from bob", "<hello> & -there"]
    assert not other_saved.exists()
