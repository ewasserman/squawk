"""The confirmation dialog for systems without `osascript`, built on tkinter.

This file is run as a child process, the way `squawk.confirm` runs
`osascript` on macOS. It takes the same four arguments as the AppleScript
there and prints the same answers:

    python dialog_tk.py [--] <title> <prompt> <message text> <timeout in seconds>
    python dialog_tk.py --text-on-stdin [--] <title> <prompt> <timeout in seconds>

With `--text-on-stdin` the message text is read from standard input (UTF-8)
and is not an argument. `squawk send` uses this form, because Linux refuses
to start a program with a single argument longer than 128 KiB, and a
message can be longer than that.

On standard output, in UTF-8: `SEND` and the text of the field on the
following lines, `CANCEL`, or `GAVEUP` when nobody answered in time. One
newline ends the output, as with osascript.

The window has the prompt, an editable multi-line text field, and the
buttons Cancel and Send. Return starts a new line in the field;
Control-Return is the same as clicking Send. Escape or closing the window is
the same as clicking Cancel.

When the dialog cannot be shown the program prints one line on standard
error and exits with `EXIT_NO_TKINTER` or `EXIT_NO_DISPLAY`.

The file imports nothing from squawk, so it can be run by its path with
`python -I`, which keeps Python from importing a `tkinter.py` planted in the
current directory.
"""

import contextlib
import sys
from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import tkinter

EXIT_USAGE = 2
"""The arguments were wrong."""
EXIT_NO_TKINTER = 3
"""tkinter could not be imported."""
EXIT_NO_DISPLAY = 4
"""tkinter is there, but no window could be opened."""

USAGE = (
    "usage: dialog_tk.py [--] <title> <prompt> <message text> <timeout in seconds>\n"
    "       dialog_tk.py --text-on-stdin [--] <title> <prompt> <timeout in seconds>"
)

_PROMPT_WIDTH_PX = 520


class Dialog:
    """The dialog window. `answer` is None until the person (or the timeout)
    has decided, then "SEND", "CANCEL" or "GAVEUP"; `text` is what was in the
    field at that moment."""

    def __init__(
        self, tk: "tkinter.Tk", title: str, prompt: str, text: str, timeout_s: int
    ) -> None:
        import tkinter
        from tkinter import ttk

        self.root = tk
        self.answer: str | None = None
        self.text = text

        tk.title(title)
        tk.protocol("WM_DELETE_WINDOW", self.cancel)
        tk.bind("<Escape>", self._on_cancel_key)

        frame = ttk.Frame(tk, padding=16)
        frame.pack(fill="both", expand=True)

        wrap = _PROMPT_WIDTH_PX
        if sys.platform == "win32":
            # Text is drawn larger on a scaled screen; keep the prompt as wide.
            wrap = round(wrap * max(1.0, tk.winfo_fpixels("1i") / 96))
        label = ttk.Label(frame, text=prompt, wraplength=wrap, justify="left")
        label.pack(fill="x", anchor="w")

        field_frame = ttk.Frame(frame)
        field_frame.pack(fill="both", expand=True, pady=(12, 12))
        scrollbar = ttk.Scrollbar(field_frame, orient="vertical")
        self.field = tkinter.Text(
            field_frame,
            width=64,
            height=10,
            wrap="word",
            undo=True,
            yscrollcommand=scrollbar.set,
        )
        scrollbar.configure(command=self.field.yview)
        scrollbar.pack(side="right", fill="y")
        self.field.pack(side="left", fill="both", expand=True)
        self.field.insert("1.0", text)
        # The cursor starts at the top, where the person starts reading.
        # Moving to the end instead would make Tk lay out all of the text
        # first, which takes minutes when the message is one line of tens
        # of thousands of characters.
        self.field.mark_set("insert", "1.0")
        # Tab moves to the buttons, as in other dialogs, and is not typed
        # into the message.
        self.field.bind("<Tab>", self._focus_next)
        self.field.bind("<Shift-Tab>", self._focus_previous)
        # What X11 sends for Shift-Tab. Other systems do not know the name.
        with contextlib.suppress(tkinter.TclError):
            self.field.bind("<ISO_Left_Tab>", self._focus_previous)
        self.field.bind("<Control-Return>", self._on_send_key)
        self.field.bind("<Control-KP_Enter>", self._on_send_key)

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x")
        self.send_button = ttk.Button(buttons, text="Send", command=self.send)
        self.send_button.pack(side="right")
        self.cancel_button = ttk.Button(buttons, text="Cancel", command=self.cancel)
        self.cancel_button.pack(side="right", padx=(0, 8))
        for button in (self.send_button, self.cancel_button):
            button.bind("<Return>", self._invoke_focused)
            button.bind("<KP_Enter>", self._invoke_focused)

        tk.after(timeout_s * 1000, self.give_up)
        self._show_in_front()

    def _show_in_front(self) -> None:
        import tkinter

        tk = self.root
        tk.update_idletasks()
        width, height = tk.winfo_reqwidth(), tk.winfo_reqheight()
        x = max(0, (tk.winfo_screenwidth() - width) // 2)
        y = max(0, (tk.winfo_screenheight() - height) // 3)
        tk.geometry(f"+{x}+{y}")
        tk.minsize(width, height)
        # A window manager may refuse any of these; the dialog still works.
        with contextlib.suppress(tkinter.TclError):
            tk.attributes("-topmost", True)
        tk.lift()
        self.field.focus_force()

    def send(self) -> None:
        # The Text widget always keeps one newline of its own at the end.
        self._finish("SEND", self.field.get("1.0", "end-1c"))

    def cancel(self) -> None:
        self._finish("CANCEL", self.text)

    def give_up(self) -> None:
        self._finish("GAVEUP", self.text)

    def _finish(self, answer: str, text: str) -> None:
        if self.answer is not None:
            return
        self.answer = answer
        self.text = text
        self.root.destroy()

    def _on_send_key(self, _event: object) -> str:
        self.send()
        return "break"

    def _on_cancel_key(self, _event: object) -> str:
        self.cancel()
        return "break"

    def _focus_next(self, _event: object) -> str:
        widget = self.field.tk_focusNext()
        if widget is not None:
            widget.focus_set()
        return "break"

    def _focus_previous(self, _event: object) -> str:
        widget = self.field.tk_focusPrev()
        if widget is not None:
            widget.focus_set()
        return "break"

    def _invoke_focused(self, event: "tkinter.Event[tkinter.Misc]") -> str:
        event.widget.invoke()  # type: ignore[attr-defined]
        return "break"


def _draw_sharply() -> None:
    """On Windows, says that this program draws at the screen's own
    resolution. Without it Windows draws the window small and stretches it,
    which is blurred on a screen scaled above 100%. Does nothing elsewhere,
    or where Windows refuses."""
    if sys.platform == "win32":
        import ctypes

        with contextlib.suppress(Exception):
            ctypes.windll.shcore.SetProcessDpiAwareness(1)


def _one_line(error: BaseException) -> str:
    return " ".join(str(error).split()) or type(error).__name__


def run(argv: list[str], on_ready: Callable[[Dialog], None] | None = None) -> int:
    """Shows the dialog, prints the answer and returns the exit code.

    `on_ready` is called with the dialog once it is on screen. Tests use it
    to press the buttons. It can only be passed by Python code that imports
    this module; no argument or environment variable reaches it.
    """
    text_on_stdin = argv[:1] == ["--text-on-stdin"]
    if text_on_stdin:
        argv = argv[1:]
    wanted = 3 if text_on_stdin else 4
    if len(argv) == wanted + 1 and argv[0] == "--":
        argv = argv[1:]
    if len(argv) != wanted:
        sys.stderr.write(USAGE + "\n")
        return EXIT_USAGE
    if text_on_stdin:
        title, prompt, timeout_arg = argv
        text = sys.stdin.buffer.read().decode("utf-8", "replace")
    else:
        title, prompt, text, timeout_arg = argv
    try:
        timeout_s = int(timeout_arg)
    except ValueError:
        timeout_s = 0
    if timeout_s <= 0:
        sys.stderr.write(f"the timeout must be a whole number of seconds above 0\n{USAGE}\n")
        return EXIT_USAGE

    try:
        import tkinter
        from tkinter import ttk  # noqa: F401  (fails here, not while building the window)
    except ImportError as error:
        sys.stderr.write(f"tkinter is not installed: {_one_line(error)}\n")
        return EXIT_NO_TKINTER
    _draw_sharply()
    try:
        tk = tkinter.Tk()
    except tkinter.TclError as error:
        sys.stderr.write(f"no display: {_one_line(error)}\n")
        return EXIT_NO_DISPLAY

    dialog = Dialog(tk, title, prompt, text, timeout_s)
    if on_ready is not None:
        on_ready(dialog)
    tk.mainloop()

    answer = dialog.answer or "CANCEL"
    output = f"SEND\n{dialog.text}\n" if answer == "SEND" else f"{answer}\n"
    sys.stdout.buffer.write(output.encode("utf-8", "replace"))
    sys.stdout.buffer.flush()
    return 0


def main() -> None:
    sys.exit(run(sys.argv[1:]))


if __name__ == "__main__":
    main()
