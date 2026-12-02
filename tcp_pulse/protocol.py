"""Each request and reply is an eight-byte, network-order record."""

import socket
import struct
import time

DEFAULT_PORT = 8765
FRAME = struct.Struct("!4sI")
PING = b"TPQ1"
PONG = b"TPA1"


class ProtocolError(Exception):
    """A complete record did not match the expected protocol."""


def read_frame(sock: socket.socket, deadline: float) -> tuple[bytes, int]:
    data = bytearray()
    while len(data) < FRAME.size:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Frame deadline expired.")
        sock.settimeout(remaining)
        chunk = sock.recv(FRAME.size - len(data))
        if not chunk:
            raise EOFError("Peer closed the connection.")
        data.extend(chunk)
    return FRAME.unpack(data)
