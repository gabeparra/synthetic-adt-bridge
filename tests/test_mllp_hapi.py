import json
import socket
import subprocess
import sys
from urllib.error import HTTPError

from bridge.fhir import request, validate
from bridge.mllp import END, START, frame


def read_ack(stream, code, control):
    data = bytearray()
    while not data.endswith(END):
        byte = stream.read(1)
        assert byte, "Connection closed before ACK"
        data.extend(byte)
        assert len(data) <= 2048
    assert data.startswith(START + b"MSH|")
    fields = data[1:-2].decode().split("\r")
    assert fields[0].split("|")[2:6] == ["BRIDGE", "LAB", "FIXTURE", "LAB"]
    assert fields[1].split("|")[1:3] == [code, control]
    return fields[0].split("|")[9]


def resources(base, kind):
    return [e["resource"] for e in request(base, kind + "?_count=20").get("entry", [])]


def test_tcp_to_r4_fragmentation_replay_and_registration(hapi, bridge_port, sample):
    first = frame(sample())
    with (
        socket.create_connection(("127.0.0.1", bridge_port), timeout=90) as sock,
        sock.makefile("rb") as stream,
    ):
        sock.sendall(first[:7])
        sock.sendall(first[7:-1])
        sock.sendall(first[-1:])
        ack_id = read_ack(stream, "AA", "LAB-MSG-001")
        (patient,) = resources(hapi, "Patient")
        (admission,) = resources(hapi, "Encounter")
        assert admission["subject"]["reference"] == "Patient/" + patient["id"]
        assert admission["class"]["code"] == "IMP"
        assert admission["identifier"][0]["value"] == "TEST-V-001"
        sock.sendall(first + frame(sample("A04")))
        assert read_ack(stream, "AA", "LAB-MSG-001") != ack_id
        read_ack(stream, "AA", "LAB-MSG-002")
    cli_ack = subprocess.check_output(
        [
            sys.executable,
            "-m",
            "bridge.send",
            "examples/A01.hl7",
            "--port",
            str(bridge_port),
        ],
        text=True,
    )
    assert "MSA|AA|LAB-MSG-001|Stored" in cli_ack
    (same_patient,) = resources(hapi, "Patient")
    visits = resources(hapi, "Encounter")
    assert len(visits) == 2 and same_patient == patient
    assert admission in visits
    for resource in [same_patient, *visits]:
        assert resource["meta"]["versionId"] == "1"
        validate(hapi, resource)
    (registered,) = [v for v in visits if v["class"]["code"] == "AMB"]
    assert registered["identifier"][0]["value"] == "TEST-V-002"
    assert registered["subject"] == admission["subject"]


def test_rejected_and_erroneous_messages_write_nothing(hapi, bridge_port, sample):
    before = [resources(hapi, kind) for kind in ("Patient", "Encounter")]
    with (
        socket.create_connection(("127.0.0.1", bridge_port), timeout=20) as sock,
        sock.makefile("rb") as stream,
    ):
        sock.sendall(frame(sample().replace("ADT^A01", "ADT^A03")))
        read_ack(stream, "AR", "LAB-MSG-001")
        sock.sendall(frame(sample().replace("TEST-V-001", "INVALID")))
        read_ack(stream, "AE", "LAB-MSG-001")
        latin1 = sample().encode("ascii").replace(b"Unit001", b"Unit\xe9001")
        sock.sendall(START + latin1 + END)
        read_ack(stream, "AR", "LAB-MSG-001")
        sock.sendall(frame(sample().replace("ADT^A01", "ADT^A03")))
        read_ack(stream, "AR", "LAB-MSG-001")
    assert [resources(hapi, kind) for kind in ("Patient", "Encounter")] == before


def test_server_validator_detects_missing_required_field(hapi):
    invalid = {"resourceType": "Encounter", "class": {"code": "IMP"}}
    try:
        outcome = request(hapi, "Encounter/$validate", invalid)
    except HTTPError as exc:
        outcome = json.load(exc)
    assert outcome["resourceType"] == "OperationOutcome"
    errors = [
        issue for issue in outcome["issue"] if issue["severity"] in {"error", "fatal"}
    ]
    assert any("status" in issue["diagnostics"].lower() for issue in errors)


def test_invalid_transport_frame_closes_connection(bridge_port):
    with socket.create_connection(("127.0.0.1", bridge_port), timeout=5) as sock:
        sock.sendall(b"no start marker" + END)
        assert sock.recv(1) == b""
