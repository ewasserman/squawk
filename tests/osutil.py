"""What tests need that differs between Windows and the other systems."""

import os
import signal
import stat
import subprocess
import sys
import tempfile
from typing import Any

from squawk.osdep import is_owner_only, process_is_alive

WINDOWS = sys.platform == "win32"

SHORT_TMP = tempfile.gettempdir() if sys.platform == "win32" else "/tmp"
"""Where tests make their temporary squawk homes. Unix socket paths are
limited to about 104 bytes on macOS, so elsewhere it is /tmp and not the
longer folder pytest would give. Windows has no /tmp and no such limit."""


def is_private_file(path: str) -> bool:
    """Whether the file is its owner's alone: mode 0600, or on Windows an
    access list with nobody but the user, SYSTEM and Administrators."""
    if sys.platform == "win32":
        return is_owner_only(path)
    return stat.S_IMODE(os.stat(path).st_mode) == 0o600


def is_private_dir(path: str) -> bool:
    """Like `is_private_file`, for a folder (mode 0700)."""
    if sys.platform == "win32":
        return is_owner_only(path)
    return stat.S_IMODE(os.stat(path).st_mode) == 0o700


def open_to_others(path: str) -> None:
    """Lets everyone on the machine read the file or folder, as one created
    carelessly would."""
    if sys.platform == "win32":
        # S-1-1-0 is Everyone.
        subprocess.run(["icacls", path, "/grant", "*S-1-1-0:(R)"], check=True, capture_output=True)
    else:
        os.chmod(path, 0o755 if os.path.isdir(path) else 0o644)


def alive(pid: int) -> bool:
    """Whether the process exists. (`os.kill(pid, 0)` asks that elsewhere,
    but ends the process on Windows.)"""
    return process_is_alive(pid)


def script_command(path: str) -> tuple[str, ...]:
    """The start of a command line that runs the Python script at `path`.
    Elsewhere the script is run by its "#!" line; Windows has no such thing,
    so Python is named there."""
    if sys.platform == "win32":
        return (sys.executable, path)
    return (path,)


def permissions(path: str) -> object:
    """Who may use the file or folder, in a form that can be compared: the
    permission bits, or on Windows its access list as text."""
    if sys.platform == "win32":
        from squawk.osdep import _access_list

        return _access_list(path)
    return stat.S_IMODE(os.stat(path).st_mode)


def stoppable() -> dict[str, Any]:
    """Popen arguments for a child that `ask_to_stop` can stop. On Windows
    only a child in its own process group can be sent Ctrl-Break."""
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {}


def ask_to_stop(child: "subprocess.Popen[Any]") -> None:
    """Asks a child started with `stoppable()` to stop: SIGTERM, or on
    Windows Ctrl-Break, which is what a program can catch there."""
    if sys.platform == "win32":
        child.send_signal(signal.CTRL_BREAK_EVENT)
    else:
        child.send_signal(signal.SIGTERM)
