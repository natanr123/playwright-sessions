"""The DevTools WebSocket client against a scripted in-process server."""

from __future__ import annotations

import base64
import hashlib
import json
import socket
import struct
import threading
from collections.abc import Callable, Iterator
from types import ModuleType
from typing import Any

import pytest

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def frame(opcode: int, payload: bytes, fin: bool = True) -> bytes:
    """A server frame: never masked."""
    head = bytearray([(0x80 if fin else 0) | opcode])
    if len(payload) < 126:
        head.append(len(payload))
    elif len(payload) < 1 << 16:
        head.append(126)
        head += struct.pack("!H", len(payload))
    else:
        head.append(127)
        head += struct.pack("!Q", len(payload))
    return bytes(head) + payload


class Peer:
    """The server side of one connection."""

    def __init__(self, conn: socket.socket) -> None:
        self.conn = conn
        self.buffer = b""

    def read(self, size: int) -> bytes:
        while len(self.buffer) < size:
            chunk = self.conn.recv(65536)
            if not chunk:
                raise ConnectionError("client went away")
            self.buffer += chunk
        data, self.buffer = self.buffer[:size], self.buffer[size:]
        return data

    def handshake(self, accept_override: str | None = None) -> None:
        while b"\r\n\r\n" not in self.buffer:
            self.buffer += self.conn.recv(4096)
        head, _, self.buffer = self.buffer.partition(b"\r\n\r\n")
        lines = head.decode().split("\r\n")
        assert lines[0].startswith("GET /devtools/browser/")
        headers = {k.lower(): v.strip() for k, _, v in (line.partition(":") for line in lines[1:])}
        assert headers["host"] == f"127.0.0.1:{self.conn.getsockname()[1]}"
        assert "origin" not in headers  # a local client sends no Origin
        accept = base64.b64encode(
            hashlib.sha1((headers["sec-websocket-key"] + GUID).encode(), usedforsecurity=False).digest()
        ).decode()
        self.conn.sendall(
            (
                "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept_override or accept}\r\n\r\n"
            ).encode()
        )

    def receive(self) -> tuple[int, bytes]:
        first, second = self.read(2)
        assert second & 0x80, "client frames must be masked"
        size = second & 0x7F
        if size == 126:
            size = struct.unpack("!H", self.read(2))[0]
        elif size == 127:
            size = struct.unpack("!Q", self.read(8))[0]
        key = self.read(4)
        payload = bytes(b ^ key[i % 4] for i, b in enumerate(self.read(size)))
        return first & 0x0F, payload

    def request(self) -> dict[str, Any]:
        opcode, payload = self.receive()
        assert opcode == 0x1
        message: dict[str, Any] = json.loads(payload)
        return message

    def send(self, message: dict[str, Any]) -> None:
        self.conn.sendall(frame(0x1, json.dumps(message).encode()))


@pytest.fixture
def server() -> Iterator[Callable[[Callable[[Peer], None]], str]]:
    """Run a scripted server for one connection; yields a starter returning its ws URL."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    errors: list[BaseException] = []
    threads: list[threading.Thread] = []

    def start(script: Callable[[Peer], None]) -> str:
        def run() -> None:
            conn, _ = listener.accept()
            try:
                script(Peer(conn))
            except BaseException as error:  # surfaced in the test below
                errors.append(error)
            finally:
                conn.close()

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        threads.append(thread)
        return f"ws://127.0.0.1:{listener.getsockname()[1]}/devtools/browser/0b1f8356-c416-4e8f-c144-6fb1ddbfa000"

    yield start
    for thread in threads:
        thread.join(5)
    listener.close()
    if errors:
        raise errors[0]


def test_call_returns_result_and_keeps_events(sessions: ModuleType, server: Any) -> None:
    def script(peer: Peer) -> None:
        peer.handshake()
        request = peer.request()
        assert request == {"id": 1, "method": "Browser.getVersion", "params": {}}
        peer.send({"method": "Target.targetCreated", "params": {"targetInfo": {"targetId": "t"}}})
        peer.send({"id": 1, "result": {"product": "Chrome/157"}})
        second = peer.request()
        assert second["sessionId"] == "S1"
        peer.send({"id": second["id"], "result": {}})
        peer.receive()  # close frame

    seen: list[str] = []
    with sessions.CDP(server(script)) as cdp:
        cdp.on_event = lambda message: seen.append(message["method"])
        assert cdp.call("Browser.getVersion") == {"product": "Chrome/157"}
        assert cdp.call("Page.enable", session="S1") == {}
        assert seen == ["Target.targetCreated"]
        assert cdp.wait_for("Target.targetCreated") == {"targetInfo": {"targetId": "t"}}


def test_fragmented_large_message_and_ping(sessions: ModuleType, server: Any) -> None:
    big = {"id": 1, "result": {"cookies": [{"name": "c", "value": "x" * 70000}]}}

    def script(peer: Peer) -> None:
        peer.handshake()
        peer.request()
        peer.conn.sendall(frame(0x9, b"ping!"))
        data = json.dumps(big).encode()
        third = len(data) // 3
        peer.conn.sendall(frame(0x1, data[:third], fin=False))
        peer.conn.sendall(frame(0x0, data[third : 2 * third], fin=False))
        peer.conn.sendall(frame(0x0, data[2 * third :], fin=True))
        assert peer.receive() == (0xA, b"ping!")

    with sessions.CDP(server(script)) as cdp:
        assert cdp.call("Storage.getCookies") == big["result"]


def test_protocol_error(sessions: ModuleType, server: Any) -> None:
    def script(peer: Peer) -> None:
        peer.handshake()
        request = peer.request()
        peer.send({"id": request["id"], "error": {"code": -32000, "message": "Frame not found"}})

    with sessions.CDP(server(script)) as cdp, pytest.raises(sessions.CDPError, match="Frame not found"):
        cdp.call("DOMStorage.getDOMStorageItems")


def test_server_close(sessions: ModuleType, server: Any) -> None:
    def script(peer: Peer) -> None:
        peer.handshake()
        peer.request()
        peer.conn.sendall(frame(0x8, struct.pack("!H", 1000)))

    with sessions.CDP(server(script)) as cdp, pytest.raises(sessions.CDPError, match="closed"):
        cdp.call("Browser.close")


def test_bad_handshake(sessions: ModuleType, server: Any) -> None:
    with pytest.raises(sessions.CDPError, match="invalid WebSocket handshake"):
        sessions.CDP(server(lambda peer: peer.handshake(accept_override="bogus")))


def test_timeout(sessions: ModuleType, server: Any) -> None:
    release = threading.Event()

    def script(peer: Peer) -> None:
        peer.handshake()
        peer.request()
        release.wait(5)

    with sessions.CDP(server(script), timeout=0.3) as cdp, pytest.raises(sessions.CDPError, match="timed out"):
        cdp.call("Browser.getVersion")
    release.set()


@pytest.mark.parametrize(
    "url",
    [
        "ws://localhost:9222/devtools/browser/x",
        "ws://10.0.0.5:9222/devtools/browser/x",
        "wss://127.0.0.1:9222/devtools/browser/x",
        "http://127.0.0.1:9222/",
    ],
)
def test_only_loopback_endpoints(sessions: ModuleType, url: str) -> None:
    with pytest.raises(sessions.CDPError, match=r"only ws://127\.0\.0\.1"):
        sessions.CDP(url)
