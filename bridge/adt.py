"""Map the lab's original-mode v2.5.1 events into an R4 transaction."""

import re
from datetime import UTC, datetime
from urllib.parse import urlencode
from uuid import uuid4

PATIENT_SYSTEM = "https://example.org/lab/patient"
VISIT_SYSTEM = "https://example.org/lab/visit"
ROUTE = ["FIXTURE", "LAB", "BRIDGE", "LAB"]
EVENTS = {"ADT^A01^ADT_A01": ("I", "IMP"), "ADT^A04^ADT_A01": ("O", "AMB")}


class Reject(ValueError):
    """The receiver cannot process this header or message type."""


def fields(header):
    return header.split("|")


def timestamp(value):
    if not re.fullmatch(r"[0-9]{14}[+-][0-9]{4}", value):
        raise ValueError("Expected a timestamp with UTC offset")
    try:
        return datetime.strptime(value, "%Y%m%d%H%M%S%z").isoformat()
    except ValueError as exc:
        raise ValueError("Invalid timestamp") from exc


def at(row, index):
    return row[index] if len(row) > index else ""


def identifier(raw, pattern, id_type):
    parts = raw.split("^")
    if (
        len(parts) != 5
        or parts[1:] != ["", "", "LAB", id_type]
        or not re.fullmatch(pattern, parts[0])
    ):
        raise ValueError("Invalid fixture identifier")
    return parts[0]


def entry(resource, full_url):
    ident = resource["identifier"][0]
    query = urlencode({"identifier": ident["system"] + "|" + ident["value"]})
    return {
        "fullUrl": full_url,
        "resource": resource,
        "request": {
            "method": "POST",
            "url": resource["resourceType"],
            "ifNoneExist": query,
        },
    }


def transaction(message):
    segments = message.removesuffix("\r").split("\r")
    msh = fields(segments[0])
    if (
        len(msh) != 12
        or msh[:2] != ["MSH", r"^~\&"]
        or msh[2:6] != ROUTE
        or msh[7]
        or msh[8] not in EVENTS
        or msh[10:] != ["T", "2.5.1"]
        or not re.fullmatch(r"LAB-[A-Z0-9-]{1,16}", msh[9])
    ):
        raise Reject("Unsupported header, route, control ID or event")
    timestamp(msh[6])
    rows = [row.split("|") for row in segments[1:]]
    if [row[0] for row in rows] != ["EVN", "PID", "PV1"]:
        raise ValueError("Expected EVN, PID and PV1")
    evn, pid, pv1 = rows
    for row, allowed in ((evn, {1, 2}), (pid, {1, 3, 5}), (pv1, {1, 2, 19, 44})):
        if any(value for i, value in enumerate(row[1:], 1) if i not in allowed):
            raise ValueError("Populated field outside fixture profile")
    if at(pid, 1) != "1" or at(pv1, 1) != "1":
        raise ValueError("Invalid fixture set ID")
    if at(evn, 1) != msh[8].split("^")[1]:
        raise ValueError("Event types differ")
    timestamp(at(evn, 2))
    patient_id = identifier(at(pid, 3), r"TEST-P-[0-9]{3,6}", "MR")
    visit_id = identifier(at(pv1, 19), r"TEST-V-[0-9]{3,6}", "VN")
    if not re.fullmatch(r"Fixture\^Unit[0-9]{3,6}", at(pid, 5)):
        raise ValueError("Expected a fixture name")
    family, given = pid[5].split("^")
    v2_class, r4_class = EVENTS[msh[8]]
    if at(pv1, 2) != v2_class:
        raise ValueError("Patient class outside this event profile")
    start = timestamp(at(pv1, 44))
    patient_url = f"urn:uuid:{uuid4()}"
    patient = {
        "resourceType": "Patient",
        "identifier": [{"system": PATIENT_SYSTEM, "value": patient_id}],
        "name": [{"family": family, "given": [given]}],
    }
    visit = {
        "resourceType": "Encounter",
        "identifier": [{"system": VISIT_SYSTEM, "value": visit_id}],
        "status": "in-progress",
        "class": {
            "system": "http://terminology.hl7.org/CodeSystem/v3-ActCode",
            "code": r4_class,
        },
        "period": {"start": start},
        "subject": {"reference": patient_url},
    }
    return {
        "resourceType": "Bundle",
        "type": "transaction",
        "entry": [entry(patient, patient_url), entry(visit, f"urn:uuid:{uuid4()}")],
    }


def acknowledgment(message, code, reason):
    source = fields(message.partition("\r")[0])
    control = (
        at(source, 9) if re.fullmatch(r"[A-Za-z0-9-]{1,20}", at(source, 9)) else ""
    )
    trigger = at(source, 8).split("^")
    event = (
        trigger[1]
        if len(trigger) > 1 and re.fullmatch(r"[A-Z][0-9]{2}", trigger[1])
        else ""
    )
    now = datetime.now(UTC).strftime("%Y%m%d%H%M%S%z")
    header = [
        "MSH",
        r"^~\&",
        "BRIDGE",
        "LAB",
        "FIXTURE",
        "LAB",
        now,
        "",
        f"ACK^{event}^ACK",
        uuid4().hex[:20],
        "T",
        "2.5.1",
    ]
    return "|".join(header) + f"\rMSA|{code}|{control}|{reason}\r"
