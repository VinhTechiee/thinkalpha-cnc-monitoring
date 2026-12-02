# ThinkAlpha implementation master tracker (steps 05–12)

Updated 2026-12-01 (UTC). Project `907813424745`, `ap-southeast-2`, stack `thinkalpha-dev`. Guidance level LOW.

| Step | Status | Approval | Evidence / next action |
| --- | --- | --- | --- |
| 05 Package & upload | VERIFIED | Gate A1 ✔ | One unique artifact, version-pinned. [Release report](STAGE_A_RELEASE_REPORT.md) |
| 06 Stage A Change Set | VERIFIED | Gate A1 ✔ | 21 Add as predicted; r3 = 22 Add after the queue-policy fix. [Review](STAGE_A_CHANGE_SET_REVIEW.md) |
| 07 Stage A deploy | VERIFIED | Gate A2 ✔, recovery ✔ ×2 | `CREATE_COMPLETE` on attempt 3. Root causes: Lambda memory > 512 MB is rejected in this project; SQS requires one resource per policy statement. [Deployment](STAGE_A_DEPLOYMENT_REPORT.md) |
| 08 S3 notification | WAITING (AWS session expired) | Gate A3 ✔ | Proposed config: `data/restricted/gate-a3/bucket-notification-proposed.json`. The "before" state (`{}`) is archived. Not yet applied. |
| 09 IoT policy & device auth | WAITING (AWS session expired) / device tests BLOCKED | Gate A3 ✔ | Policy v4: [infra/iot/ThinkAlpha-CNC01-Policy.v4.json](../infra/iot/ThinkAlpha-CNC01-Policy.v4.json). Not yet applied. The private key for active cert `…3513fc7e26` is not on this workstation, so mTLS and role-alias exchange are blocked until the IPC427E is accessible. |
| 10 Integration tests | LOCAL_COMPLETE | Gate A3 ✔ | Runner: [tests/cloud_integration.py](../tests/cloud_integration.py). Fixture reasons verified offline: COMPLETE ×3, RAW_CHECKSUM, SAMPLE_SEQUENCE, MANIFEST_VERSION. |
| 11 Stage B monitoring | NOT_STARTED | Gate B pending | Needs Stage A ingestion acceptance first. |
| 12 HTTP API | IN_PROGRESS (local) | Gate API pending | Local API code and 17 unit tests exist (`cloud/api/`, `tests/test_http_api.py`). The deployed Stage A code predates the API index writers, so the API release must update Raw/Telemetry code and add the GSIs. |

## Resume point

1. Owner runs `aws login --profile thinkalpha`.
2. Re-read the bucket notification (must still be empty), then `put-bucket-notification-configuration` with the proposed file and read it back.
3. `aws iot create-policy-version --policy-name ThinkAlpha-CNC01-Policy --policy-document file://infra/iot/ThinkAlpha-CNC01-Policy.v4.json --set-as-default`. Rollback: `set-default-policy-version --policy-version-id 1`.
4. `THINKALPHA_CLOUD_TESTS=1` → `tests/cloud_integration.py raw` and `telemetry` with `--confirm-cloud-writes`. About 35 minutes later, run `raw-late`.
