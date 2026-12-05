import asyncio
import socket
import struct

import pytest

from bridge import mllp
from bridge.send import exchange


@pytest.mark.parametrize("linger", [None, struct.pack("ii", 1, 0)])
def test_client_that_leaves_before_its_ack_does_not_break_the_listener(sample, linger):
    unsupported = sample().replace("ADT^A01", "ADT^A03")

    async def scenario():
        errors = []
        asyncio.get_running_loop().set_exception_handler(
            lambda _loop, context: errors.append(context)
        )
        # AR needs no FHIR server, so a closed port is enough here.
        async with await mllp.listen("http://127.0.0.1:9/fhir", 0) as server:
            port = server.sockets[0].getsockname()[1]

            def leave_before_ack():
                sock = socket.create_connection(("127.0.0.1", port), timeout=5)
                if linger:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)
                sock.sendall(mllp.frame(unsupported))
                sock.close()

            await asyncio.to_thread(leave_before_ack)
            await asyncio.sleep(0.3)
            reply = await asyncio.to_thread(exchange, unsupported, port)
            await asyncio.sleep(0.1)
        return errors, reply

    errors, reply = asyncio.run(scenario())
    assert reply.split("\r")[1].startswith("MSA|AR|LAB-MSG-001|")
    assert errors == []
