import subprocess
import sys

from bridge.fhir import request


def test_report_cli_traces_real_acknowledgments_and_stored_versions(
    hapi, bridge_port, tmp_path
):
    page = subprocess.check_output(
        [
            sys.executable,
            "-m",
            "bridge.report",
            "--fhir",
            hapi,
            "--port",
            str(bridge_port),
        ],
        text=True,
    )
    (tmp_path / "receipts.html").write_text(page)
    assert (
        "AA · Accepted" in page
        and "AE · Application error" in page
        and "AR · Rejected" in page
    )
    assert "Admission replay" in page and "<b>3</b><small>Accepted</small>" in page
    for kind, count in (("Patient", 1), ("Encounter", 2)):
        stored = request(hapi, kind)["entry"]
        assert len(stored) == count
        for entry in stored:
            resource = entry["resource"]
            value = resource["identifier"][0]["value"]
            version = resource["meta"]["versionId"]
            assert version == "1"
            assert (
                f'<td class="number">{value}</td><td class="number">{version}</td>'
                in page
            )
