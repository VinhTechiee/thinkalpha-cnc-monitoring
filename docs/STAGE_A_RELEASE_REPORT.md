# ThinkAlpha Step 05 · Stage A release

**2026-12-01 · `VERIFIED` · Release `20261201T084609Z-9eea1d06` · Gate A1 approved by owner**

## Preconditions (re-verified 2026-12-01 ~11:30 UTC)

| Check | Result |
| --- | --- |
| Identity / Region | STS → project `907813424745`, `AccountFullAccessRole`; profile `thinkalpha`, `ap-southeast-2`. |
| Artifact bucket | `thinkalpha-artifacts-907813424745-ap-southeast-2`: `BucketOwnerEnforced`, SSE-S3 `AES256`, 4 public access blocks, HTTPS-only policy, versioning `Enabled` (enabled 07:24 UTC, > 15 min before upload), no notifications, no lifecycle. Prefix empty before upload. [Creation report](S3_ARTIFACT_BUCKET_CREATION_REPORT.md) |
| Stack | `thinkalpha-dev` `REVIEW_IN_PROGRESS`, zero resources; only Week 45 Change Set present. |
| Reviewed inputs | Frozen source `data/restricted/stage-a-source.yaml` = `ac85f11f…8e7938`; build template = `bedb077e…d618`; each function tree (2,277 files, 24,217,121 bytes) matches manifest `75334987…0f00`. |
| Package hygiene | No credentials, key files, `.env`, spool, tests or private data paths. Only allowed exceptions: botocore public CA bundle and three SDK docs files with sample credential markers. Raw/Telemetry/Health handler imports succeed against packaged boto3/botocore. |
| Regression | 71 Python tests OK (54 baseline + 17 API unit tests), 10 Node.js tests OK. |

`infra/template.yaml` has since been extended with opt-in API parameters/resources (Step 12, default disabled). Stage A uses the frozen reviewed build, not the working source, so the Stage A infrastructure is unchanged from review.

## Packaging result

`sam package` (exit 0) uploaded one object; SAM deduplicated the three identical function trees.

| Field | Value |
| --- | --- |
| Unique artifacts | **1** (used by `RawFunction`, `TelemetryFunction`, `HealthFunction`) |
| Key | `thinkalpha-dev/phase02/20261201T084609Z-9eea1d06/667497fc3a4571a39523bb8033fce235` |
| Bytes | 17,884,870 |
| ZIP SHA-256 | `bcddc1a20a117e14fb19f26dc5591db2e86ff9c2919052865c9f8cdf14a071c1` |
| S3 VersionId | `o0OdyfDopThVexHSkrbLDxGGAwNJ9g2S` (SSE `AES256`) |
| Pinned template SHA-256 | `3e6d35fdcca4990b8960a04c0128caa2d0a451f8f91a51c861f0aac3f91e0364` |

`infra/stage_a_release.py --pin-release` re-read the object by VersionId and confirmed that every ZIP entry hash equals the reviewed build manifest. It also confirmed that the prefix holds exactly this one version with no delete markers. It then set each function's `CodeUri` to `{Bucket, Key, Version}`. CloudFormation therefore deploys this exact version, even if the key is later overwritten. No local `CodeUri` remains.

The verifier first failed closed because `sam package` adds `Metadata.SamResourceId` tags to non-function resources. The verifier now removes only tags whose value equals the logical ID and which the reviewed build lacks. After that the pinned template equals the reviewed build except for the approved `CodeUri` pins.

Evidence (workspace, Git-ignored): `data/restricted/releases/20261201T084609Z-9eea1d06/` — `packaged.yaml` `1b848c00…70c2`, `pinned.json`, `artifact-evidence.json` `aeee7954…a8d`, `parameters.json` `ac0d49c5…417d`.

Acceptance: packaging succeeded, approved artifact is private and version-pinned, no unreviewed infrastructure change, no local `CodeUri`. Next: [Step 06 review](STAGE_A_CHANGE_SET_REVIEW.md).
