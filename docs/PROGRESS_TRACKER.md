# ThinkAlpha progress tracker

Review date 2026-12-01. Comparison uses the 2026-11-24 state notes and the Phase 1 handoff. The checkout has no Git commits, refs, remotes or staged entries. The source and docs are untracked. The only available archive is the earlier 31-file Week 45 snapshot, whose recorded SHA-256 was verified. The checkout has 10 byte differences among those 31 files. The phase names below map the user-supplied IDs to the available architecture and code evidence because the checkout has no phase-to-scope index.

| Phase | Status and evidence |
| --- | --- |
| A0 | Local baseline documented. Week 45 archive verified and 2026-11-24 state notes available. Git baseline commit and history are absent. [State notes](../THINKALPHA_CURRENT_STATE.md#L3) |
| A1 | Data Contract v1, fixtures, configuration schemas and nominal TPF helper are implemented and tested locally. Physical DAQ and synchronization parameters are open. [Contract](../contracts/v1/README.md#L3) · [Profiles](../edge/config/examples/daq-profiles.v1.json#L1) · [Schema tests](../tests/test_configuration.py) |
| B1 | AWS infrastructure is defined in SAM. Project, bucket ownership, live resources and the reported Week 45 change set are unverified. [Template](../infra/template.yaml#L133) · [AWS console state](AWS_CONSOLE_STATE.md) |
| B2 | B2.1 verified CLI availability and the named profile's Sydney setting. STS is blocked by the expired session. Data-ATS, Credential Provider, device mTLS, role-alias permissions and MQTT reconnect remain open. [AWS console state](AWS_CONSOLE_STATE.md) · [Device architecture](architecture.md#L26) |
| B3 | Raw S3/SQS validation and leases, telemetry/status deduplication and retention, scheduled health checks, failure destinations and six alarms are implemented locally. Deployed delivery and cross-block gap reconciliation remain open. [Raw worker](../cloud/raw_processor/handler.py#L54) · [MQTT worker](../cloud/telemetry_processor/handler.py#L102) · [Health worker](../cloud/health_check/handler.py#L58) · [Alarms](../infra/template.yaml#L727) |
| B4 | B4.1 synthetic source, closed CSV replay and durable spool foundation verified locally. The real IPC427E adapter, disk pressure policy, pending/sent state, selective raw upload and network replay remain open. [Capture](../edge/acquisition.py#L50) · [Spool](../edge/spool.py#L20) · [Tests](../tests/test_edge_acquisition.py) |
| B5 | Configuration and nominal TPF only. DSP windows, feature algorithms, artifact persistence and process alerts await implementation and Group 2 validation. [Metadata helper](../edge/experiment_metadata.py#L24) · [Feature configuration](../edge/config/README.md#L22) |
| B6 | Dashboard and authenticated read API are at the design stage. The dashboard directory contains a placeholder. [Dashboard directory](../dashboard/) · [Architecture](architecture.md#L32) |
| B7 | Benchmark plan and local fixture tests are available. Hardware validation, field measurements, AWS smoke testing, long runs and pilot acceptance remain open. [Benchmark plan](BENCHMARK_PLAN.md#L26) |

## Verification

| Check | Week 47 baseline | 2026-12-01 |
| --- | --- | --- |
| Python unittest | 43 passing | 43 reproduced before B4.1. 54 passing after B4.1, including 11 acquisition/spool tests. Python 3.13.16 from the SAM installation supplied boto3 and jsonschema. |
| Node.js tests | 10 passing | 10 passing on Node.js 22.20.0. The legacy JS tests use in-memory adapters. |
| SAM template validation | Zero cfn-lint findings | `sam validate --lint --template-file infra/template.yaml --region ap-southeast-2` passed on SAM CLI 1.171.0. SAM's local metadata was kept in an ignored workspace directory. |
| Lambda packages | 3 built | 3 rebuilt successfully in `.aws-sam/week47-review/offline-build`. The earlier build was retained. The approved dependency download populated a local wheel cache for the successful offline run. |
| CloudWatch alarms | 6 | 6 definitions under the default monitoring and operational-alert parameters. Live alarms are unverified. |

The local CLI smoke check on Python 3.12.16 produced two synthetic blocks for 10,001 generated samples, one block on fixture replay, and zero new blocks when the same fixture ran again. The fixture's CSV bytes, manifest field values, checksum, sample IDs and timestamps matched v1 expectations. Tests cover a failed SQLite insert, stale concurrent writers and reopening the spool. No separate cfn-guard scan ran because the executable was unavailable. The benchmark plan defines the evidence needed to claim DAQ sample loss, real capture rate, jitter, accuracy or synchronization. [Acquisition tests](../tests/test_edge_acquisition.py) · [Measurement interface](BENCHMARK_PLAN.md#L5)

## Findings and follow-up

| Finding | Evidence and consequence |
| --- | --- |
| Heartbeat ordering ties | Reproduced with the DynamoDB adapter and a mocked conditional write. An online status and LWT can have the same effective timestamp. Both can enter history while the first arrival remains the current status. Add a deterministic tie policy with LWT and reconnect cases. [Normalization](../cloud/telemetry_processor/handler.py#L94) · [Conditional write](../cloud/telemetry_processor/aws.py#L50) |
| MQTT environment isolation | The two topic filters wildcard machine IDs identically in `dev` and `prod`. Running both stacks in one project would route each event to both. Keep the documented single ingest stack per project until routing is isolated. [IoT rules](../infra/template.yaml#L478) · [Parameter reference](PARAMETERS_V2.md#L7) |
| IoT failure role trust scope | Its trust policy accepts a rule ARN wildcard within the project and Region. Narrow it to the two intended rule ARNs when the approved IaC work resumes. [Trust policy](../infra/template.yaml#L451) |
| External raw bucket immutability | The worker reads the manifest version from the notification and the latest raw object by key. If the external bucket permits overwrite, the worker can reject an otherwise valid manifest when the latest raw bytes have changed. Verify conditional-write enforcement and delete restrictions before ingest. [Raw read and checksum](../cloud/raw_processor/handler.py#L61) · [Managed-bucket condition](../infra/template.yaml#L211) · [External-bucket preflight](DEPLOYMENT_V2.md#L17) |
| Local dependencies and disk policy | `python` and `py` were absent from PATH and the Python 3.13 uv shim failed to launch. The SAM-bundled interpreter ran the suites. B4.1 uses the Python standard library. The gateway's example quota and free-space threshold await enforcement and failure testing. [Python setup](../README.md#L25) · [Cloud dependencies](../cloud/requirements.txt#L1) · [Gateway settings](../edge/config/examples/edge-gateway.v1.json#L16) |

Continue B2.1 with an approved interactive profile refresh, project identity and Region confirmation, and existing endpoint evidence. Continue B4 with a real, closed IPC427E export sample and documented clock and source-counter semantics, then add disk policies and replay delivery state before integrating uploads or MQTT. The hardware owners must supply calibration, ranges and timing evidence. [AWS console state](AWS_CONSOLE_STATE.md) · [Integration dependencies](architecture.md#L77)
