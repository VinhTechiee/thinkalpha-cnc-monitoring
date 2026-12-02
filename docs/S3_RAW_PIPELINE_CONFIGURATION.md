# ThinkAlpha Step 08 · S3 raw pipeline notification

**2026-12-01 · `DEPLOYED` (Gate A3 approved) · Path: S3 → SQS → Raw Lambda → DynamoDB Blocks**

| Field | Value |
| --- | --- |
| Bucket | `thinkalpha-raw-2026-vn01` (Sydney, owner `907813424745`, SSE-S3 `AES256`) |
| Notification ID | `thinkalpha-dev-manifests-v1` |
| Event | `s3:ObjectCreated:*` |
| Filter | prefix `manifests/v1/`, suffix `.json` (CSV files under `raw/v1/` do not trigger events) |
| Destination | `arn:aws:sqs:ap-southeast-2:907813424745:thinkalpha-dev-block-events` (stack output `BlockQueueArn`) |

## Pre-change checks

- Current configuration was read and archived: `data/restricted/gate-a3/bucket-notification-before.json`. The AWS CLI prints an empty document, meaning no notifications exist. It was read again immediately before the write and was still empty. There were no unrelated notifications to preserve and no overlapping filters. `infra/s3_manifest_notification.py` merges into the existing document and refuses overlapping `ObjectCreated` filters, because `PutBucketNotificationConfiguration` replaces the whole document.
- The queue policy allows `s3.amazonaws.com` `sqs:SendMessage` only when `aws:SourceArn` is `arn:aws:s3:::thinkalpha-raw-2026-vn01` and `aws:SourceAccount` is `907813424745`.
- The bucket, queue and Lambda are all in `ap-southeast-2`. The queue uses SSE-SQS, which supports S3 event delivery. An SSE-KMS queue with the AWS-managed key would not work.
- The bucket policy rejects non-HTTPS access and any `PutObject` under `raw/*` or `manifests/v1/*` without `If-None-Match`. Objects are therefore create-only.
- The pre-existing bucket objects (`_sam/thinkalpha-dev/*` from Week 45 and zero-byte folder markers) are outside the filter and were not touched.

## Applied and verified

`put-bucket-notification-configuration` succeeded. The readback (`bucket-notification-after.json`) contains exactly the one queue configuration above; S3 normalises the rule names to `Prefix`/`Suffix`. S3's `s3:TestEvent` on save is acknowledged and skipped by the raw worker (`body.Event == "s3:TestEvent"`).

## Upload order (edge contract)

1. Upload the CSV to `raw/v1/{machine}/{experiment}/{stream}/{seq}.csv` with `If-None-Match: *`.
2. Upload the manifest to `manifests/v1/{machine}/{experiment}/{stream}/{seq}.json` with `If-None-Match: *`. Only this upload triggers processing.

If the manifest arrives first, the worker reads a missing raw object and gets `AccessDenied`, because the role has no `ListBucket`. It releases its lease, and SQS redelivers the message after the 360 s visibility timeout. The integration test covers this path (block 5).

## Console equivalent

S3 → Buckets → `thinkalpha-raw-2026-vn01` → Properties → Event notifications → `thinkalpha-dev-manifests-v1`. Expected view: Prefix `manifests/v1/`, Suffix `.json`, event types "All object create events", destination SQS queue `thinkalpha-dev-block-events`.

Rollback: `aws s3api put-bucket-notification-configuration --bucket thinkalpha-raw-2026-vn01 --notification-configuration "{}"`.
