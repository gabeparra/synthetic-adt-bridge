import asyncio
from contextlib import suppress
from http.client import HTTPException

from .adt import Reject, acknowledgment, transaction
from .fhir import VisitConflict, store

START, END = b"\x0b", b"\x1c\r"
FRAME_LIMIT = 65536


def frame(message):
    return START + message.encode("ascii") + END


def process(message, base):
    try:
        bundle = transaction(message)
    except Reject as exc:
        return acknowledgment(message, "AR", str(exc))
    except ValueError as exc:
        return acknowledgment(message, "AE", str(exc))
    try:
        store(base, bundle)
    except VisitConflict as exc:
        return acknowledgment(message, "AE", str(exc))
    except (ValueError, OSError, HTTPException):
        return acknowledgment(message, "AE", "FHIR validation or transaction failed")
    return acknowledgment(message, "AA", "Stored")


async def listen(base, port):
    async def connection(reader, writer):
        try:
            while True:
                raw = await asyncio.wait_for(reader.readuntil(END), 30)
                if not raw.startswith(START) or START in raw[1:] or b"\x1c" in raw[:-2]:
                    return
                body = raw[1:-2]
                if body.isascii():
                    reply = await asyncio.to_thread(process, body.decode("ascii"), base)
                else:
                    header = body.decode("ascii", "replace")
                    reply = acknowledgment(header, "AR", "Unsupported character set")
                writer.write(frame(reply))
                await writer.drain()
        except (
            asyncio.IncompleteReadError,
            asyncio.LimitOverrunError,
            UnicodeError,
            TimeoutError,
            ConnectionError,
        ):
            pass
        finally:
            writer.close()
            # A sender that resets before reading its ACK has already ended the
            # exchange. It resends, and conditional create absorbs the retry.
            with suppress(ConnectionError):
                await writer.wait_closed()

    return await asyncio.start_server(connection, "127.0.0.1", port, limit=FRAME_LIMIT)
