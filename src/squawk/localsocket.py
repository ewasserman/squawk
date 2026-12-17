"""Stream connections between programs of one user on one machine, named by
a file path.

On macOS and Linux these are unix sockets: the path is the socket, and its
permission bits decide who may connect.

Windows has no unix sockets that Python's asyncio can use, so there are two
other kinds of connection there.

**The service's own socket** (`start_local_server`, `open_local_connection`)
is a TCP port on 127.0.0.1. The file at the path, the *endpoint file*, holds
the port number and a random key, and only its owner can read it (see
`squawk.osdep.restrict_to_owner`). Any program on the machine can connect to
the port, so each connection starts by both sides proving that they know the
key, without sending it:

    client:  squawk-local-1 <client nonce>
    server:  <server nonce> <HMAC-SHA256(key, "server:" client nonce ":" server nonce)>
    client:  <HMAC-SHA256(key, "client:" client nonce ":" server nonce)>

Each line is hexadecimal text of a fixed length ending in "\\n". The client
sends nothing else until the server has proved itself, so a program that
took over the port of a service that died learns nothing; the server answers
no request until the client has proved itself. After that the connection
carries the same bytes a unix socket would.

**A Claude Code session's inbox** (`open_inbox_connection`) is a named pipe
on Windows, such as `\\\\.\\pipe\\LOCAL\\cc-msg-...`, which Claude Code
creates and protects with a token of its own.
"""

import asyncio
import contextlib
import errno
import hashlib
import hmac
import json
import os
import secrets
import socket
import sys
from collections.abc import Awaitable, Callable
from typing import Protocol

from squawk.osdep import named_pipe_exists, restrict_to_owner

ClientCallback = Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]]

DEFAULT_LIMIT = 64 * 1024
"""The stream readers' buffer limit when none is given (asyncio's default)."""

HANDSHAKE_TIMEOUT_S = 5.0
"""How long either side of an endpoint connection waits for the other's proof."""

_HELLO = b"squawk-local-1 "
_NONCE_LENGTH = 32
_MAC_LENGTH = 64
_KEY_BYTES = 32

_PIPE_PREFIX = "\\\\.\\pipe\\"


class LocalServer(Protocol):
    """What `start_local_server` returns."""

    def close(self) -> None:
        """Stops accepting connections."""

    async def wait_closed(self) -> None:
        """Returns once the server has closed."""


def is_pipe_path(path: str) -> bool:
    """Whether `path` names a Windows named pipe."""
    return path.replace("/", "\\").lower().startswith(_PIPE_PREFIX)


# Endpoint files. Nothing in this part is specific to Windows, so that it can
# be tested on every system.


def _mac(key: bytes, role: bytes, client_nonce: bytes, server_nonce: bytes) -> bytes:
    message = role + b":" + client_nonce + b":" + server_nonce
    return hmac.new(key, message, hashlib.sha256).hexdigest().encode("ascii")


def read_endpoint(path: str) -> tuple[int, bytes]:
    """The port and key in the endpoint file at `path`. Raises
    FileNotFoundError if there is no file, ConnectionRefusedError if it is
    not an endpoint file."""
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read(4096)
    try:
        data = json.loads(text)
        if not isinstance(data, dict) or data.get("squawk_endpoint") != 1:
            raise ValueError
        port = data["port"]
        key = bytes.fromhex(data["key"])
        if not isinstance(port, int) or isinstance(port, bool) or not 0 < port < 65536:
            raise ValueError
        if len(key) < 16:
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise ConnectionRefusedError(
            errno.ECONNREFUSED, "not a squawk service endpoint file", path
        ) from None
    return port, key


def _write_endpoint(path: str, port: int, key: bytes) -> None:
    """Writes the endpoint file so that it appears complete and private, and
    raises FileExistsError if there already is a file at `path`."""
    temp = f"{path}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    os.close(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    try:
        # Private before the key is in it.
        restrict_to_owner(temp)
        with open(temp, "w", encoding="utf-8") as f:
            f.write(json.dumps({"squawk_endpoint": 1, "port": port, "key": key.hex()}) + "\n")
        if sys.platform == "win32":
            # On Windows, rename refuses to replace an existing file.
            os.rename(temp, path)
        else:
            os.link(temp, path)
            os.remove(temp)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(temp)
        raise


class _EndpointServer:
    def __init__(self, path: str, callback: ClientCallback) -> None:
        self.path = path
        self.port = 0
        self._key = secrets.token_bytes(_KEY_BYTES)
        self._callback = callback
        self._server: asyncio.Server | None = None

    async def start(self, limit: int) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if sys.platform == "win32":
                # Without this, another program could listen on the same port.
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
            self._server = await asyncio.start_server(self._accept, sock=sock, limit=limit)
        except BaseException:
            sock.close()
            raise
        try:
            _write_endpoint(self.path, self.port, self._key)
        except BaseException:
            self._server.close()
            raise

    async def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await asyncio.wait_for(self._check_client(reader, writer), HANDSHAKE_TIMEOUT_S)
        except (OSError, EOFError, ValueError):
            # Not a client that knows the key (TimeoutError is an OSError).
            writer.transport.abort()
            return
        await self._callback(reader, writer)

    async def _check_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        hello = await reader.readexactly(len(_HELLO) + _NONCE_LENGTH + 1)
        if not hello.startswith(_HELLO) or not hello.endswith(b"\n"):
            raise ValueError("not a squawk client")
        client_nonce = hello[len(_HELLO) : -1]
        server_nonce = secrets.token_hex(_NONCE_LENGTH // 2).encode("ascii")
        writer.write(
            server_nonce + b" " + _mac(self._key, b"server", client_nonce, server_nonce) + b"\n"
        )
        await writer.drain()
        proof = await reader.readexactly(_MAC_LENGTH + 1)
        expected = _mac(self._key, b"client", client_nonce, server_nonce) + b"\n"
        if not hmac.compare_digest(proof, expected):
            raise ValueError("the client does not know the key")

    def close(self) -> None:
        if self._server is not None:
            self._server.close()
        # Remove the endpoint file, unless a newer server has put its own there.
        with contextlib.suppress(OSError):
            if read_endpoint(self.path) == (self.port, self._key):
                os.remove(self.path)

    async def wait_closed(self) -> None:
        if self._server is not None:
            await self._server.wait_closed()


async def start_endpoint_server(
    callback: ClientCallback, path: str, *, limit: int = DEFAULT_LIMIT
) -> LocalServer:
    """Listens on a new port of 127.0.0.1 and writes its endpoint file at
    `path`. Raises OSError if there already is a file at `path`."""
    server = _EndpointServer(path, callback)
    await server.start(limit)
    return server


async def _prove_and_check(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter, key: bytes, path: str
) -> None:
    client_nonce = secrets.token_hex(_NONCE_LENGTH // 2).encode("ascii")
    writer.write(_HELLO + client_nonce + b"\n")
    answer = await reader.readexactly(_NONCE_LENGTH + 1 + _MAC_LENGTH + 1)
    server_nonce, proof = answer[:_NONCE_LENGTH], answer[_NONCE_LENGTH + 1 : -1]
    if not hmac.compare_digest(proof, _mac(key, b"server", client_nonce, server_nonce)):
        raise ConnectionRefusedError(
            errno.ECONNREFUSED, "the program on the service's port is not the squawk service", path
        )
    writer.write(_mac(key, b"client", client_nonce, server_nonce) + b"\n")


async def open_endpoint_connection(
    path: str, *, limit: int = DEFAULT_LIMIT
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Connects to the server whose endpoint file is at `path`. Raises
    OSError if there is no such file, nothing listens on its port, or what
    listens there does not know the key."""
    port, key = read_endpoint(path)
    reader, writer = await asyncio.open_connection("127.0.0.1", port, limit=limit)
    try:
        await asyncio.wait_for(_prove_and_check(reader, writer, key, path), HANDSHAKE_TIMEOUT_S)
    except BaseException as err:
        writer.transport.abort()
        if isinstance(err, EOFError):
            raise ConnectionResetError(
                errno.ECONNRESET, "the service closed the connection", path
            ) from None
        raise
    return reader, writer


# The service's socket


async def start_local_server(
    callback: ClientCallback, path: str, *, limit: int = DEFAULT_LIMIT
) -> LocalServer:
    """Listens at `path`: a unix socket, or on Windows an endpoint file (see
    the module description). Raises OSError if the path is in use."""
    if sys.platform == "win32":
        return await start_endpoint_server(callback, path, limit=limit)
    return await asyncio.start_unix_server(callback, path, limit=limit)


async def open_local_connection(
    path: str, *, limit: int = DEFAULT_LIMIT
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Connects to the server listening at `path`. Raises OSError if nothing
    is listening."""
    if sys.platform == "win32":
        return await open_endpoint_connection(path, limit=limit)
    return await asyncio.open_unix_connection(path, limit=limit)


# A Claude Code session's inbox


def inbox_exists(path: str) -> bool:
    """Whether a session's inbox socket (on Windows: its named pipe) exists.
    Says nothing about whether it accepts connections."""
    if sys.platform == "win32":
        return is_pipe_path(path) and named_pipe_exists(path)
    return os.path.exists(path)


async def open_inbox_connection(path: str) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Connects to a session's inbox. Raises OSError if it cannot be reached;
    on Windows the attempt goes on while the pipe is busy, so callers set a
    time limit."""
    if sys.platform != "win32":
        return await asyncio.open_unix_connection(path)
    if not is_pipe_path(path):
        raise FileNotFoundError(errno.ENOENT, "not a named pipe", path)
    loop = asyncio.get_running_loop()
    if not isinstance(loop, asyncio.ProactorEventLoop):
        raise OSError(errno.ENOTSUP, "named pipes need asyncio's proactor event loop", path)
    reader = asyncio.StreamReader(limit=DEFAULT_LIMIT, loop=loop)
    protocol = asyncio.StreamReaderProtocol(reader, loop=loop)
    transport, _ = await loop.create_pipe_connection(lambda: protocol, path)
    return reader, asyncio.StreamWriter(transport, protocol, reader, loop)
