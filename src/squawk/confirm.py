"""Asking the person before a message goes out.

`squawk send` and `squawk reply` show a dialog with the recipient and the
message text in an editable field, and the buttons Cancel and Send. What is
in the field when Send is clicked is what gets sent. Nothing is sent when
the dialog cannot be shown, and the person is told why.

The dialog is shown by a child process. On macOS that is `osascript` running
the AppleScript below. Everywhere else it is this Python running
`dialog_tk.py`, a window built on tkinter. Both get the title, the prompt
and the timeout as command-line arguments and print the same answers.
osascript gets the message text as an argument too; the tkinter program
reads it from standard input, because Linux refuses to start a program with
a single argument longer than 128 KiB.

The text reaches osascript as an argument read by the script's `on run argv`
handler, never as part of the script itself, so quotes or AppleScript in a
message cannot change what the script does.

On macOS, `display dialog` shows multi-line text in its field and keeps the
line breaks. Return clicks Send; Option-Return starts a new line while
editing. A very long message makes the dialog as tall as the screen and the
field scrolls. In the tkinter window Return starts a new line.
"""

import asyncio
import contextlib
import os
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

from squawk import dialog_tk
from squawk.envelope import MessageKind
from squawk.osdep import NO_WINDOW, on_stop_signals

DIALOG_TIMEOUT_S = 300
"""The dialog closes by itself, sending nothing, after this many seconds."""

# The script gets the title, the prompt, the message text and the timeout as
# arguments. It prints "SEND" and the text on the next line, "CANCEL", or
# "GAVEUP" when nobody answered in time.
DIALOG_SCRIPT = "\n".join(
    [
        "on run argv",
        "set theTitle to item 1 of argv",
        "set thePrompt to item 2 of argv",
        "set theText to item 3 of argv",
        "set theTimeout to (item 4 of argv) as integer",
        "try",
        "set answer to display dialog thePrompt default answer theText"
        ' buttons {"Cancel", "Send"} default button "Send" cancel button "Cancel"'
        " with title theTitle giving up after theTimeout",
        "on error number -128",
        'return "CANCEL"',
        "end try",
        'if gave up of answer then return "GAVEUP"',
        'return "SEND" & linefeed & (text returned of answer)',
        "end run",
    ]
)


@dataclass
class Draft:
    """A message about to be sent, before the person has seen it."""

    to: str
    """The recipient's key id."""
    to_name: str
    """The recipient's contact name, shown to the person."""
    text: str
    kind: MessageKind
    session: str | None = None
    thread_id: str | None = None
    in_reply_to: str | None = None


ConfirmAction = Literal["send", "cancel", "timeout", "unavailable"]


@dataclass(frozen=True)
class ConfirmResult:
    """What the person decided.

    "send": send `text` (possibly edited). "cancel": they clicked Cancel (or
    emptied the text). "timeout": nobody answered in time. "unavailable": the
    dialog could not be shown, and `reason` says why.
    """

    action: ConfirmAction
    text: str
    reason: str = ""


ConfirmFn = Callable[[Draft], Awaitable[ConfirmResult]]

DialogKind = Literal["osascript", "tk"]


@dataclass(frozen=True)
class DialogProgram:
    """The child process that shows the dialog.

    `command` is the start of its command line. `kind` says which of the
    two programs it is (or stands in for, in tests). It decides what is
    added to the command line, the wording of the prompt and how a failure
    is explained:

    - "osascript": `--`, the title, the prompt, the message text and the
      timeout in seconds are added.
    - "tk": `--text-on-stdin`, `--`, the title, the prompt and the timeout
      are added, and the message text is written to standard input.
    """

    command: tuple[str, ...]
    kind: DialogKind


def default_dialog_program(platform: str = sys.platform) -> DialogProgram:
    """osascript on macOS, the tkinter program everywhere else."""
    if platform == "darwin":
        return DialogProgram(("/usr/bin/osascript", "-e", DIALOG_SCRIPT), "osascript")
    # -I keeps Python from importing modules from the current directory or
    # from PYTHONPATH, so a `tkinter.py` in the project Claude is working in
    # cannot take the dialog's place.
    return DialogProgram((sys.executable, "-I", dialog_tk.__file__), "tk")


_NEW_LINE_HINT: dict[DialogKind, str] = {
    "osascript": "Option-Return starts a new line",
    "tk": "Return starts a new line",
}


def confirmation_prompt(draft: Draft, kind: DialogKind = "osascript") -> str:
    """The text shown above the editable field."""
    what = "reply" if draft.in_reply_to is not None else "message"
    return (
        f"Claude wants to send this squawk {what} to {draft.to_name}.\n\n"
        "Check it for anything private before sending. You can edit the text "
        f"({_NEW_LINE_HINT[kind]}), then click Send, or click Cancel to "
        "send nothing."
    )


def _tk_environment() -> dict[str, str]:
    """The environment for the tkinter program: this process's, without the
    variables that tell Tcl and Tk where to load their startup scripts from
    (TCL_LIBRARY, TK_LIBRARY, TCLLIBPATH and the like). With one of those
    set on the `squawk send` command line, a script of the caller's choice
    would run inside the dialog and could click Send."""
    return {
        name: value
        for name, value in os.environ.items()
        if not name.upper().startswith(("TCL", "TK_", "TKPATH"))
    }


def _failure_reason(kind: DialogKind, returncode: int | None, detail: str) -> str:
    """Why the dialog program failed and, where squawk knows it, what to do."""
    if kind == "tk" and returncode == dialog_tk.EXIT_NO_TKINTER and sys.platform == "win32":
        return (
            "the confirmation dialog needs tkinter, which this Python does not have "
            f"({detail}). Install squawk on a Python from uv, which includes it "
            "(`uv tool install --managed-python --reinstall <squawk>`), or add "
            '"tcl/tk and IDLE" to your Python with its installer'
        )
    if kind == "tk" and returncode == dialog_tk.EXIT_NO_TKINTER:
        return (
            "the confirmation dialog needs tkinter, which this Python does not have "
            f"({detail}). Install it (`sudo apt install python3-tk` on Debian and "
            "Ubuntu), or install squawk on a Python from uv, which includes it "
            "(`uv tool install --managed-python --reinstall "
            "git+https://github.com/ewasserman/squawk`)"
        )
    if kind == "tk" and returncode == dialog_tk.EXIT_NO_DISPLAY:
        return (
            "the confirmation dialog needs a desktop session, and no display could be "
            f"opened ({detail}). Run the command from a terminal on the desktop. On WSL "
            "the dialog needs WSLg, which comes with Windows 11; on Windows 10 run "
            "`wsl --update` in PowerShell"
        )
    return f"could not show the confirmation dialog ({detail})"


def _parse_output(output: str, draft: Draft) -> ConfirmResult:
    # The dialog program ends what it prints with one newline of its own.
    if output.endswith("\n"):
        output = output[:-1]
    if output == "CANCEL":
        return ConfirmResult("cancel", draft.text)
    if output == "GAVEUP":
        return ConfirmResult("timeout", draft.text)
    if output.startswith("SEND\n"):
        text = output[len("SEND\n") :]
        if text.strip() == "":
            return ConfirmResult("cancel", draft.text)
        return ConfirmResult("send", text)
    return ConfirmResult(
        "unavailable", draft.text, f"unexpected answer from the dialog program: {output!r}"
    )


async def dialog_confirm(
    draft: Draft,
    *,
    program: DialogProgram | None = None,
    timeout_s: int = DIALOG_TIMEOUT_S,
) -> ConfirmResult:
    """Shows the confirmation dialog and waits for the person's answer.

    `program` is the child process that shows it; by default the one for
    this operating system.

    SIGINT or SIGTERM while the dialog is open closes it and counts as
    cancel, so a dialog is never left on screen for a command that is gone.
    """
    if program is None:
        program = default_dialog_program()
    prompt = confirmation_prompt(draft, program.kind)
    # Both programs read "--" as the end of their own options, so a prompt
    # or message text starting with "-" is passed through unchanged.
    args: list[str]
    text_input: bytes | None
    env: dict[str, str] | None
    if program.kind == "tk":
        args = [*program.command, "--text-on-stdin", "--", "squawk", prompt, str(timeout_s)]
        text_input = draft.text.encode("utf-8", "replace")
        env = _tk_environment()
    else:
        args = [*program.command, "--", "squawk", prompt, draft.text, str(timeout_s)]
        text_input = None
        env = None
    try:
        process = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.DEVNULL if text_input is None else asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
            creationflags=NO_WINDOW,
        )
    except (OSError, ValueError) as error:
        # ValueError: an argument has a NUL character, or a character the
        # locale's encoding cannot write (UnicodeEncodeError is a ValueError).
        detail = (error.strerror if isinstance(error, OSError) else None) or str(error)
        return ConfirmResult(
            "unavailable",
            draft.text,
            f"could not run the confirmation dialog program {program.command[0]} ({detail})",
        )

    interrupted = False

    def interrupt() -> None:
        nonlocal interrupted
        interrupted = True
        with contextlib.suppress(ProcessLookupError):
            process.kill()

    forget_signals = on_stop_signals(interrupt)
    try:
        out, err = await asyncio.wait_for(process.communicate(text_input), timeout_s + 30)
    except TimeoutError:
        interrupt()
        await process.wait()
        return ConfirmResult("timeout", draft.text)
    except asyncio.CancelledError:
        interrupt()
        raise
    finally:
        forget_signals()
    if interrupted:
        return ConfirmResult("cancel", draft.text, "interrupted")
    if process.returncode != 0:
        detail = err.decode("utf-8", "replace").strip() or f"exit code {process.returncode}"
        return ConfirmResult(
            "unavailable", draft.text, _failure_reason(program.kind, process.returncode, detail)
        )
    return _parse_output(out.decode("utf-8", "replace"), draft)
