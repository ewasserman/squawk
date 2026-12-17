"""Tests for the endpoint files that stand in for the service's unix socket
on Windows. Nothing in them is specific to Windows, so they run everywhere."""

import asyncio
import json
import os
from pathlib import Path

import pytest

from osutil import is_private_file
from squawk.localsocket import (
    inbox_exists,
    is_pipe_path,
    open_endpoint_connection,
    open_inbox_connection,
    read_endpoint,
    start_endpoint_server,
)


class Echo:
    """A handler that answers each line with the same line, and counts connections."""

    def __init__(self) -> None:
        self.connections = 0

    async def __call__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections += 1
        while line := await reader.readline():
            writer.write(b"echo " + line)
            await writer.drain()
        writer.close()


async def test_a_connection_carries_bytes_both_ways_after_both_sides_prove_the_key(
    tmp_path: Path,
) -> None:
    path = str(tmp_path / "s.sock")
    echo = Echo()
    server = await start_endpoint_server(echo, path)
    try:
        reader, writer = await open_endpoint_connection(path)
        writer.write(b"one\n")
        assert await reader.readline() == b"echo one\n"
        writer.write(b"two\n")
        assert await reader.readline() == b"echo two\n"
        writer.close()
        assert echo.connections == 1
    finally:
        server.close()
        await server.wait_closed()


async def test_the_endpoint_file_is_private_and_goes_when_the_server_closes(
    tmp_path: Path,
) -> None:
    path = str(tmp_path / "s.sock")
    server = await start_endpoint_server(Echo(), path)
    port, key = read_endpoint(path)
    assert 0 < port < 65536 and len(key) == 32
    assert is_private_file(path)
    # No temporary file is left next to it.
    assert os.listdir(tmp_path) == ["s.sock"]
    server.close()
    await server.wait_closed()
    assert not os.path.exists(path)


async def test_listening_where_a_file_already_is_fails_and_leaves_the_file(tmp_path: Path) -> None:
    path = tmp_path / "s.sock"
    path.write_text("something else", encoding="utf-8")
    with pytest.raises(OSError):
        await start_endpoint_server(Echo(), str(path))
    assert path.read_text(encoding="utf-8") == "something else"
    assert os.listdir(tmp_path) == ["s.sock"]


async def test_a_client_with_another_key_reaches_no_handler(tmp_path: Path) -> None:
    path = tmp_path / "s.sock"
    echo = Echo()
    server = await start_endpoint_server(echo, str(path))
    try:
        port, key = read_endpoint(str(path))
        forged = tmp_path / "forged.sock"
        wrong = bytes(32) if key != bytes(32) else bytes([1] * 32)
        forged.write_text(
            json.dumps({"squawk_endpoint": 1, "port": port, "key": wrong.hex()}), encoding="utf-8"
        )
        with pytest.raises(OSError):
            await open_endpoint_connection(str(forged))
        # A program that does not speak the opening lines at all.
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b'{"jsonrpc":"2.0","id":1,"method":"status"}\n' * 3)
        assert await reader.read() == b""
        writer.close()
        assert echo.connections == 0
    finally:
        server.close()
        await server.wait_closed()


async def test_a_program_on_the_port_that_does_not_know_the_key_is_told_nothing(
    tmp_path: Path,
) -> None:
    received: list[bytes] = []

    async def impostor(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        received.append(await reader.readline())
        # An answer of the right shape, made without the key.
        writer.write(b"0" * 32 + b" " + b"0" * 64 + b"\n")
        await writer.drain()
        received.append(await reader.read())
        writer.close()

    server = await asyncio.start_server(impostor, "127.0.0.1", 0)
    try:
        port = server.sockets[0].getsockname()[1]
        path = tmp_path / "s.sock"
        path.write_text(
            json.dumps({"squawk_endpoint": 1, "port": port, "key": "ab" * 32}), encoding="utf-8"
        )
        with pytest.raises(ConnectionRefusedError):
            await open_endpoint_connection(str(path))
        for _ in range(100):
            if len(received) == 2:
                break
            await asyncio.sleep(0.01)
        hello, rest = received
        # Only the opening line with a random value: no proof, no request.
        assert hello.startswith(b"squawk-local-1 ") and len(hello) == 48
        assert rest == b""
    finally:
        server.close()
        await server.wait_closed()


async def test_connecting_fails_without_a_file_or_a_listener(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        await open_endpoint_connection(str(tmp_path / "missing.sock"))
    path = str(tmp_path / "s.sock")
    server = await start_endpoint_server(Echo(), path)
    with open(path, encoding="utf-8") as f:
        left_behind = f.read()
    server.close()
    await server.wait_closed()
    # As after a service that was killed: the file is there, nothing listens.
    stale = tmp_path / "stale.sock"
    stale.write_text(left_behind, encoding="utf-8")
    with pytest.raises(OSError):
        await open_endpoint_connection(str(stale))


@pytest.mark.parametrize(
    "text",
    ["", "not json", "[]", "{}", '{"squawk_endpoint": 1, "port": 0, "key": "ab"}',
     '{"squawk_endpoint": 1, "port": 80, "key": "zz"}', '{"squawk_endpoint": 2, "port": 80}',
     '{"squawk_endpoint": 1, "port": true, "key": "' + "ab" * 32 + '"}'],
)  # fmt: skip
def test_a_file_that_is_not_an_endpoint_file_is_refused(tmp_path: Path, text: str) -> None:
    path = tmp_path / "s.sock"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConnectionRefusedError):
        read_endpoint(str(path))


def test_named_pipe_paths_are_recognised() -> None:
    assert is_pipe_path("\\\\.\\pipe\\LOCAL\\cc-msg-0123")
    assert is_pipe_path("//./pipe/x")
    assert is_pipe_path("\\\\.\\PIPE\\x")
    assert not is_pipe_path("/tmp/claude/inbox.sock")
    assert not is_pipe_path("C:\\Users\\me\\inbox.sock")


async def test_an_inbox_that_is_not_there_does_not_exist_and_cannot_be_opened(
    tmp_path: Path,
) -> None:
    for path in (str(tmp_path / "missing.sock"), "\\\\.\\pipe\\squawk-test-no-such-pipe"):
        assert not inbox_exists(path)
        with pytest.raises(OSError):
            await asyncio.wait_for(open_inbox_connection(path), 2)
