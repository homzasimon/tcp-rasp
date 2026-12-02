"""The companion server and the private loopback server used by Local demo."""

import socket
import socketserver
import threading
import time
from contextlib import contextmanager
from typing import Iterator

from .protocol import FRAME, PING, PONG, read_frame

IDLE_TIMEOUT = 30
MAX_CLIENTS = 16


class PulseHandler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        sock = self.request
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        try:
            while True:
                tag, sequence = read_frame(sock, time.monotonic() + IDLE_TIMEOUT)
                if tag != PING:
                    return
                sock.settimeout(IDLE_TIMEOUT)
                sock.sendall(FRAME.pack(PONG, sequence))
        except (EOFError, OSError):
            return


class PulseServer(socketserver.ThreadingTCPServer):
    daemon_threads = True
    request_queue_size = MAX_CLIENTS

    def __init__(self, address: tuple, family: int):
        self.address_family = family
        self.slots = threading.BoundedSemaphore(MAX_CLIENTS)
        super().__init__(address, PulseHandler)

    def process_request(self, request, client_address) -> None:
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except RuntimeError:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


def open_server(host: str, port: int) -> PulseServer:
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    last_error = OSError("No TCP address was available.")
    for family, _, _, _, address in addresses:
        try:
            return PulseServer(address, family)
        except OSError as exc:
            last_error = exc
    raise last_error


@contextmanager
def local_server() -> Iterator[int]:
    with open_server("127.0.0.1", 0) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield server.server_address[1]
        finally:
            server.shutdown()
            thread.join()
