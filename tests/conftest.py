import os
import subprocess
import sys
import time
from http.client import HTTPException
from pathlib import Path
from urllib.error import URLError

import pytest

from bridge.fhir import request

# HAPI JPA starter v8.12.0-2, multi-platform manifest.
IMAGE = "docker.io/hapiproject/hapi@sha256:0ff86aac4c7bd13a1ee226444a70263bb46ed1c28ef543c30a44f865b80ca04e"


@pytest.fixture
def sample():
    def read(name="A01"):
        return Path(f"examples/{name}.hl7").read_text().replace("\n", "\r")

    return read


@pytest.fixture(scope="module")
def hapi():
    engine = os.environ.get("ENGINE", "podman")
    container = subprocess.check_output(
        [
            engine,
            "run",
            "--rm",
            "-d",
            "--memory=3g",
            "--cpus=3",
            "-p",
            "127.0.0.1::8080",
            "-e",
            "JAVA_TOOL_OPTIONS=-Xms256m -Xmx1800m -XX:ActiveProcessorCount=3",
            "-e",
            "SPRING_DATASOURCE_URL=jdbc:h2:mem:fhir;DB_CLOSE_DELAY=-1",
            IMAGE,
        ],
        text=True,
    ).strip()
    try:
        address = subprocess.check_output(
            [engine, "port", container, "8080/tcp"], text=True
        ).strip()
        base = f"http://{address}/fhir"
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            try:
                metadata = request(base, "metadata")
            except (URLError, ConnectionError, HTTPException):
                time.sleep(1)
                continue
            assert metadata["fhirVersion"] == "4.0.1"
            break
        else:
            logs = subprocess.check_output(
                [engine, "logs", "--tail", "40", container], text=True
            )
            pytest.fail("HAPI did not become ready: " + logs)
        yield base
    finally:
        subprocess.run([engine, "rm", "-fv", container], check=True)


@pytest.fixture
def bridge_port(hapi):
    with subprocess.Popen(
        [sys.executable, "-m", "bridge", "--fhir", hapi, "--port", "0"],
        stdout=subprocess.PIPE,
        text=True,
    ) as child:
        try:
            line = child.stdout.readline()
            assert line.startswith("MLLP listening on 127.0.0.1:")
            yield int(line.rsplit(":", 1)[1])
        finally:
            child.terminate()
            child.wait(timeout=10)
