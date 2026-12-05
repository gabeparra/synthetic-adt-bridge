# Synthetic ADT bridge

A personal interface lab that receives synthetic HL7 v2.5.1 messages over MLLP and writes FHIR R4 Patient and Encounter resources to a local HAPI FHIR server. Two fixtures describe the same invented patient, `TEST-P-001`, with separate admission and registration visits. The names are machine labels such as `Fixture^Unit001`.

![Admission receipts showing an MLLP acknowledgment and validated HAPI resources](docs/admission-receipts.png)

## Run the checks

Install uv and either rootless Podman or Docker. Allow 3 GB for the HAPI container. The first run downloads the pinned HAPI JPA starter image.

```sh
make test                # Podman
make test ENGINE=docker  # Docker
```

The suite starts HAPI with an in-memory H2 database, starts the actual bridge on a free loopback TCP port and removes the container afterward. CI uses the same suite.

## Send a fixture

Start the server in one terminal, wait for its startup message, then start the MLLP listener in another.

```sh
podman run --rm -p 127.0.0.1:8080:8080 \
  -e 'SPRING_DATASOURCE_URL=jdbc:h2:mem:fhir;DB_CLOSE_DELAY=-1' \
  docker.io/hapiproject/hapi:v8.12.0-2
```

```sh
python3 -m bridge
```

In a third terminal, send an admission. The sender converts the fixture's display newlines to HL7 carriage returns and adds MLLP framing. Sending it again exercises conditional creation.

```sh
python3 -m bridge.send examples/A01.hl7
python3 -m bridge.send examples/A01.hl7
python3 -m bridge.send examples/A04.hl7
curl -fsS -H 'Accept: application/fhir+json' 'http://127.0.0.1:8080/fhir/Encounter?_summary=count'
```

## Inspect a receipt session

With HAPI and the listener running, send the two fixtures, an admission replay and two invalid variants. This command sends real MLLP frames, reads each ACK, queries HAPI for the accepted fixture identifiers and validates the stored resources again. It writes a self-contained report you can open locally.

```sh
python3 -m bridge.report > receipts.html
```

Open `receipts.html` and select **Admission replay** to inspect the stored versions. Select **Invalid visit** for the AE and its source message. The layout follows the dark workspaces on [my portfolio](https://gabrielparra.dev).

## What happens to a message

| Fixture field | FHIR R4 mapping |
| --- | --- |
| PID-3 and PID-5 | Patient identifier in the lab namespace and fixture family/given names |
| PV1-19 | Encounter identifier in a separate visit namespace |
| ADT^A01 with inpatient class or ADT^A04 with outpatient class | In-progress Encounter with class IMP or AMB |
| PV1-44 | Encounter start time with the source UTC offset |
| Patient link | The transaction carries a temporary fullUrl. HAPI resolves it to the stored Patient reference. |

Before submitting the transaction, the bridge sends **each resource** to HAPI's type-level `$validate`. Errors, fatal issues or an unusable validation response stop the write. Base R4 warnings, including the recommendation for a human-readable narrative, are allowed. The bridge then counts the stored Encounters with the incoming visit identifier and how many of them link to a Patient with the incoming patient identifier. If the counts differ, the visit already belongs to another patient and nothing is written. Otherwise a single FHIR transaction conditionally creates each resource by its namespaced identifier, and HAPI applies the two entries together or not at all. The listener holds one lock from that check through the transaction, so two of its connections cannot both claim a new visit. The fixtures treat the identifiers and each visit's patient as immutable. See the [R4 conditional-create specification](https://hl7.org/fhir/R4/http.html#ccreate).

A complete successful transaction response yields an **AA** acknowledgment. An invalid fixture field or failed FHIR operation yields **AE**. So does a visit identifier already stored for a different patient. Its text, `Visit belongs to another patient`, repeats no identifier or name from either record. The same event resent under a new control ID gets AA and changes nothing. An unsupported message header, event, version or route yields **AR**. MSA-2 echoes a usable incoming control ID. The fixtures declare no MSH-18 character set, so a message with any byte outside ASCII also yields AR and the connection stays open for the next frame. Malformed transport frames close the connection.

## What the tests prove

A TCP client sends a frame in pieces, replays the admission and sends a registration on the same connection. The database then contains one Patient and two linked Encounters, each still at version 1. The test reads and validates every stored resource. Through `bridge.send`, an admission that reuses `TEST-V-001` for a new patient gets AE, creates no Patient and leaves the stored resources and versions unchanged. The original admission under a new control ID gets AA and changes nothing, and a new visit for the same patient links to the stored Patient. Two connections that send admissions for one new visit with different new patients at once get one AA and one AE, and only the accepted patient and one Encounter are stored. A negative control removes the required Encounter status and verifies that the running HAPI validator reports an error. Other cases exercise AA, AE and AR, reject incomplete transaction responses and check that a failed second validation prevents the transaction from being sent.

## Limits

Synthetic records and a loopback server only. This profile accepts test-mode A01 and A04 with the specific route, identifiers, names and populated fields in the fixtures. Conditional creation preserves the first resource for an identifier. The visit check is only atomic inside one listener process, the supported single writer. A second bridge process or another client writing to HAPI directly is outside that lock, and HAPI has no rule of its own that ties a visit identifier to one patient. Changed demographics, visit corrections, discharges, durable message queues and clinical implementation guides are outside the lab. This personal project has never handled real patient data or run in a production healthcare interface.

MIT licensed. See [LICENSE](LICENSE).
