# ThinkAlpha Architecture v2 Phase 1 handoff

## 2026-12-01 continuation from Week 47

The checkout has an unborn `master` branch and no refs or remotes. The 2026-11-24 state notes and the Phase 1 results below provide the comparison baseline. The Week 45 archive hash still matches. Existing workspace files were preserved, including the earlier SAM build and baseline archive.

- Before B4.1, all 43 Python and 10 Node.js tests passed. After B4.1, all 54 Python and 10 Node.js tests passed. SAM CLI 1.171.0 passed `sam validate --lint` in Sydney mode and rebuilt three Lambda packages from cached wheels. The template still declares six default CloudWatch alarms. [Progress tracker](PROGRESS_TRACKER.md)
- B2.1 verified AWS CLI 2.39.7 and the `thinkalpha` profile's configured Region, `ap-southeast-2`. The CLI reported an expired session before returning STS identity. The project's Region, IoT endpoints, stack, change set and manually provisioned resources await verification. [AWS console state](AWS_CONSOLE_STATE.md)
- B4.1 delivers finite synthetic acquisition at a nominal 1,000 Hz, closed v1 CSV replay and transactional SQLite storage for raw CSV and manifest bytes. Commits persist sequence and timing across restart. A CSV replay can start at zero with a matching committed prefix or at the next sample. A malformed row stops replay and leaves completed blocks available for retry. Stored raw bytes are hashed exactly and the generated pairs pass the existing cloud validators. [Acquisition](../edge/acquisition.py) · [Spool](../edge/spool.py) · [Tests](../tests/test_edge_acquisition.py)

Run from the repository root with Python 3.12 or 3.13. Use separate spool paths for the synthetic and fixture runs because both use `cnc-01/exp-001/sync-01` with different sample bytes.

```powershell
python -m edge.acquisition --spool spool/synthetic.sqlite3 synthetic --samples 10001
python -m edge.acquisition --spool spool/fixture.sqlite3 replay tests/fixtures/block.csv
```

The CLI uses the existing synthetic profile and experiment example and accepts `--experiment` before the subcommand for another v1 experiment. It closes a block at 10,000 samples, at the 16 MiB limit or when the input ends. Synthetic timestamps advance by exactly 1 ms on a logical clock. The CLI runs as fast as the host allows. Hardware timing, calibration and loss measurements remain pending. Spool quota, free-space handling, delivery acknowledgements, IPC427E export watching, selective S3 upload and MQTT reconnect are follow-up work. [Benchmark plan](BENCHMARK_PLAN.md)

## Phase 1 baseline

The 31-file Week 45 baseline was scanned for secrets and saved before editing under `data/baselines/thinkalpha-week45-before-phase1.zip`. The archive preserves original bytes, is excluded from Git, and has SHA-256 `aae3cd7bee54f7c132312e8224ac9bb8ec39cee60e420c79bd13dd4aff187b21`. Use [the Week 45 snapshot](../THINKALPHA_CURRENT_STATE.md) for historical findings. Its staging allowlist describes that earlier worktree.

## Delivered in Phase 1

- Exact-decimal manifest validation before a block lease. Raw checksum and manifest idempotency stay byte-based. The raw worker defers new records when invocation time is low and sizes its lease from the configured Lambda timeout.
- Future heartbeat filtering against broker receipt, conditional recovery of a demonstrably poisoned legacy `STATUS`, and retry based on the original saved event. TTL applies to new event history. Event ID deduplication persists for the history retention period.
- Scheduled health evaluation with an outage ID, conditional lease, and cooldown. Encrypted SNS, optional email, Lambda and SQS alarms, and a separate encrypted failure queue are wired in SAM. These alerts describe infrastructure and device reachability.
- Versioned DAQ, experiment, edge and feature schemas with examples. `synthetic-v1` stays active. Force candidates at 500, 1,000, and 12,000 Hz are inactive. Physical ranges, calibration matrices, and timing limits await the responsible group. The experiment helper calculates nominal TPF and projects shared fields to v1.

## Files changed since Week 45

- Raw and shared validation sources: `cloud/raw_processor/handler.py`, `cloud/raw_processor/aws.py`, `cloud/raw_processor/validation.py`, `cloud/validation_v1.py`.
- Telemetry sources: `cloud/telemetry_processor/handler.py`, `cloud/telemetry_processor/aws.py`.
- Health sources: `cloud/health_check/__init__.py`, `cloud/health_check/handler.py`, `cloud/health_check/aws.py`.
- Infrastructure and fixture checkout: `infra/template.yaml`, `.gitattributes`.
- Configuration: `edge/config/README.md`, `edge/config/requirements-test.txt`, and `edge/experiment_metadata.py`. Schemas in `edge/config/schemas/` are `daq-profile.v1.schema.json`, `edge-gateway.v1.schema.json`, `experiment.v1.schema.json`, and `feature-config.v1.schema.json`. Examples in `edge/config/examples/` are `daq-profiles.v1.json`, `edge-gateway.v1.json`, `experiment.v1.json`, and `feature-config.v1.json`.
- Tests: `tests/test_cloud.py`, `tests/test_health_check.py`, `tests/test_configuration.py`.
- Documentation: `README.md`, `docs/architecture.md`, `docs/PARAMETERS_V2.md`, `docs/DEPLOYMENT_V2.md`, `docs/BENCHMARK_PLAN.md`, `docs/HANDOFF_V2.md`.

## AWS resource changes in the template

The additions include the encrypted ingest failure queue and policy, IoT error-action role, telemetry and health Lambda async failure configs, health Lambda and role/log group, its EventBridge rule and invoke permission, the KMS key, SNS topic and policy, an optional email subscription, and six CloudWatch alarms. The two IoT rules and Lambda permissions retain their earlier logical IDs. The events table gains TTL for new rows. The selected bucket's ownership determines the notification path. [Parameter reference](PARAMETERS_V2.md) · [Template](../infra/template.yaml)

## Historical verification and handoff

- Local validation covers the original Python and Node.js paths, new overflow and heartbeat regressions, health state and failure handling with fake adapters, and schema/metadata tests. The local suites passed 43 Python and 10 Node.js tests. `cfn-lint` reported zero findings, and SAM CLI 1.171.0 built all three functions in `.aws-sam/v2/build`. The offline SAM transform preserved all 19 Week 45 logical IDs and types and added 20 across all conditional paths. All 28 selectable raw timeout and visibility pairs matched the six-times rule. AWS service delivery awaits an approved smoke test.
- Confirm the project, stack and bucket with the [deployment runbook](DEPLOYMENT_V2.md). The reported Week 45 change set is pending. Use the runbook to prepare a uniquely named replacement proposal and inspect it before considering execution.
- Next, integrate a real DAQ export and clock source with one versioned profile. Implement the IPC427E local file adapter and durable spool, then add selective S3 upload, offline replay and MQTT reconnect. Defer cross-block gap reconciliation until there is source-counter evidence and a replay interface. Use Group 2's validated algorithms for DSP and any machining-process alerts, and measure end-to-end behavior using the [benchmark plan](BENCHMARK_PLAN.md).
