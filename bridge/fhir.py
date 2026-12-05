import json
from urllib.request import Request, urlopen


class FhirError(ValueError):
    pass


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


def store(base, bundle):
    for item in bundle["entry"]:
        validate(base, item["resource"])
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
