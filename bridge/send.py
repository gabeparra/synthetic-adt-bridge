"""Send one line-delimited lab fixture and print the framed reply as text."""

import argparse
import socket
from pathlib import Path

from .mllp import END, FRAME_LIMIT, START, frame


def exchange(message, port):
    with socket.create_connection(("127.0.0.1", port), timeout=90) as sock:
        sock.sendall(frame(message))
        reply = bytearray()
        while not reply.endswith(END):
            chunk = sock.recv(4096)
            if not chunk or len(reply) + len(chunk) > FRAME_LIMIT:
                raise ValueError("Incomplete or oversized reply")
            reply.extend(chunk)
    if not reply.startswith(START):
        raise ValueError("Missing MLLP start marker")
    return reply[1:-2].decode("ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--port", type=int, default=2575)
    args = parser.parse_args()
    message = args.fixture.read_text(encoding="ascii").replace("\n", "\r")
    try:
        reply = exchange(message, args.port)
    except ConnectionRefusedError:
        parser.exit(
            1, f"No MLLP listener on port {args.port}. Start python3 -m bridge.\n"
        )
    print(reply.replace("\r", "\n"), end="")


if __name__ == "__main__":
    main()
