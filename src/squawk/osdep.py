"""What differs between Windows and the other systems squawk runs on.

macOS and Linux keep private files private with permission bits, tell a
process to stop with a signal and start a background process in its own
session. Windows has none of these in the same form, so each function here
does the nearest thing on Windows:

- Private files and folders get an access list that names only the current
  user, SYSTEM and the Administrators group, and inherits nothing from the
  folder above (`restrict_to_owner`). That is what 0600 and 0700 mean
  elsewhere.
- Ctrl-C and Ctrl-Break are caught with `signal.signal`, because the
  Windows event loop has no `add_signal_handler` (`on_stop_signals`).
- A background process is started without a console window, in its own
  process group, outside the job of the process that starts it, so that it
  outlives the terminal or the Claude Code session it was started from
  (`spawn_detached`).
- Whether a process is alive is asked of Windows directly. `os.kill(pid, 0)`
  must never be used for that there: on Windows it ends the process.
"""

import asyncio
import contextlib
import io
import os
import re
import signal
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from types import FrameType

NO_WINDOW: int = 0
"""Popen `creationflags` for a helper program (git, the dialog, a
notification): on Windows it gets no console window of its own. A service
without a console would otherwise flash one open for every helper."""

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    NO_WINDOW = subprocess.CREATE_NO_WINDOW

    _advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _SDDL_REVISION_1 = 1
    _SE_FILE_OBJECT = 1
    _DACL_SECURITY_INFORMATION = 0x00000004
    _PROTECTED_DACL_SECURITY_INFORMATION = 0x80000000
    _TOKEN_QUERY = 0x0008
    _TOKEN_USER_CLASS = 1
    _SYNCHRONIZE = 0x00100000
    _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    _WAIT_TIMEOUT = 0x00000102
    _ERROR_ACCESS_DENIED = 5
    _ERROR_FILE_NOT_FOUND = 2

    _kernel32.WaitNamedPipeW.restype = wintypes.BOOL
    _kernel32.WaitNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD]
    _kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    _kernel32.GetCurrentProcess.argtypes = []
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.WaitForSingleObject.restype = wintypes.DWORD
    _kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.LocalFree.restype = ctypes.c_void_p
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _advapi32.OpenProcessToken.restype = wintypes.BOOL
    _advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    _advapi32.GetTokenInformation.restype = wintypes.BOOL
    _advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
    _advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    _advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
    _advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p,
    ]
    _advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW.restype = wintypes.BOOL
    _advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p,
    ]
    _advapi32.GetSecurityDescriptorDacl.restype = wintypes.BOOL
    _advapi32.GetSecurityDescriptorDacl.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.BOOL),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(wintypes.BOOL),
    ]
    _advapi32.SetNamedSecurityInfoW.restype = wintypes.DWORD
    _advapi32.SetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_int,
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    _advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD
    _advapi32.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_int,
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
    ]

    _SYSTEM_SID = "S-1-5-18"
    _ADMINISTRATORS_SID = "S-1-5-32-544"
    _user_sid: str | None = None

    def _last_error() -> OSError:
        return ctypes.WinError(ctypes.get_last_error())

    def _current_user_sid() -> str:
        """The security identifier of the user this process runs as, as text
        ("S-1-5-21-...")."""
        global _user_sid
        if _user_sid is not None:
            return _user_sid
        token = wintypes.HANDLE()
        if not _advapi32.OpenProcessToken(
            _kernel32.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)
        ):
            raise _last_error()
        try:
            size = wintypes.DWORD(0)
            _advapi32.GetTokenInformation(token, _TOKEN_USER_CLASS, None, 0, ctypes.byref(size))
            buffer = ctypes.create_string_buffer(size.value)
            if not _advapi32.GetTokenInformation(
                token, _TOKEN_USER_CLASS, buffer, size, ctypes.byref(size)
            ):
                raise _last_error()
            # The buffer starts with a pointer to the identifier.
            sid = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]
            text = ctypes.c_void_p()
            if not _advapi32.ConvertSidToStringSidW(sid, ctypes.byref(text)):
                raise _last_error()
            try:
                _user_sid = ctypes.cast(text, ctypes.c_wchar_p).value or ""
            finally:
                _kernel32.LocalFree(text)
        finally:
            _kernel32.CloseHandle(token)
        return _user_sid

    def _set_owner_only(path: str, directory: bool) -> None:
        inherit = "OICI" if directory else ""
        sddl = "D:P" + "".join(
            f"(A;{inherit};FA;;;{sid})"
            for sid in (_current_user_sid(), _SYSTEM_SID, _ADMINISTRATORS_SID)
        )
        descriptor = ctypes.c_void_p()
        if not _advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl, _SDDL_REVISION_1, ctypes.byref(descriptor), None
        ):
            raise _last_error()
        try:
            present = wintypes.BOOL()
            defaulted = wintypes.BOOL()
            dacl = ctypes.c_void_p()
            if not _advapi32.GetSecurityDescriptorDacl(
                descriptor, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted)
            ):
                raise _last_error()
            error = _advapi32.SetNamedSecurityInfoW(
                path,
                _SE_FILE_OBJECT,
                _DACL_SECURITY_INFORMATION | _PROTECTED_DACL_SECURITY_INFORMATION,
                None,
                None,
                dacl,
                None,
            )
            if error != 0:
                raise ctypes.WinError(error)
        finally:
            _kernel32.LocalFree(descriptor)

    def _access_list(path: str) -> str:
        """The access list of a file or folder in Windows' text form (SDDL)."""
        descriptor = ctypes.c_void_p()
        error = _advapi32.GetNamedSecurityInfoW(
            path,
            _SE_FILE_OBJECT,
            _DACL_SECURITY_INFORMATION,
            None,
            None,
            None,
            None,
            ctypes.byref(descriptor),
        )
        if error != 0:
            raise ctypes.WinError(error)
        try:
            text = ctypes.c_void_p()
            if not _advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW(
                descriptor, _SDDL_REVISION_1, _DACL_SECURITY_INFORMATION, ctypes.byref(text), None
            ):
                raise _last_error()
            try:
                return ctypes.cast(text, ctypes.c_wchar_p).value or ""
            finally:
                _kernel32.LocalFree(text)
        finally:
            _kernel32.LocalFree(descriptor)

    def _is_owner_only(path: str) -> bool:
        # "OW" is whoever owns the file, as Python writes it for mode 0o700.
        allowed = {_current_user_sid(), _SYSTEM_SID, _ADMINISTRATORS_SID, "SY", "BA", "OW"}
        entries = re.findall(r"\(([^)]*)\)", _access_list(path))
        if not entries:
            return False
        for entry in entries:
            fields = entry.split(";")
            if len(fields) < 6 or fields[0] != "A" or fields[5] not in allowed:
                return False
        return True


def restrict_to_owner(path: str, *, directory: bool = False) -> None:
    """Makes a file or folder usable by its owner only: mode 0600 (0700 for a
    folder) on macOS and Linux. On Windows its access list is replaced by one
    that names the current user, SYSTEM and Administrators, and files later
    created in such a folder get the same list. Raises OSError if that
    cannot be done."""
    if sys.platform == "win32":
        _set_owner_only(path, directory)
    else:
        os.chmod(path, 0o700 if directory else 0o600)


def is_owner_only(path: str) -> bool:
    """Whether nobody but the owner can use the file or folder (on Windows:
    nobody but the current user, SYSTEM and Administrators)."""
    if sys.platform == "win32":
        return _is_owner_only(path)
    return os.stat(path).st_mode & 0o077 == 0


def make_private_dir(path: str) -> None:
    """Creates the folder `path`, and any folder above it that is missing, for
    its owner only. A folder that already exists is left as it is."""
    if os.path.isdir(path):
        return
    os.makedirs(path, mode=0o700, exist_ok=True)
    if sys.platform == "win32":
        # Python applies 0o700 on Windows from 3.12.4 on; do not depend on it.
        restrict_to_owner(path, directory=True)


def user_name() -> str:
    """The login name of the current user, or "" if it is not known."""
    if sys.platform == "win32":
        return os.environ.get("USERNAME", "")
    import pwd

    # There is no passwd entry for some users.
    with contextlib.suppress(KeyError):
        return pwd.getpwuid(os.getuid()).pw_name
    return ""


def process_is_alive(pid: int) -> bool:
    """Whether a process with this id exists (one that belongs to someone
    else counts)."""
    if sys.platform == "win32":
        handle = _kernel32.OpenProcess(
            _SYNCHRONIZE | _PROCESS_QUERY_LIMITED_INFORMATION, False, pid
        )
        if not handle:
            return ctypes.get_last_error() == _ERROR_ACCESS_DENIED
        try:
            # A process that has exited stays openable while anyone holds a
            # handle to it; it is alive only while waiting on it times out.
            return bool(_kernel32.WaitForSingleObject(handle, 0) == _WAIT_TIMEOUT)
        finally:
            _kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # It exists but belongs to someone else.
        return True
    return True


def named_pipe_exists(path: str) -> bool:
    """Whether a Windows named pipe of this name exists, found out without
    connecting to it. Always False on other systems."""
    if sys.platform == "win32":
        if _kernel32.WaitNamedPipeW(path, 1):
            return True
        # Anything but "no such pipe" (all its instances are busy, say)
        # means it is there.
        return bool(ctypes.get_last_error() != _ERROR_FILE_NOT_FOUND)
    return False


def spawn_detached(
    args: Sequence[str],
    *,
    stdout: int,
    stderr: int,
    env: Mapping[str, str],
    cwd: str,
) -> "subprocess.Popen[bytes]":
    """Starts a process that keeps running after this one and after the
    terminal it was started from, with no standard input."""
    if sys.platform == "win32":
        if "SYSTEMROOT" not in {name.upper() for name in env} and "SYSTEMROOT" in os.environ:
            # No Windows program can use the network without this variable.
            env = {**env, "SYSTEMROOT": os.environ["SYSTEMROOT"]}
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        try:
            # Claude Code and some terminals run their commands in a job that
            # ends every process in it when they close. Leave the job where
            # that is allowed.
            return subprocess.Popen(
                list(args),
                stdin=subprocess.DEVNULL,
                stdout=stdout,
                stderr=stderr,
                env=dict(env),
                cwd=cwd,
                creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB,
            )
        except PermissionError:
            return subprocess.Popen(
                list(args),
                stdin=subprocess.DEVNULL,
                stdout=stdout,
                stderr=stderr,
                env=dict(env),
                cwd=cwd,
                creationflags=flags,
            )
    return subprocess.Popen(
        list(args),
        stdin=subprocess.DEVNULL,
        stdout=stdout,
        stderr=stderr,
        env=dict(env),
        cwd=cwd,
        start_new_session=True,
    )


def on_stop_signals(callback: Callable[[], object]) -> Callable[[], None]:
    """Calls `callback` in the running event loop when the process is asked
    to stop: SIGINT or SIGTERM, which on Windows means Ctrl-C or Ctrl-Break
    in its console. Returns a function that stops listening.

    Where the signals cannot be caught (outside the main thread, for
    example) nothing is installed and the returned function does nothing.
    """
    loop = asyncio.get_running_loop()
    if sys.platform == "win32":
        previous: dict[int, object] = {}

        def handler(_signum: int, _frame: FrameType | None) -> None:
            # The loop may have closed already.
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(callback)

        for sig in (signal.SIGINT, signal.SIGBREAK, signal.SIGTERM):
            with contextlib.suppress(ValueError, OSError):
                previous[sig] = signal.signal(sig, handler)

        def restore() -> None:
            for sig, old in previous.items():
                with contextlib.suppress(ValueError, OSError, TypeError):
                    signal.signal(sig, old)  # type: ignore[arg-type]
            previous.clear()

        return restore

    handled: list[signal.Signals] = []
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError, RuntimeError, ValueError):
            loop.add_signal_handler(sig, callback)
            handled.append(sig)

    def remove() -> None:
        for sig in handled:
            loop.remove_signal_handler(sig)
        handled.clear()

    return remove


def use_utf8_stdio() -> None:
    """On Windows, reads and writes UTF-8 with plain "\\n" line ends when
    standard input, output or error is a pipe, a file or the null device.
    Python would otherwise use the system's legacy code page there, which
    cannot hold most of Unicode, and write "\\r\\n". A console is left alone:
    Python already writes Unicode to it. Does nothing on other systems."""
    if sys.platform != "win32":
        return
    for stream, is_output in ((sys.stdin, False), (sys.stdout, True), (sys.stderr, True)):
        if not isinstance(stream, io.TextIOWrapper):
            continue
        with contextlib.suppress(OSError, ValueError):
            # A console is a terminal that Python already gave UTF-8. The
            # null device also says it is a terminal, but has the code page.
            utf8 = (stream.encoding or "").lower().replace("-", "").replace("_", "") == "utf8"
            if utf8 and stream.isatty():
                continue
            if is_output:
                stream.reconfigure(encoding="utf-8", newline="\n")
            else:
                stream.reconfigure(encoding="utf-8")
