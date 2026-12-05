import json
import socket
import subprocess
import sys
from urllib.error import HTTPError

from bridge.fhir import request, validate
from bridge.mllp import END, START, frame


def read_msa(stream):
    data = bytearray()
    while not data.endswith(END):
        byte = stream.read(1)
        assert byte, "Connection closed before ACK"
        data.extend(byte)
        assert len(data) <= 2048
    assert data.startswith(START + b"MSH|")
    fields = data[1:-2].decode().split("\r")
    assert fields[0].split("|")[2:6] == ["BRIDGE", "LAB", "FIXTURE", "LAB"]
    return fields[0].split("|")[9], fields[1].split("|")


def read_ack(stream, code, control):
    ack_id, msa = read_msa(stream)
    assert msa[1:3] == [code, control]
    return ack_id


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


def stored(base):
    return {kind: resources(base, kind) for kind in ("Patient", "Encounter")}


def owned_by(base, patient_id):
    (patient,) = [
        p
        for p in resources(base, "Patient")
        if p["identifier"][0]["value"] == patient_id
    ]
    return "Patient/" + patient["id"]


def admission(sample, n, visit):
    return (
        sample()
        .replace("LAB-MSG-001", f"LAB-MSG-{n}")
        .replace("TEST-P-001", f"TEST-P-{n}")
        .replace("Unit001", f"Unit{n}")
        .replace("TEST-V-001", visit)
    )


def test_cli_keeps_a_visit_with_its_patient(hapi, bridge_port, sample, tmp_path):
    def send(message):
        fixture = tmp_path / "fixture.hl7"
        fixture.write_text(message.replace("\r", "\n"), encoding="ascii")
        argv = ["bridge.send", str(fixture), "--port", str(bridge_port)]
        return subprocess.check_output([sys.executable, "-m", *argv], text=True)

    assert "MSA|AA|LAB-MSG-001|Stored" in send(sample())
    before = stored(hapi)
    conflict = send(admission(sample, "989", "TEST-V-001"))
    assert "MSA|AE|LAB-MSG-989|Visit belongs to another patient\n" in conflict
    assert "TEST-" not in conflict and "Unit" not in conflict
    assert stored(hapi) == before
    replay = sample().replace("LAB-MSG-001", "LAB-MSG-990")
    assert "MSA|AA|LAB-MSG-990|Stored" in send(replay)
    assert stored(hapi) == before
    new_visit = sample().replace("MSG-001", "MSG-003").replace("V-001", "V-003")
    assert "MSA|AA|LAB-MSG-003|Stored" in send(new_visit)
    after = stored(hapi)
    assert after["Patient"] == before["Patient"]
    (added,) = [v for v in after["Encounter"] if v not in before["Encounter"]]
    assert added["identifier"][0]["value"] == "TEST-V-003"
    assert added["subject"]["reference"] == owned_by(hapi, "TEST-P-001")


def test_competing_admissions_for_one_new_visit(hapi, bridge_port, sample):
    before = stored(hapi)
    with (
        socket.create_connection(("127.0.0.1", bridge_port), timeout=90) as one,
        socket.create_connection(("127.0.0.1", bridge_port), timeout=90) as two,
        one.makefile("rb") as first,
        two.makefile("rb") as second,
    ):
        one.sendall(frame(admission(sample, "701", "TEST-V-700")))
        two.sendall(frame(admission(sample, "702", "TEST-V-700")))
        replies = [read_msa(stream)[1][1:4] for stream in (first, second)]
    assert [control for _, control, _ in replies] == ["LAB-MSG-701", "LAB-MSG-702"]
    assert sorted(code + "|" + text for code, _, text in replies) == [
        "AA|Stored",
        "AE|Visit belongs to another patient",
    ]
    winner = "TEST-P-" + ("701" if replies[0][0] == "AA" else "702")
    after = stored(hapi)
    (patient,) = [p for p in after["Patient"] if p not in before["Patient"]]
    (visit,) = [v for v in after["Encounter"] if v not in before["Encounter"]]
    assert patient["identifier"][0]["value"] == winner
    assert visit["identifier"][0]["value"] == "TEST-V-700"
    assert visit["subject"]["reference"] == "Patient/" + patient["id"]
    assert patient["meta"]["versionId"] == visit["meta"]["versionId"] == "1"
