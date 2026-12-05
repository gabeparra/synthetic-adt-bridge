"""Send the synthetic demo sequence to a running bridge and inspect HAPI readbacks."""

import argparse
import json
from html import escape
from pathlib import Path
from string import Template

from .adt import transaction
from .fhir import request, validate
from .send import exchange


def disclosure(label, text):
    return f"<details><summary>{label}</summary><pre>{escape(text)}</pre></details>"


def readback(base, message):
    resources, rows, issues = [], [], []
    for entry in transaction(message)["entry"]:
        search = entry["request"]
        kind = search["url"]
        result = request(base, kind + "?" + search["ifNoneExist"])
        matches = result.get("entry", [])
        if len(matches) != 1:
            raise ValueError(f"Expected one stored {kind} for the fixture identifier")
        resource = matches[0]["resource"]
        outcome = validate(base, resource)
        resources.append(resource)
        warnings = sum(issue["severity"] == "warning" for issue in outcome["issue"])
        label = "warning" if warnings == 1 else "warnings"
        issues.extend(
            f"{kind} · {item['severity']} · {item.get('diagnostics', item['code'])}"
            for item in outcome["issue"]
        )
        ident = resource["identifier"][0]["value"]
        version = resource["meta"]["versionId"]
        rows.append(
            f'<tr><td>{kind}</td><td class="number">{escape(ident)}</td>'
            f'<td class="number">{escape(version)}</td><td>{warnings} {label}</td></tr>'
        )
    patient, encounter = resources
    subject = encounter["subject"]["reference"]
    if subject != "Patient/" + patient["id"]:
        raise ValueError("Stored encounter does not reference the fixture patient")
    table = (
        '<section class="section"><h3>Validated resources</h3><div class="scroller"><table>'
        "<thead><tr><th>Resource</th><th>Fixture ID</th><th>Version</th><th>Validation</th></tr>"
        "</thead><tbody>" + "".join(rows) + "</tbody></table></div></section>"
    )
    return (
        table
        + disclosure("Stored FHIR JSON", json.dumps(resources, indent=2))
        + disclosure("Validation details", "\n".join(issues))
    )


def render(base, port):
    examples = Path(__file__).resolve().parents[1] / "examples"
    admission, registration = [
        (examples / f"{event}.hl7").read_text(encoding="ascii").replace("\n", "\r")
        for event in ("A01", "A04")
    ]
    cases = [
        ("Admission", admission),
        ("Admission replay", admission),
        ("Registration", registration),
        ("Unsupported event", admission.replace("ADT^A01", "ADT^A03")),
        ("Invalid visit", admission.replace("TEST-V-001", "INVALID")),
    ]
    records, nav, codes = [], [], []
    for i, (title, message) in enumerate(cases, 1):
        header = message.split("\r", 1)[0].split("|")
        response = exchange(message, port)
        msa = next(
            (row.split("|") for row in response.split("\r") if row.startswith("MSA|")),
            [],
        )
        if len(msa) < 4 or msa[2] != header[9] or msa[1] not in {"AA", "AE", "AR"}:
            raise ValueError("ACK does not match the sent message")
        code = msa[1]
        codes.append(code)
        event, control = escape(header[8].split("^")[1]), escape(msa[2])
        status = {"AA": "Accepted", "AE": "Application error", "AR": "Rejected"}[code]
        key = f"record-{i}"
        nav.append(
            f'<a class="navitem" href="#{key}"><strong>{title}</strong><small>{event} · {code}</small></a>'
        )
        resources = readback(base, message) if code == "AA" else ""
        tone = "ok" if code == "AA" else "warn"
        records.append(
            f'<article id="{key}" class="panel"><div class="report-head">'
            f'<span class="label">ADT^{event}</span><h2>{title}</h2><div class="meta">'
            f'<span class="pill {tone}">{code} · {status}</span>{escape(msa[3])}</div></div>'
            f'<section class="section"><dl><div><dt>Control ID</dt><dd>{control}</dd></div>'
            f"<div><dt>Sender</dt><dd>{escape(header[2])}</dd></div>"
            f"<div><dt>Receiver</dt><dd>{escape(header[4])}</dd></div></dl></section>"
            + resources
            + disclosure("HL7 message", message.replace("\r", "\n").strip())
            + disclosure("MLLP acknowledgment", response.replace("\r", "\n").strip())
            + "</article>"
        )
    totals = [
        (len(cases), "Messages"),
        (codes.count("AA"), "Accepted"),
        (len(cases) - codes.count("AA"), "AE / AR"),
    ]
    stats = "".join(
        f'<div class="stat"><b>{n}</b><small>{label}</small></div>'
        for n, label in totals
    )
    return Template(Path(__file__).with_name("report.html").read_text()).substitute(
        stats=stats, nav="".join(nav), records="".join(records)
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=2575)
    parser.add_argument("--fhir", default="http://127.0.0.1:8080/fhir")
    args = parser.parse_args()
    try:
        page = render(args.fhir, args.port)
    except OSError as exc:
        parser.exit(
            1,
            f"Start HAPI at {args.fhir} and python3 -m bridge on port {args.port}"
            f" first ({exc}).\n",
        )
    print(page)


if __name__ == "__main__":
    main()
