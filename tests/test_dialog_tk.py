"""Tests for the tkinter confirmation dialog, run as a child process the way
`squawk send` runs it.

The tests that open a window need a display. On Linux, CI gives them a
virtual one (xvfb). They are skipped where there is no display, and on macOS
and Windows (where the windows would appear on the screen of whoever runs
the tests) unless SQUAWK_TEST_TK=1. With
SQUAWK_REQUIRE_TK_TESTS=1, as in CI, a missing display is a failure and not
a skip, so the tests cannot silently stop running there.
"""

import importlib.util
import os
import subprocess
import sys

import pytest

from squawk import dialog_tk
from squawk.confirm import (
    ConfirmResult,
    DialogProgram,
    Draft,
    default_dialog_program,
    dialog_confirm,
)

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
PROGRAM = os.path.abspath(dialog_tk.__file__)

HAS_TKINTER = importlib.util.find_spec("_tkinter") is not None


def _why_no_window() -> str | None:
    if not HAS_TKINTER:
        return "this Python has no tkinter"
    if sys.platform in ("darwin", "win32"):
        if os.environ.get("SQUAWK_TEST_TK") == "1":
            return None
        return "opens windows on the screen; set SQUAWK_TEST_TK=1 to run on macOS or Windows"
    if not os.environ.get("DISPLAY"):
        return "no display (run under xvfb-run)"
    return None


@pytest.fixture
def window() -> None:
    """Skips the test when no window can be opened here."""
    reason = _why_no_window()
    if reason is None:
        return
    if os.environ.get("SQUAWK_REQUIRE_TK_TESTS") == "1":
        pytest.fail(f"SQUAWK_REQUIRE_TK_TESTS=1 but the dialog cannot be shown: {reason}")
    pytest.skip(reason)


# Runs the dialog and, once it is on screen, the test's statements, with `d`
# bound to the dialog. The statements stand in for the person.
DRIVER = """
import sys
from squawk import dialog_tk

def act(d):
{act}

def on_ready(d):
    d.root.after(100, lambda: act(d))

sys.exit(dialog_tk.run(sys.argv[1:], on_ready=on_ready))
"""

PROMPT = "Claude wants to send this squawk message to bob."


def drive(act: str, text: str, timeout_s: int = 30) -> subprocess.CompletedProcess[bytes]:
    body = "\n".join("    " + line for line in act.splitlines()) or "    pass"
    return subprocess.run(
        [
            sys.executable,
            "-c",
            DRIVER.format(act=body),
            "--",
            "squawk",
            PROMPT,
            text,
            str(timeout_s),
        ],
        env={**os.environ, "PYTHONPATH": SRC},
        capture_output=True,
        timeout=60,
        check=False,
    )


def answer(result: subprocess.CompletedProcess[bytes]) -> str:
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    return result.stdout.decode("utf-8")


CLICK_SEND = "d.send_button.invoke()"

AWKWARD_TEXTS = [
    "hello",
    "She said \"hi\" and 'bye' & {braces} $HOME `ls` \\n",
    "-e starts with a dash",
    "--",
    "first line\nsecond line\n\nfourth line",
    "trailing newlines stay\n\n",
    "  leading and trailing spaces  ",
    "héllo, Привет, 日本語, שלום, 🙂",
]


@pytest.mark.parametrize("text", AWKWARD_TEXTS)
def test_send_returns_the_text_unchanged(window: None, text: str) -> None:
    assert answer(drive(CLICK_SEND, text)) == f"SEND\n{text}\n"


def test_send_returns_the_edited_text(window: None) -> None:
    act = "d.field.insert('end', ' and more')\n" + CLICK_SEND
    assert answer(drive(act, "hello")) == "SEND\nhello and more\n"


def test_the_field_shows_the_prompt_and_the_message(window: None) -> None:
    # The driver prints what the window holds on stderr, then cancels.
    act = (
        "labels = [w.cget('text') for w in d.root.winfo_children()[0].winfo_children()"
        " if w.winfo_class() == 'TLabel']\n"
        "sys.stderr.write(repr((d.root.title(), labels, d.field.get('1.0', 'end-1c'))))\n"
        "d.cancel_button.invoke()"
    )
    result = drive(act, "the message")
    assert answer(result) == "CANCEL\n"
    assert result.stderr.decode("utf-8") == repr(("squawk", [PROMPT], "the message"))


def test_return_starts_a_new_line_and_does_not_send(window: None) -> None:
    act = (
        "d.field.focus_force()\n"
        "d.field.mark_set('insert', 'end-1c')\n"
        "d.field.event_generate('<Return>')\n"
        "d.root.update()\n"
        "assert d.answer is None\n"
        "d.field.insert('end', 'next')\n" + CLICK_SEND
    )
    assert answer(drive(act, "first")) == "SEND\nfirst\nnext\n"


def test_control_return_sends(window: None) -> None:
    act = "d.field.focus_force()\nd.field.event_generate('<Control-Return>')"
    assert answer(drive(act, "hello")) == "SEND\nhello\n"


def test_tab_leaves_the_field_and_is_not_typed(window: None) -> None:
    act = "d.field.focus_force()\nd.field.event_generate('<Tab>')\nd.root.update()\n" + CLICK_SEND
    assert answer(drive(act, "hello")) == "SEND\nhello\n"


def test_cancel_button_cancels(window: None) -> None:
    act = "d.field.insert('end', ' edited')\nd.cancel_button.invoke()"
    assert answer(drive(act, "hello")) == "CANCEL\n"


def test_escape_cancels(window: None) -> None:
    act = "d.field.focus_force()\nd.field.event_generate('<Escape>')"
    assert answer(drive(act, "hello")) == "CANCEL\n"


def test_closing_the_window_cancels(window: None) -> None:
    # What the window manager's close button runs.
    act = "d.root.tk.call(d.root.protocol('WM_DELETE_WINDOW'))"
    assert answer(drive(act, "hello")) == "CANCEL\n"


def test_gives_up_after_the_timeout(window: None) -> None:
    assert answer(drive("", "hello", timeout_s=1)) == "GAVEUP\n"


def test_an_empty_field_is_sent_as_empty_text(window: None) -> None:
    # `squawk send` treats this as cancel; the dialog only reports it.
    act = "d.field.delete('1.0', 'end')\n" + CLICK_SEND
    assert answer(drive(act, "hello")) == "SEND\n\n"


def run_program(
    *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, "-I", PROGRAM, *args],
        env=os.environ if env is None else env,
        capture_output=True,
        timeout=60,
        check=False,
    )


def test_the_text_can_come_on_standard_input(window: None) -> None:
    # Longer than Linux allows for one argument (128 KiB).
    text = "-héllo 日本語\n" + ("sixteen words of text " * 4 + "\n") * 3400
    assert len(text.encode("utf-8")) > 256 * 1024
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            DRIVER.format(act="    " + CLICK_SEND),
            "--text-on-stdin",
            "--",
            "squawk",
            PROMPT,
            "30",
        ],
        env={**os.environ, "PYTHONPATH": SRC},
        input=text.encode("utf-8"),
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert answer(result) == f"SEND\n{text}\n"


def test_one_very_long_line_does_not_stop_the_window_from_opening(window: None) -> None:
    # Tk lays out a long unbroken line slowly; the window must still open
    # and answer. (Scrolling to the end of such a line stays slow.)
    text = "x" * 300_000
    result = subprocess.run(
        [sys.executable, "-I", PROGRAM, "--text-on-stdin", "--", "squawk", PROMPT, "1"],
        input=text.encode("utf-8"),
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert answer(result) == "GAVEUP\n"


def test_the_program_runs_by_its_path(window: None) -> None:
    result = run_program("--", "squawk", PROMPT, "-hello", "1")
    assert answer(result) == "GAVEUP\n"


@pytest.mark.skipif(
    sys.platform in ("darwin", "win32"), reason="macOS and Windows always have a display"
)
@pytest.mark.skipif(not HAS_TKINTER, reason="this Python has no tkinter")
def test_no_display_exits_with_its_own_code_and_one_line() -> None:
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
    result = run_program("--", "squawk", PROMPT, "hello", "5", env=env)
    assert result.returncode == dialog_tk.EXIT_NO_DISPLAY
    assert result.stdout == b""
    error = result.stderr.decode("utf-8")
    assert error.startswith("no display: ")
    assert error.count("\n") == 1 and error.endswith("\n")


def test_no_tkinter_exits_with_its_own_code_and_one_line() -> None:
    # A None entry in sys.modules makes `import tkinter` fail as it does on
    # a Python installed without it.
    code = (
        "import sys\n"
        "sys.modules['tkinter'] = None\n"
        "from squawk import dialog_tk\n"
        "sys.exit(dialog_tk.run(sys.argv[1:]))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code, "--", "squawk", PROMPT, "hello", "5"],
        env={**os.environ, "PYTHONPATH": SRC},
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == dialog_tk.EXIT_NO_TKINTER
    assert result.stdout == b""
    error = result.stderr.decode("utf-8")
    assert error.startswith("tkinter is not installed: ")
    assert error.count("\n") == 1 and error.endswith("\n")


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--text-on-stdin", "squawk", PROMPT],
        ["squawk", PROMPT, "hello"],
        ["squawk", PROMPT, "hello", "soon"],
        ["a", "b", "c", "0"],
    ],
)
def test_wrong_arguments_exit_with_the_usage(args: list[str]) -> None:
    result = run_program(*args)
    assert result.returncode == dialog_tk.EXIT_USAGE
    assert result.stdout == b""
    assert "usage: dialog_tk.py" in result.stderr.decode("utf-8")


# The same program, started the way `squawk send` starts it.


def tk_program() -> DialogProgram:
    program = default_dialog_program("linux")
    assert program.kind == "tk"
    return program


DRAFT = Draft(to="k", to_name="bob", text="-hello\nthere", kind="text")


async def test_squawk_send_starts_the_program_and_reads_its_answer(window: None) -> None:
    result = await dialog_confirm(DRAFT, program=tk_program(), timeout_s=1)
    assert result == ConfirmResult("timeout", DRAFT.text)


@pytest.mark.skipif(
    sys.platform in ("darwin", "win32"), reason="macOS and Windows always have a display"
)
@pytest.mark.skipif(not HAS_TKINTER, reason="this Python has no tkinter")
async def test_squawk_send_explains_a_missing_display(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    result = await dialog_confirm(DRAFT, program=tk_program(), timeout_s=5)
    assert result.action == "unavailable"
    assert result.reason.startswith("the confirmation dialog needs a desktop session")
    assert "WSLg" in result.reason
