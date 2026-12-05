import json
from threading import Lock
from urllib.parse import urlencode
from urllib.request import Request, urlopen

# Held from the visit ownership check through the transaction, so concurrent
# connections to one bridge process cannot both pass the check for one visit.
WRITER = Lock()


class FhirError(ValueError):
    pass


class VisitConflict(FhirError):
    """The visit identifier is already stored for a different patient."""


def request(base, path, resource=None):
    data = json.dumps(resource).encode() if resource is not None else None
    headers = {
        "Accept": "application/fhir+json",
        "Content-Type": "application/fhir+json",
    }
    if data is None:
        headers["Cache-Control"] = "no-cache"
    req = Request(base.rstrip("/") + "/" + path, data=data, headers=headers)
    with urlopen(req, timeout=60) as response:
        return json.load(response)


def validate(base, resource):
    outcome = request(base, resource["resourceType"] + "/$validate", resource)
    if (
        not isinstance(outcome, dict)
        or outcome.get("resourceType") != "OperationOutcome"
    ):
        raise FhirError("Expected a validation OperationOutcome")
    issues = outcome.get("issue")
    if (
        not isinstance(issues, list)
        or not issues
        or any(
            not isinstance(issue, dict)
            or issue.get("severity") not in {"information", "warning"}
            for issue in issues
        )
    ):
        raise FhirError("FHIR validation failed")
    return outcome


def encounters(base, query):
    result = request(base, "Encounter?" + query + "&_summary=count")
    if not isinstance(result, dict) or type(result.get("total")) is not int:
        raise FhirError("Expected an Encounter search total")
    return result["total"]


def store(base, bundle):
    for item in bundle["entry"]:
        validate(base, item["resource"])
    patient, visit = bundle["entry"]
    owner = patient["resource"]["identifier"][0]
    chain = {"subject:Patient.identifier": owner["system"] + "|" + owner["value"]}
    same_visit = visit["request"]["ifNoneExist"]
    with WRITER:
        owned = encounters(base, same_visit + "&" + urlencode(chain))
        if encounters(base, same_visit) != owned:
            raise VisitConflict("Visit belongs to another patient")
        result = request(base, "", bundle)
    if (
        not isinstance(result, dict)
        or result.get("resourceType") != "Bundle"
        or result.get("type") != "transaction-response"
        or not isinstance(result.get("entry"), list)
        or len(result["entry"]) != len(bundle["entry"])
    ):
        raise FhirError("Expected a complete transaction response")
    for item in result["entry"]:
        response = item.get("response") if isinstance(item, dict) else None
        if not isinstance(response, dict) or str(response.get("status")).split(" ", 1)[
            0
        ] not in {"200", "201"}:
            raise FhirError("FHIR write failed")
