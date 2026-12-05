from urllib.parse import parse_qs

import pytest

from bridge import fhir, mllp
from bridge.adt import PATIENT_SYSTEM, VISIT_SYSTEM, transaction


@pytest.mark.parametrize(("name", "code"), [("A01", "IMP"), ("A04", "AMB")])
def test_fields_and_transaction_references(sample, name, code):
    bundle = transaction(sample(name))
    patient, visit = bundle["entry"]
    assert patient["resource"]["name"] == [{"family": "Fixture", "given": ["Unit001"]}]
    assert visit["resource"]["subject"]["reference"] == patient["fullUrl"]
    assert visit["resource"]["class"]["code"] == code
    assert visit["resource"]["period"]["start"] == "2026-01-15T10:00:00+00:00"
    for entry, system in ((patient, PATIENT_SYSTEM), (visit, VISIT_SYSTEM)):
        ident = entry["resource"]["identifier"][0]
        assert parse_qs(entry["request"]["ifNoneExist"]) == {
            "identifier": [system + "|" + ident["value"]]
        }


@pytest.mark.parametrize(
    ("before", "after", "code"),
    [
        ("|T|2.5.1", "|P|2.5.1", "AR"),
        ("|2.5.1", "|2.3", "AR"),
        ("|FIXTURE|", "|UNKNOWN|", "AR"),
        ("ADT^A01", "ADT^A03", "AR"),
        ("LAB-MSG-001", "", "AR"),
        ("|^~\\&|", "|^~%&|", "AR"),
        ("EVN|A01", "EVN|A04", "AE"),
        ("TEST-P-001", "OTHER", "AE"),
        ("^^^LAB^VN", "^^^LAB^MR", "AE"),
        ("Fixture^Unit001", "Fixture", "AE"),
        ("PV1|1|I", "PV1|1|O", "AE"),
        ("20260115", "20260231", "AE"),
        ("\rPV1|", "\rZZZ|", "AE"),
    ],
)
def test_invalid_messages_do_not_reach_fhir(sample, monkeypatch, before, after, code):
    def unexpected(*_):
        pytest.fail("FHIR was contacted")

    monkeypatch.setattr(mllp, "store", unexpected)
    result = mllp.process(sample().replace(before, after), "unused")
    assert f"\rMSA|{code}|" in result


@pytest.mark.parametrize(
    "outcome",
    [
        {},
        {"resourceType": "OperationOutcome", "issue": []},
        {"resourceType": "OperationOutcome", "issue": [{"severity": "error"}]},
        {"resourceType": "OperationOutcome", "issue": [{"severity": "fatal"}]},
    ],
)
def test_invalid_second_resource_prevents_transaction(sample, monkeypatch, outcome):
    paths = []

    def post(base, path, resource):
        paths.append(path)
        if len(paths) == 1:
            return {
                "resourceType": "OperationOutcome",
                "issue": [{"severity": "information"}],
            }
        return outcome

    monkeypatch.setattr(fhir, "request", post)
    assert "\rMSA|AE|LAB-MSG-001|" in mllp.process(sample(), "unused")
    assert paths == ["Patient/$validate", "Encounter/$validate"]


@pytest.mark.parametrize(
    "result",
    [
        {"resourceType": "OperationOutcome"},
        {"resourceType": "Bundle", "type": "transaction-response", "entry": []},
        {
            "resourceType": "Bundle",
            "type": "transaction-response",
            "entry": [
                {"response": {"status": "201 Created"}},
                {"response": {"status": "422"}},
            ],
        },
    ],
)
def test_aa_requires_success_for_both_entries(sample, monkeypatch, result):
    def post(base, path, resource=None):
        if path.startswith("Encounter?"):
            return {"resourceType": "Bundle", "type": "searchset", "total": 0}
        return result

    monkeypatch.setattr(fhir, "validate", lambda *_: None)
    monkeypatch.setattr(fhir, "request", post)
    assert "\rMSA|AE|LAB-MSG-001|" in mllp.process(sample(), "unused")


def test_visit_of_another_patient_stops_before_transaction(sample, monkeypatch):
    def search(base, path, resource=None):
        assert path.startswith("Encounter?"), "Transaction was sent"
        owned = "subject%3APatient.identifier=" in path
        return {"resourceType": "Bundle", "type": "searchset", "total": int(not owned)}

    monkeypatch.setattr(fhir, "validate", lambda *_: None)
    monkeypatch.setattr(fhir, "request", search)
    reply = mllp.process(sample(), "unused")
    assert reply.endswith("\rMSA|AE|LAB-MSG-001|Visit belongs to another patient\r")
