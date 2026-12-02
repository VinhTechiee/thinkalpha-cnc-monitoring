# ThinkAlpha Step 06 · Stage A Change Set review

**2026-12-01 · `WAITING_OWNER_APPROVAL` (Gate A2)**

| Field | Value |
| --- | --- |
| Name | `phase02-ingest-20261201T084609Z-9eea1d06` |
| ARN | `arn:aws:cloudformation:ap-southeast-2:907813424745:changeSet/phase02-ingest-20261201T084609Z-9eea1d06/e8c2d794-2a7b-43e9-9536-ba746d4e6463` |
| Type / status | `CREATE`, `CREATE_COMPLETE` / `AVAILABLE`, `CAPABILITY_IAM` |
| Template | `pinned.json` from the [Stage A release](STAGE_A_RELEASE_REPORT.md), SHA-256 `3e6d35fd…0364` |

The Week 45 proposal `samcli-deploy1794311881` remains `AVAILABLE` and must never be executed. Its archive is verified in `data/restricted/week45-change-set/` (`SHA256SUMS` = `7de3e0ba…5755`), inside the Git-ignored workspace and not only in Windows Temp.

## AWS-generated changes

**21 Add, 0 Modify, 0 Remove, no replacements.** These match the offline prediction exactly.

| Type | Logical IDs |
| --- | --- |
| `AWS::SQS::Queue` | `BlockQueue`, `DeadLetterQueue`, `IngestFailureQueue` |
| `AWS::SQS::QueuePolicy` | `BlockQueuePolicy`, `IngestFailureQueuePolicy` |
| `AWS::DynamoDB::Table` | `Blocks`, `Events`, `Metadata` |
| `AWS::Lambda::Function` | `RawFunction`, `TelemetryFunction` |
| `AWS::Lambda::EventSourceMapping` | `RawFunctionBlocks` |
| `AWS::Lambda::EventInvokeConfig` | `TelemetryFunctionEventInvokeConfig` |
| `AWS::Lambda::Permission` | `TelemetryFunctionTelemetryPermission`, `TelemetryFunctionStatusPermission` |
| `AWS::Logs::LogGroup` | `RawLogGroup`, `TelemetryLogGroup` |
| `AWS::IAM::Role` | `RawRole`, `TelemetryRole`, `IotErrorRole` |
| `AWS::IoT::TopicRule` | `TelemetryFunctionTelemetry`, `TelemetryFunctionStatus` |

## Processed template and parameters

- Parameters as submitted: `Environment=dev`, `ExistingDataBucketName=thinkalpha-raw-2026-vn01`, `EnableMonitoring=false`, `EnableOperationalAlerts=false`, `AlertEmail` empty (`NoEcho`). All others use template defaults: Raw timeout 60 s / 1024 MB, visibility 360 s, batch 5, max receive 5, log retention 30 d, event retention 30 d.
- All three functions pin `S3ObjectVersion o0OdyfDopThVexHSkrbLDxGGAwNJ9g2S` and use `python3.13`. `RawFunctionBlocks` has `ReportBatchItemFailures`.
- `DataBucket`/`DataBucketPolicy` depend on `CreateDataBucket`, which is false, so the external bucket `thinkalpha-raw-2026-vn01` is not managed or modified. Health, SNS, KMS and alarm resources depend on the disabled monitoring conditions.
- Physical names: `thinkalpha-dev-{block-events,block-dlq,ingest-failures}`, `thinkalpha-dev-{blocks,events,metadata}` (all `Retain`), `thinkalpha-dev-process-block`, `thinkalpha-dev-ingest-mqtt`, IoT rules `thinkalpha_dev_{telemetry,status}`. A read-only inventory found no existing resources with these names. The standalone `thinkalpha-raw-processor` is not referenced.
- IAM: `RawRole` gets log writes to its own group, SQS consume on `BlockQueue`, `s3:GetObject` on `raw/v1/*` and `manifests/v1/*`, `GetObjectVersion` on `manifests/v1/*`, and `GetItem`/`UpdateItem` on Blocks. `TelemetryRole` gets `GetItem`/`PutItem` on Events and Metadata and `SendMessage` to the failure queue. `IotErrorRole` trust is limited to the two exact rule ARNs and `aws:SourceAccount`. The only permission is `SendMessage` to the failure queue.
- Dependencies: CloudFormation accepted the graph. Log groups precede functions, and roles reference only resources in this stack.

Evidence: `data/restricted/releases/20261201T084609Z-9eea1d06/change-set.json` (`9585ecb3…b2b8`), `change-set-processed.json` (`22885275…fd29`), `change-set-original.json` (`6861f549…d1bf`).

## Gate A2 request

Execute exactly this ARN:

```powershell
aws cloudformation execute-change-set --profile thinkalpha --region ap-southeast-2 --change-set-name arn:aws:cloudformation:ap-southeast-2:907813424745:changeSet/phase02-ingest-20261201T084609Z-9eea1d06/e8c2d794-2a7b-43e9-9536-ba746d4e6463
```

Executing it deletes the Week 45 proposal automatically, because CloudFormation removes the other change sets on a stack after one is executed. Its evidence is already archived.

Estimated idle cost is under USD 0.10/month (on-demand tables, empty queues, log groups). Usage is charged as in the [preflight estimate](STAGE_A_PREFLIGHT_REPORT.md#incremental-costs).

Rollback: if creation fails, CloudFormation rolls back, and the tables are retained. If a rollback is needed after success, a reviewed stack update or delete is required. Tables with `Retain` must then be removed separately or kept.
