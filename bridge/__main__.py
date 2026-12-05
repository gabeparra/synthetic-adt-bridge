import argparse
import asyncio

from .mllp import listen


async def serve(base, port):
    async with await listen(base, port) as server:
        print(
            f"MLLP listening on 127.0.0.1:{server.sockets[0].getsockname()[1]}",
            flush=True,
        )
        await server.serve_forever()


def main():
    parser = argparse.ArgumentParser(
        description="Receive synthetic HL7 v2 test events over MLLP"
    )
    parser.add_argument("--fhir", default="http://127.0.0.1:8080/fhir")
    parser.add_argument("--port", type=int, default=2575)
    args = parser.parse_args()
    asyncio.run(serve(args.fhir, args.port))


if __name__ == "__main__":
    main()
