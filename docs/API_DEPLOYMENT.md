# ThinkAlpha Step 12 · API deployment

**2026-12-01 · `DEPLOYED` (Gate API approved with conditional execution) · Endpoint (stack output `HttpApiUrl`): `https://d932lpfkq6.execute-api.ap-southeast-2.amazonaws.com/dev`**

## Release

| Field | Value |
| --- | --- |
| Release ID | `20261201T131342Z-bf6becc4` |
| Build | `sam build` of the current `infra/template.yaml` into `.aws-sam/api-release/b2`; dependencies pinned to the Stage A versions (`boto3==1.44.15`, `botocore==1.44.15`). The three function trees are identical (2,287 files). Source differences from Stage A are limited to the additive index writers (`raw_processor/aws.py`, `telemetry_processor/handler.py`), `api/`, `api_index.py` and `requirements.txt`. |
| Artifact | `s3://thinkalpha-artifacts-907813424745-ap-southeast-2/thinkalpha-dev/api/20261201T131342Z-bf6becc4/790233ec3ad2ba74bc3cd9f3633a377d` |
| Unique artifacts / bytes / SHA-256 / VersionId | 1 / 17,893,120 / `869cf725223ead3940bce057ba1691f58b7b3d9e57732f0934662dba783a5bbd` / `qUzI9a5fVMlkgjVWLEk.6VwMEL9L9jCv` |
| Pinned template SHA-256 | `4010afdbaf3b90693176e2de295e4b3d9f3e838efdb0d94b0a9a25004a530306` |
| Stage A artifact | untouched; `HealthFunction` still runs `phase02/…/667497fc…` version `o0Odyf…` |

`infra/api_rollout.py pin` re-reads the object by VersionId, compares every ZIP entry with the reviewed build tree, verifies that the prefix contains exactly one version, and checks that packaging changed only the approved `CodeUri` fields. It removes only `SamResourceId` package markers, using the same helper as Stage A.

## Change Sets (each created from the live template; executed only after the AWS-generated changes matched)

Helper: [infra/changeset.py](../infra/changeset.py). Parameters not listed below use `UsePreviousValue`. NoEcho values are read from `data/restricted/api/` and are never printed.

| Change Set | Expected = actual | Result |
| --- | --- | --- |
| `api-index-telemetry-20261201` | Modify `Events` only (adds GSI `TelemetryByTime`), no replacement | `UPDATE_COMPLETE` in 58 s; index `ACTIVE` after backfill |
| `api-index-blocks-20261201` | Modify `Blocks` only (adds GSI `BlocksByExperiment`), no replacement | `UPDATE_COMPLETE` in 59 s; index backfill completed later |
| `api-http-20261201T131342Z-bf6becc4` | Add 12: `ApiFunction`, `ApiRole`, `ApiLogGroup`, `ApiAccessLogGroup`, `ThinkAlphaHttpApi`, `ThinkAlphaHttpApiStage`, 6 × `ApiFunction*Permission`; Modify `RawFunction`, `TelemetryFunction` (code only) | `UPDATE_COMPLETE` in 57 s |

API parameters: `EnableTelemetryReadIndex=true`, `EnableBlockReadIndex=true`, `EnableHttpApi=true`, `ApiMaxPageSize=100`, `ApiReaderGrants={"AROA5GXPFRZUWAP3FQK7F":["cnc-01"]}` (role `AccountFullAccessRole`), `ApiCursorKey` = 32 random bytes from `data/restricted/api/cursor-key.hex`.

## Verified deployed configuration

| Item | Actual |
| --- | --- |
| HTTP API `thinkalpha-dev` (`d932lpfkq6`) | Protocol HTTP, no CORS configuration, default endpoint enabled |
| Routes | 6 × `GET`, all `AWS_IAM`: `/v1/health`, `/v1/machines`, `/v1/machines/{machine_id}/status`, `…/telemetry/latest`, `…/telemetry`, `…/experiments/{experiment_id}/blocks` |
| Stage `dev` | Auto-deploy, throttling rate 5 / burst 10, access logs to `/aws/apigateway/thinkalpha-dev-http-api` (request ID, route key, status, bytes, latencies only) |
| Integrations | `AWS_PROXY`, payload format 2.0, 30 s gateway timeout |
| `thinkalpha-dev-api` | python3.13, 256 MB, 15 s, CodeSha256 `hpz3JSI+…` |
| `ApiRole` inline policy | `dynamodb:GetItem` on `metadata`; `dynamodb:Query` on `events/index/TelemetryByTime` and `blocks/index/BlocksByExperiment`; log writes to its own group. No writes, no scans, no base-table queries. |
| Raw / Telemetry Lambdas | Same release artifact (`hpz3JSI+…`), 512 MB, `LastUpdateStatus=Successful` |
| Unchanged | Raw bucket and notification, IoT Thing/certificate/policy/role alias, primary keys of all tables, Stage B monitoring resources |

## Rollback

- Remove the API: update with `EnableHttpApi=false`. This deletes the 12 API resources; the stack outputs no URL.
- Revert the writers: set `RawFunction`/`TelemetryFunction` `CodeUri` back to the Stage A pin (`phase02/…/667497fc…`, version `o0Odyf…`). The extra index attributes are harmless if left in place.
- Remove the indexes: one table update per GSI.
