import socket
import subprocess
import sys

import pytest


def closed_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.mark.parametrize(
    "args",
    [
        ["bridge.send", "examples/A01.hl7"],
        ["bridge.report", "--fhir", "http://127.0.0.1:{port}/fhir"],
    ],
)
def test_clis_explain_a_missing_listener(args):
    port = closed_port()
    argv = [arg.format(port=port) for arg in args] + ["--port", str(port)]
    result = subprocess.run(
        [sys.executable, "-m", *argv],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 1 and not result.stdout
    assert f"port {port}" in result.stderr and "Traceback" not in result.stderr
