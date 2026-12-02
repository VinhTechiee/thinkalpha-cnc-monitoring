# ThinkAlpha Step 10 · Ingestion integration tests (cloud, synthetic)

**2026-12-01 · `VERIFIED` for cloud routing and persistence, using synthetic fixtures · Hardware acquisition and device mTLS: pending/BLOCKED**

All data is **synthetic** (`synthetic-v1` profile, experiment IDs `it-*`, telemetry flag `SYNTHETIC`, status `agent_version=synthetic-it`). None of it is a CNC measurement. The objects and rows remain in the dev bucket and tables, and nothing was deleted.

Runner: [tests/cloud_integration.py](../tests/cloud_integration.py). It requires `THINKALPHA_CLOUD_TESTS=1` and `--confirm-cloud-writes`, is bounded (6 blocks, at most 20 MQTT messages per run), uses timeouts, embeds no credentials and saves redacted evidence to `data/restricted/integration/<experiment>/`. The file name is outside `unittest` discovery. Data was generated with the edge `Capture`/`Spool` code (1,000 Hz, 10,000 samples = 10 s per block, approved channels and units).

## 10A · Raw path S3 → SQS → Raw Lambda → Blocks (`it-20261201123555-3f26`)

| Case | Expected | Result |
| --- | --- | --- |
| Blocks 0, 1: valid CSV (798,562 / 809,672 B), then manifest | `COMPLETE`, 10,000 samples, SHA-256 equal to the CSV, machine/experiment/DAQ identity kept | ✔ (`b6e10a8e…`, `1b9b95e1…`) |
| Block 2: manifest with a wrong `raw_sha256` | `REJECTED RAW_CHECKSUM`, final, no retry | ✔ |
| Block 3: checksum-correct CSV with a broken `sample_seq` | `REJECTED SAMPLE_SEQUENCE` | ✔ |
| Block 4: manifest `schema_version: 2` | Not recordable, so retried; DLQ after `maxReceiveCount` 5 (~30 min); no Blocks row | ✔ 1 message in `block-dlq`, no row |
| Block 5: manifest **before** CSV (transient) | First attempt `AccessDenied` (the role has no `ListBucket`, so a missing key appears as 403), lease released, `COMPLETE` after the CSV arrived and the 360 s redelivery | ✔ |
| Duplicate delivery of block 0 (S3 event re-sent to the queue) | Acknowledged and the record unchanged | ✔ |
| Overwrite of an existing raw object | Conditional PUT → `PreconditionFailed`; unconditional PUT → `AccessDenied` (bucket policy) | ✔ |
| DynamoDB `BLOCK_CONFLICT` (same key, different manifest digest) | Not reproducible in the cloud because the S3 overwrite guard prevents a second manifest version; covered by unit tests | n/a |

Processing time per 10 s block was about 0.4–0.5 s warm and 3.2 s on a cold start, with 90 MB of 512 MB memory used. `REJECTED` (data defect, final) is distinct from retriable failures (exception → `batchItemFailures` → redelivery → DLQ).

The first run timed out in the runner, not in the pipeline. The runner looked for the log code `NoSuchKey`/`ClientError`, but botocore names the dynamic exception `AccessDenied`. The run was resumed with byte-identical regenerated fixtures (`--experiment`), and the upload helper refuses to overwrite anything that differs.

## 10B · Telemetry path IoT Core → Rules → Telemetry Lambda → Events/Metadata (`it-20261201123555-a5b0`)

Route: **IAM HTTPS publish to the existing Data-ATS endpoint** (QoS 1). This verifies topic routing, rule SQL and persistence. It is **not** device mTLS (see the [device report](IOT_DEVICE_AUTHENTICATION_REPORT.md)).

| Check | Result |
| --- | --- |
| 3 telemetry messages persisted (`kind=telemetry`) with broker `received_at_utc` | ✔ |
| Duplicate event ID with the same payload → accepted, record unchanged | ✔ |
| Same event ID with a different payload → `EVENT_ID_CONFLICT`, record unchanged | ✔ |
| `machine_id` ≠ topic machine → `MQTT_TOPIC`, not stored | ✔ |
| Older status → stored in history only, STATUS unchanged | ✔ |
| Equal timestamp, different event ID → stored in history, first arrival keeps STATUS (strict `<` ordering) | ✔ |
| Status 120 s in the future → `STATUS_FUTURE_TIME`, not stored | ✔ |
| LWT shape (`offline`, `event_time_utc: null`) → STATUS offline at receipt time; next online heartbeat recovers | ✔ |
| Event TTL `expires_at` = receipt + 30 days | ✔ (30.0 days) |
| `ingest-failures` queue | 0 messages |

12 messages were published. Rejections are logged as codes only, without payloads.

## Distinctions

| Level | Status |
| --- | --- |
| Cloud routing and persistence (synthetic) | **Verified** |
| Device mTLS authentication | **BLOCKED**: device private key not on this workstation; policy verified with `TestAuthorization` |
| Device credential exchange and scoped S3 upload | **BLOCKED**, same reason |
| Real DAQ acquisition (IPC427E + GSV-8DS) | **Pending**: no hardware access; no sample-loss, timing or accuracy claims |

Acceptance: raw ingestion writes verified block metadata, telemetry ingestion writes event and status records, and duplicate and failure handling are documented. No critical ingestion defect is open.
